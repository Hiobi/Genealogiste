"""Envoi SMTP d'un courrier (#470). Seul module qui lit les identifiants ``GENEALOGISTE_SMTP_*``.

Garanties (docs/securite.md, « Courrier SMTP ») :

- les réglages sont lus dans l'environnement du serveur (chargé depuis le ``.env`` local par ``config``) au moment
  de l'envoi seulement ; ils n'entrent ni dans ``Config``, ni dans une réponse d'outil, ni au journal, ni dans une
  note. ``presence()`` ne dit que « présent » ou « absent » ;
- connexion toujours chiffrée, certificat et nom d'hôte vérifiés (``ssl.create_default_context``) : SSL implicite ou
  STARTTLS obligatoire, jamais de repli en clair ;
- un seul destinataire par appel ; aucune exception ne sort du module : ``envoyer`` rend ``{"envoye": True, …}`` ou
  ``{"envoye": False, "erreur": …}``, message passé par ``masquer`` (mot de passe sous forme brute, encodée en
  base64 comme dans AUTH PLAIN / LOGIN, ou encodée dans une URL)."""

from __future__ import annotations

import base64
import imaplib
import os
import re
import smtplib
import ssl
import time
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr
from urllib.parse import quote, quote_plus

PREFIXE = "GENEALOGISTE_SMTP_"
HOTE, PORT, UTILISATEUR = PREFIXE + "HOTE", PREFIXE + "PORT", PREFIXE + "UTILISATEUR"
MOT_DE_PASSE, EXPEDITEUR = PREFIXE + "MOT_DE_PASSE", PREFIXE + "EXPEDITEUR"
SECURITE, COPIE = PREFIXE + "SECURITE", PREFIXE + "COPIE"
IMAP_HOTE, IMAP_PORT, IMAP_DOSSIER = PREFIXE + "IMAP_HOTE", PREFIXE + "IMAP_PORT", PREFIXE + "IMAP_DOSSIER"
# relève des réponses (#473, courrier/releve.py) : désactivée sans RELEVE
RELEVE, IMAP_RECEPTION = PREFIXE + "RELEVE", PREFIXE + "IMAP_RECEPTION"
# domaines d'expéditeurs admis parmi les messages non rattachés (#478) ; vide : fenêtre de dates seule
RELEVE_DOMAINES = PREFIXE + "RELEVE_DOMAINES"
# boîte dédiée à la généalogie (#478) : « oui » rend toute la boîte lisible et copiable dans le coffre
BOITE_DEDIEE = PREFIXE + "BOITE_DEDIEE"
REQUISES = (HOTE, UTILISATEUR, MOT_DE_PASSE, EXPEDITEUR)
VARIABLES = (HOTE, PORT, UTILISATEUR, MOT_DE_PASSE, EXPEDITEUR, SECURITE, COPIE, IMAP_HOTE, IMAP_PORT, IMAP_DOSSIER,
             RELEVE, IMAP_RECEPTION, RELEVE_DOMAINES, BOITE_DEDIEE)
SECURITES = ("starttls", "ssl")
COPIES = ("aucune", "cci", "imap")
RELEVES = ("non", "entetes", "texte")
MASQUE = "***"
# Message-ID réutilisable tel quel dans une note et dans un en-tête sortant : ni espace, ni guillemet, ni
# crochet, ni accent grave (rien d'actif dans Obsidian, aucune injection d'en-tête)
_MID_SUR = re.compile(r"<[A-Za-z0-9.!#$%&*+/=?^_{}~-]{1,200}@[A-Za-z0-9.-]{1,200}>")
REFERENCES_MAX = 20
_ADRESSE = re.compile(r"[^@\s<>,;:\"']+@[^@\s<>,;:\"']+\.[^@\s<>,;:\"'.]+")


class ReglagesInvalides(ValueError):
    """Réglage SMTP absent ou invalide ; le message nomme la variable, jamais sa valeur."""


@dataclass(frozen=True)
class Reglages:
    hote: str
    port: int
    utilisateur: str = field(repr=False)
    mot_de_passe: str = field(repr=False)
    expediteur: str = field(repr=False)
    securite: str = "starttls"
    copie: str = "aucune"
    imap_hote: str = ""
    imap_port: int = 993
    imap_dossier: str = "Sent"
    releve: str = "non"
    imap_reception: str = "INBOX"
    domaines: tuple[str, ...] = ()
    dediee: bool = False


def presence(env=None) -> dict[str, str]:
    """État de chaque variable : « présent » ou « absent », jamais la valeur (diagnostic, ``--check``)."""
    env = os.environ if env is None else env
    return {v: "présent" if (env.get(v) or "").strip() else "absent" for v in VARIABLES}


def configure(env=None) -> bool:
    env = os.environ if env is None else env
    return all((env.get(v) or "").strip() for v in REQUISES)


def expediteur(env=None) -> str:
    """Adresse d'envoi configurée (GENEALOGISTE_SMTP_EXPEDITEUR), sans le nom affiché ; vide si absente ou
    invalide. Ce n'est pas un secret : elle figure dans l'en-tête From de chaque courrier envoyé. L'utilisateur
    doit pouvoir la contrôler avant un envoi ; hôte, utilisateur et mot de passe ne sont jamais renvoyés."""
    env = os.environ if env is None else env
    try:
        return adresse_valide(env.get(EXPEDITEUR))[1]
    except ValueError:
        return ""


def adresse_valide(valeur: str) -> tuple[str, str]:
    """(nom affiché, adresse) d'une seule adresse « Nom <a@b.fr> » ou « a@b.fr » ; lève ValueError sinon."""
    brut = (valeur or "").strip()
    if not brut or re.search(r"[\r\n\0]", brut):
        raise ValueError("adresse vide ou sur plusieurs lignes")
    trouvees = getaddresses([brut])
    nom, adresse = trouvees[0] if len(trouvees) == 1 else ("", "")
    if ";" in brut or not _ADRESSE.fullmatch(adresse or ""):
        raise ValueError("une seule adresse électronique attendue, « Nom <adresse@domaine> » ou « adresse@domaine »")
    return nom.strip(), adresse


def mid_sur(message_id: str) -> str:
    """Le Message-ID s'il est réutilisable tel quel, sinon une chaîne vide."""
    m = (message_id or "").strip()
    return m if _MID_SUR.fullmatch(m) else ""


def _entier(env, variable: str, defaut: int) -> int:
    brut = (env.get(variable) or "").strip()
    if not brut:
        return defaut
    if not brut.isdigit() or not 0 < int(brut) < 65536:
        raise ReglagesInvalides(f"{variable} : numéro de port invalide")
    return int(brut)


def _choix(env, variable: str, permis: tuple[str, ...], defaut: str) -> str:
    brut = (env.get(variable) or "").strip().lower()
    if brut and brut not in permis:
        raise ReglagesInvalides(f"{variable} : valeur inconnue (attendu : {', '.join(permis)})")
    return brut or defaut


def _domaines(env) -> tuple[str, ...]:
    out = []
    for brut in re.split(r"[,;\s]+", (env.get(RELEVE_DOMAINES) or "").strip().lower()):
        domaine = brut.lstrip("@*.")
        if not brut:
            continue
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domaine):
            raise ReglagesInvalides(f"{RELEVE_DOMAINES} : noms de domaine séparés par des virgules attendus")
        out.append(domaine)
    return tuple(out)


def lire(env=None) -> Reglages:
    """Réglages lus dans l'environnement ; ReglagesInvalides nomme les variables en cause, sans aucune valeur."""
    env = os.environ if env is None else env
    absentes = [v for v in REQUISES if not (env.get(v) or "").strip()]
    if absentes:
        raise ReglagesInvalides("Envoi SMTP non configuré : définir " + ", ".join(absentes)
                                + " dans le .env local (docs/courrier.md).")
    try:
        _, expediteur = adresse_valide(env.get(EXPEDITEUR))
    except ValueError as exc:
        raise ReglagesInvalides(f"{EXPEDITEUR} : adresse invalide") from exc
    port_explicite = _entier(env, PORT, 0)
    securite = _choix(env, SECURITE, SECURITES, "ssl" if port_explicite == 465 else "starttls")
    copie = _choix(env, COPIE, COPIES, "aucune")
    hote = env.get(HOTE).strip()
    if re.search(r"[\s/@]", hote):
        raise ReglagesInvalides(f"{HOTE} : nom d'hôte seul attendu (sans schéma, chemin ni identifiant)")
    return Reglages(hote=hote, port=port_explicite or (465 if securite == "ssl" else 587),
                    utilisateur=env.get(UTILISATEUR).strip(), mot_de_passe=env.get(MOT_DE_PASSE),
                    expediteur=expediteur, securite=securite, copie=copie,
                    imap_hote=(env.get(IMAP_HOTE) or "").strip() or hote,
                    imap_port=_entier(env, IMAP_PORT, 993),
                    imap_dossier=(env.get(IMAP_DOSSIER) or "").strip() or "Sent",
                    releve=_choix(env, RELEVE, RELEVES, "non"),
                    imap_reception=(env.get(IMAP_RECEPTION) or "").strip() or "INBOX",
                    domaines=_domaines(env), dediee=_choix(env, BOITE_DEDIEE, ("non", "oui"), "non") == "oui")


def _b64(texte: str) -> str:
    return base64.b64encode(texte.encode("utf-8")).decode("ascii")


def masquer(texte, reglages: Reglages | None) -> str:
    """Texte dont le mot de passe est remplacé par ``***`` : forme brute, base64 (AUTH LOGIN, AUTH PLAIN avec ou
    sans identité d'autorisation) et encodée dans une URL."""
    out = str(texte or "")
    secret = reglages.mot_de_passe if reglages else ""
    if not secret:
        return out
    u = reglages.utilisateur
    formes = {secret, repr(secret)[1:-1], _b64(secret), _b64(f"\0{u}\0{secret}"), _b64(f"{u}\0{u}\0{secret}"),
              quote(secret, safe=""), quote_plus(secret, safe="")}
    for forme in sorted((f for f in formes if f), key=len, reverse=True):
        out = out.replace(forme, MASQUE)
    return out


def _reponse(exc: smtplib.SMTPResponseException) -> str:
    texte = exc.smtp_error.decode("utf-8", "replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
    return f"code {exc.smtp_code} : {' '.join(texte.split())[:200]}"


def _decrire(exc: BaseException, etape: str) -> str:
    """Message destiné au modèle : cause et remède, sans trace d'exécution (masqué ensuite par l'appelant)."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return (f"Authentification refusée par le serveur ({_reponse(exc)}). Vérifier {UTILISATEUR} et "
                f"{MOT_DE_PASSE} dans le .env local (mot de passe d'application si le compte l'exige).")
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = ", ".join(str(c) for c, _ in exc.recipients.values())
        return f"Destinataire refusé par le serveur (code {codes}) : vérifier l'adresse du destinataire."
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return f"Expéditeur refusé par le serveur (code {exc.smtp_code}) : vérifier {EXPEDITEUR}."
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"Refus du serveur à l'étape « {etape} » ({_reponse(exc)})."
    if isinstance(exc, ssl.SSLCertVerificationError):
        return ("Certificat du serveur refusé (non valide pour cet hôte, expiré ou d'autorité inconnue) : rien n'a "
                f"été envoyé. Vérifier {HOTE} ; la vérification du certificat n'est pas désactivable.")
    if isinstance(exc, ssl.SSLError):
        return (f"Échec de la négociation TLS à l'étape « {etape} » : vérifier {PORT} et {SECURITE} "
                "(ssl : port 465 ; starttls : port 587).")
    if isinstance(exc, TimeoutError):
        return f"Délai dépassé à l'étape « {etape} » : serveur injoignable ou port filtré ({HOTE}, {PORT})."
    if isinstance(exc, OSError):
        return f"Connexion impossible à l'étape « {etape} » ({type(exc).__name__}) : vérifier {HOTE} et {PORT}."
    if isinstance(exc, imaplib.IMAP4.error):
        return f"Refus du serveur IMAP à l'étape « {etape} » : {' '.join(str(exc).split())[:200]}"
    if isinstance(exc, smtplib.SMTPException):
        return f"Erreur SMTP à l'étape « {etape} » ({type(exc).__name__}) : {' '.join(str(exc).split())[:200]}"
    return f"Erreur inattendue à l'étape « {etape} » ({type(exc).__name__})."


def composer(reglages: Reglages, destinataire: str, objet: str, corps: str, en_reponse_a: str = "",
             references: tuple[str, ...] = ()) -> EmailMessage:
    """``en_reponse_a`` et ``references`` (#478) placent le courrier dans un fil existant ; chaque Message-ID est
    contrôlé (``mid_sur``) : aucun autre en-tête ne peut être injecté par ce chemin."""
    nom, adresse = adresse_valide(destinataire)
    if re.search(r"[\r\n\0]", objet or "") or not (objet or "").strip():
        raise ValueError("objet vide ou sur plusieurs lignes")
    if not (corps or "").strip():
        raise ValueError("texte du courrier vide")
    msg = EmailMessage()
    msg["From"] = reglages.expediteur
    msg["To"] = f"{nom} <{adresse}>" if nom else adresse
    msg["Subject"] = objet.strip()
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=reglages.expediteur.rpartition("@")[2])
    fil = [m for m in (*references, en_reponse_a) if m]
    if any(not mid_sur(m) for m in fil) or len(fil) > REFERENCES_MAX + 1:
        raise ValueError("en_reponse_a / references : identifiants de message « <…@…> » attendus")
    if en_reponse_a:
        msg["In-Reply-To"] = en_reponse_a
    if fil:
        msg["References"] = " ".join(dict.fromkeys(fil))
    msg.set_content(corps.strip() + "\n")
    return msg


def dossier_imap(nom: str) -> str:
    """Nom de boîte pour la commande IMAP : UTF-7 modifié (RFC 3501, « Envoyés » -> « Envoy&AOk-s »), entre
    guillemets (espaces, ex. « Sent Items »)."""
    out, lot = [], []

    def vider():
        if lot:
            b64 = base64.b64encode("".join(lot).encode("utf-16-be")).decode("ascii").rstrip("=").replace("/", ",")
            out.append(f"&{b64}-")
            lot.clear()

    for car in nom:
        if " " <= car <= "~":
            vider()
            out.append("&-" if car == "&" else car)
        else:
            lot.append(car)
    vider()
    return '"' + "".join(out).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _copie_imap(reglages: Reglages, msg: EmailMessage, contexte: ssl.SSLContext, delai: float) -> None:
    boite = imaplib.IMAP4_SSL(reglages.imap_hote, reglages.imap_port, ssl_context=contexte, timeout=delai)
    try:
        boite.login(reglages.utilisateur, reglages.mot_de_passe)
        etat, donnees = boite.append(dossier_imap(reglages.imap_dossier), "\\Seen",
                                     imaplib.Time2Internaldate(time.time()), msg.as_bytes(policy=policy.SMTP))
        if etat != "OK":
            raise imaplib.IMAP4.error(f"dossier {reglages.imap_dossier!r} : {donnees!r}")
    finally:
        try:
            boite.logout()
        except Exception:  # noqa: BLE001, S110 : la fermeture ne change pas le résultat
            pass


def envoyer(destinataire: str, objet: str, corps: str, delai: float = 30.0, env=None, en_reponse_a: str = "",
            references: tuple[str, ...] = ()) -> dict:
    """Envoie UN courrier à UN destinataire. Ne lève jamais ; ne rend aucun réglage.

    ``{"envoye": True, "copie": …}`` ou ``{"envoye": False, "erreur": …, "etape": …}``. Une copie IMAP en échec
    n'annule pas l'envoi (déjà parti) : ``copie`` le signale."""
    reglages, etape = None, "configuration"
    try:
        reglages = lire(env)
        try:
            msg = composer(reglages, destinataire, objet, corps, en_reponse_a, references)
        except ValueError as exc:
            return {"envoye": False, "etape": "composition", "erreur": masquer(f"Courrier invalide : {exc}", reglages)}
        cibles = [parseaddr(msg["To"])[1]]
        if reglages.copie == "cci":
            cibles.append(reglages.expediteur)  # copie cachée : aucune ligne Bcc dans le message
        contexte = ssl.create_default_context()  # certificat et nom d'hôte vérifiés
        etape = "connexion"
        if reglages.securite == "ssl":
            serveur = smtplib.SMTP_SSL(reglages.hote, reglages.port, timeout=delai, context=contexte)
        else:
            serveur = smtplib.SMTP(reglages.hote, reglages.port, timeout=delai)
        try:
            serveur.ehlo()
            if reglages.securite == "starttls":
                etape = "chiffrement"
                if not serveur.has_extn("starttls"):
                    return {"envoye": False, "etape": etape,
                            "erreur": "Le serveur ne propose pas STARTTLS : rien n'a été envoyé (jamais d'envoi ni "
                                      f"d'identifiants en clair). Essayer {SECURITE}=ssl et {PORT}=465."}
                serveur.starttls(context=contexte)
                serveur.ehlo()
            etape = "authentification"
            serveur.login(reglages.utilisateur, reglages.mot_de_passe)
            etape = "envoi"
            refuses = serveur.send_message(msg, from_addr=reglages.expediteur, to_addrs=cibles)
        finally:
            try:
                serveur.quit()
            except Exception:  # noqa: BLE001
                serveur.close()
        if cibles[0] in (refuses or {}):
            return {"envoye": False, "etape": etape, "erreur": "Destinataire refusé par le serveur."}
        out = {"envoye": True, "message_id": str(msg["Message-ID"]),
               "copie": {"aucune": "aucune", "cci": "copie cachée à l'expéditeur"}.get(reglages.copie)}
        if reglages.copie == "imap":
            etape = "copie IMAP"
            try:
                _copie_imap(reglages, msg, contexte, delai)
                out["copie"] = f"déposée dans le dossier IMAP « {reglages.imap_dossier} »"
            except Exception as exc:  # noqa: BLE001 : le courrier est parti, seule la copie manque
                out["copie"] = masquer("ÉCHEC (courrier envoyé, copie non déposée) : " + _decrire(exc, etape), reglages)
        return out
    except ReglagesInvalides as exc:
        return {"envoye": False, "etape": etape, "erreur": str(exc)}
    except Exception as exc:  # noqa: BLE001 : aucune exception (donc aucune trace) ne sort du module
        return {"envoye": False, "etape": etape, "erreur": masquer(_decrire(exc, etape), reglages)}
