"""Relève IMAP des réponses aux courriers envoyés (#473). Lecture seule, désactivée par défaut.

Garanties (docs/securite.md, « Courrier : relève des réponses ») :

- aucune connexion sans ``GENEALOGISTE_SMTP_RELEVE`` (``entetes`` ou ``texte``) ; identifiants lus par
  ``courrier/smtp.py``, jamais renvoyés ; erreurs passées par ``smtp.masquer`` ; TLS, certificat vérifié ;
- boîte ouverte en lecture seule (``EXAMINE``) et messages lus par ``BODY.PEEK`` : aucun marquage, déplacement ni
  suppression ;
- ``courrier_releve`` et ``courrier_reponse_enregistrer`` ne sortent que les messages rattachés à un courrier
  envoyé : par fil (``In-Reply-To`` / ``References`` citent un ``message_id`` du fil), par adresse (expéditeur =
  destinataire du courrier, message postérieur à l'envoi) ou par service ;
- les autres messages (#478) ne sortent que par leurs en-têtes (``courrier_non_rattaches`` : expéditeur, objet,
  date), jamais avant le premier envoi ni au-delà des plafonds ; leur texte n'est lu qu'après un
  ``courrier_rattacher`` accordé pour CE message (``dans_la_fenetre``, ``domaine_admis``) ;
- le contenu reçu est une donnée non fiable : texte borné, HTML réduit en texte ; pièces jointes admises sur
  l'extension ET la signature du fichier (PDF, JPEG, PNG, TIFF), taille et nombre plafonnés, jamais ouvertes."""

from __future__ import annotations

import email
import imaplib
import re
import ssl
from dataclasses import dataclass, field
from datetime import date, timedelta
from email import policy
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser

from . import smtp

JOURS_MAX, MESSAGES_MAX = 365, 300
MESSAGE_MAX = 25 * 1024 * 1024
TEXTE_MAX = 20000
PIECE_MAX, PIECES_MAX = 15 * 1024 * 1024, 10
SIGNATURES = {".pdf": (b"%PDF-",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
              ".png": (b"\x89PNG\r\n\x1a\n",), ".tif": (b"II*\x00", b"MM\x00*"), ".tiff": (b"II*\x00", b"MM\x00*")}
ENTETES = "BODY.PEEK[HEADER.FIELDS (MESSAGE-ID IN-REPLY-TO REFERENCES FROM TO REPLY-TO SUBJECT DATE)]"
_MOIS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_REFERENCE = re.compile(r"(E?)(\d{1,12})-(\d{1,12})")  # « E » : dossier des envoyés
_MSGID = re.compile(r"<[^<>\s]+>")
# Message-ID réutilisable tel quel dans une note et dans un en-tête sortant : ni espace, ni guillemet, ni
# crochet, ni accent grave (rien d'actif dans Obsidian, aucune injection d'en-tête)
_MID_SUR = re.compile(r"<[A-Za-z0-9.!#$%&*+/=?^_{}~-]{1,200}@[A-Za-z0-9.-]{1,200}>")
REFERENCE_INVALIDE = ("reference : valeur rendue par courrier_releve ou courrier_non_rattaches attendue (deux "
                      "nombres, « 12-345 » ; « E12-345 » pour le dossier des envoyés).")


def mid_sur(message_id: str) -> str:
    """Le Message-ID s'il est réutilisable tel quel, sinon une chaîne vide."""
    m = (message_id or "").strip()
    return m if _MID_SUR.fullmatch(m) else ""


def reference_valide(reference: str) -> bool:
    return bool(_REFERENCE.fullmatch((reference or "").strip()))


class ReleveError(RuntimeError):
    """Refus ou erreur de la relève ; message déjà nettoyé, destiné au modèle."""


class MessageRefuse(ReleveError):
    """Ce message-ci n'est pas lisible (trop gros, disparu) ; la connexion reste utilisable."""


@dataclass
class Entete:
    reference: str
    expediteur: str  # adresse seule, en minuscules
    de: str  # « Nom <adresse> » tel que reçu, sur une ligne
    objet: str
    date: date | None
    fils: frozenset[str]  # Message-ID cités par In-Reply-To et References
    message_id: str = ""  # Message-ID du message lui-même, « <…> », ou vide
    destinataire: str = ""  # première adresse de To, en minuscules (dossier des envoyés)
    a: str = ""  # To tel que reçu, sur une ligne
    chaine: tuple[str, ...] = ()  # References puis In-Reply-To, dans l'ordre, sans doublon
    repondre_a: str = ""  # première adresse de Reply-To, en minuscules ; jamais utilisée en silence


@dataclass
class Piece:
    nom: str
    octets: bytes = field(repr=False)


@dataclass
class Message:
    entete: Entete
    texte: str
    tronque: bool
    pieces: list[Piece]
    ecartees: list[str]  # « nom : motif » des pièces jointes refusées
    liens: bool = False  # le message contient au moins un lien (jamais suivi : simple indicateur)


def _une_ligne(valeur, limite: int = 300) -> str:
    return " ".join(str(valeur or "").split())[:limite]


def _entete(reference: str, brut: bytes) -> Entete:
    msg = email.message_from_bytes(brut, policy=policy.default)

    def champ(nom: str) -> str:
        try:
            return str(msg.get(nom) or "")
        except Exception:  # noqa: BLE001 : en-tête malformé d'un message quelconque de la boîte
            return ""

    adresses = getaddresses([champ("From")])
    try:
        jour = parsedate_to_datetime(champ("Date")).date()
    except (TypeError, ValueError):
        jour = None
    vers = getaddresses([champ("To")])
    propre = _MSGID.search(champ("Message-ID"))
    chaine = tuple(dict.fromkeys(_MSGID.findall(champ("References") + " " + champ("In-Reply-To"))))
    return Entete(reference=reference, expediteur=(adresses[0][1] if adresses else "").strip().lower(),
                  de=_une_ligne(champ("From")), objet=_une_ligne(champ("Subject")), date=jour,
                  fils=frozenset(_MSGID.findall(champ("In-Reply-To") + " " + champ("References"))),
                  message_id=propre.group(0) if propre else "",
                  destinataire=(vers[0][1] if vers else "").strip().lower(), a=_une_ligne(champ("To")),
                  chaine=chaine, repondre_a=next((x[1].strip().lower() for x in getaddresses([champ("Reply-To")])
                                                      if x[1].strip()), ""))


def rattacher(entete: Entete, courrier, adresses_service=frozenset(), fil=frozenset()) -> str:
    """« fil », « adresse », « service » ou « » : lien entre un message reçu et un courrier envoyé
    (brouillons.Courrier). ``adresses_service`` (#476) : adresses, en minuscules, des contacts vérifiés de la fiche
    du répertoire à laquelle le courrier est rattaché ; un service répond souvent d'une autre adresse que celle où
    on lui a écrit. Seules les adresses écrites dans la fiche comptent, jamais un domaine. ``fil`` (#478) :
    autres Message-ID de la conversation (relances, réponses envoyées, messages déjà rattachés)."""
    champs = courrier.champs
    if ((set(fil) | {champs.get("message_id") or ""}) - {""}) & entete.fils:
        return "fil"
    try:
        _, adresse = smtp.adresse_valide(champs.get("destinataire", ""))
        envoi = date.fromisoformat(champs.get("envoye_le", ""))
    except ValueError:
        return ""
    if not entete.date or entete.date < envoi:
        return ""
    if entete.expediteur == adresse.lower():
        return "adresse"
    return "service" if entete.expediteur and entete.expediteur in adresses_service else ""


class _Texte(HTMLParser):
    """HTML réduit en texte : balises retirées, contenu des scripts et des styles ignoré."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.morceaux, self.ignore = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head", "title"):
            self.ignore += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3"):
            self.morceaux.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head", "title") and self.ignore:
            self.ignore -= 1
        elif tag in ("p", "div", "tr"):
            self.morceaux.append("\n")

    def handle_data(self, data):
        if not self.ignore:
            self.morceaux.append(data)


def texte_de(msg) -> str:
    """Texte lisible du message : partie text/plain, à défaut text/html réduit en texte."""
    try:
        partie = msg.get_body(preferencelist=("plain", "html"))
        contenu = partie.get_content() if partie is not None else ""
        if partie is not None and partie.get_content_subtype() == "html":
            lecteur = _Texte()
            lecteur.feed(contenu)
            contenu = "".join(lecteur.morceaux)
    except Exception:  # noqa: BLE001 : jeu de caractères ou structure MIME invalides
        return ""
    contenu = re.sub(r"[^\S\n]+", " ", str(contenu).replace("\r", "").replace("\0", ""))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(ligne.strip() for ligne in contenu.split("\n"))).strip()


_LIEN = re.compile(r"https?://|\bwww\.|\bhref\s*=|\bsrc\s*=", re.I)


def contient_des_liens(msg) -> bool:
    """Vrai si une partie texte du message (HTML compris, avant réduction) porte un lien ou une ressource distante.
    Aucune adresse n'est extraite, suivie ni chargée."""
    try:
        for partie in msg.walk():
            if partie.get_content_maintype() == "text" and not partie.is_attachment():
                if _LIEN.search(str(partie.get_content())):
                    return True
    except Exception:  # noqa: BLE001 : structure MIME ou jeu de caractères invalides
        return True  # illisible : signalé plutôt que tu
    return False


def pieces_de(msg) -> tuple[list[Piece], list[str]]:
    admises, ecartees = [], []
    for partie in msg.iter_attachments():
        nom = _une_ligne(partie.get_filename() or "sans nom", 120)
        extension = "." + nom.rpartition(".")[2].lower() if "." in nom else ""
        if extension not in SIGNATURES:
            ecartees.append(f"{nom} : type non admis (PDF, JPEG, PNG, TIFF seulement)")
            continue
        try:
            octets = partie.get_payload(decode=True) or b""
        except Exception:  # noqa: BLE001
            octets = b""
        if not octets.startswith(SIGNATURES[extension]):
            ecartees.append(f"{nom} : contenu différent de son extension")
        elif len(octets) > PIECE_MAX:
            ecartees.append(f"{nom} : plus de {PIECE_MAX // (1024 * 1024)} Mo")
        elif len(admises) >= PIECES_MAX:
            ecartees.append(f"{nom} : au-delà de {PIECES_MAX} pièces jointes")
        else:
            admises.append(Piece(nom, octets))
    return admises, ecartees


class Boite:
    """Dossier IMAP ouvert en lecture seule : la boîte de réception, ou le dossier des envoyés (``envoyes``,
    références préfixées « E »). ``with Boite(reglages, delai) as b`` ; lève ReleveError."""

    def __init__(self, reglages: smtp.Reglages, delai: float, envoyes: bool = False):
        self.reglages, self.delai, self.imap, self.validite, self.etape = reglages, delai, None, "", "connexion"
        self.prefixe = "E" if envoyes else ""
        self.dossier = reglages.imap_dossier if envoyes else reglages.imap_reception

    def __enter__(self) -> Boite:
        r = self.reglages
        try:
            self.imap = imaplib.IMAP4_SSL(r.imap_hote, r.imap_port, ssl_context=ssl.create_default_context(),
                                          timeout=self.delai)
            self.etape = "authentification"
            self.imap.login(r.utilisateur, r.mot_de_passe)
            self.etape = "ouverture du dossier"
            etat, _ = self.imap.select(smtp.dossier_imap(self.dossier), readonly=True)  # EXAMINE
            if etat != "OK":
                raise imaplib.IMAP4.error(f"dossier {self.dossier!r} introuvable")
            etat, donnees = self.imap.response("UIDVALIDITY")
            self.validite = (donnees[0] or b"0").decode("ascii", "replace") if donnees else "0"
            if not self.validite.isdigit():
                self.validite = "0"
        except Exception as exc:  # noqa: BLE001
            self._fermer()
            raise self._erreur(exc) from None
        return self

    def __exit__(self, *exc_info) -> None:
        self._fermer()

    def _fermer(self) -> None:
        if self.imap is not None:
            try:
                self.imap.logout()
            except Exception:  # noqa: BLE001, S110
                pass
            self.imap = None

    def _erreur(self, exc: BaseException) -> ReleveError:
        if isinstance(exc, ReleveError):
            return exc
        return ReleveError(smtp.masquer(smtp._decrire(exc, self.etape), self.reglages))

    def _uid(self, *args):
        etat, donnees = self.imap.uid(*args)
        if etat != "OK":
            raise imaplib.IMAP4.error(f"commande {args[0]} refusée")
        return donnees

    def entetes(self, depuis: date) -> list[Entete]:
        """En-têtes des messages reçus depuis ``depuis`` (les MESSAGES_MAX plus récents)."""
        self.etape = "recherche"
        try:
            critere = f"{depuis.day:02d}-{_MOIS[depuis.month - 1]}-{depuis.year}"
            uids = (self._uid("SEARCH", None, "SINCE", critere)[0] or b"").split()[-MESSAGES_MAX:]
            if not uids:
                return []
            self.etape = "lecture des en-têtes"
            donnees = self._uid("FETCH", b",".join(uids), f"(UID {ENTETES})")
        except Exception as exc:  # noqa: BLE001
            raise self._erreur(exc) from None
        out = []
        for i, element in enumerate(donnees):
            if not isinstance(element, tuple):
                continue
            # UID avant le littéral, ou après lui dans l'élément suivant, selon le serveur
            suite = donnees[i + 1] if i + 1 < len(donnees) and isinstance(donnees[i + 1], bytes) else b""
            if m := re.search(rb"UID (\d+)", element[0]) or re.search(rb"UID (\d+)", suite):
                out.append(_entete(f"{self.prefixe}{self.validite}-{m.group(1).decode()}", element[1]))
        return out

    def message(self, reference: str) -> Message:
        """Message complet d'une référence rendue par ``entetes`` ; refus si la boîte a été renumérotée."""
        m = _REFERENCE.fullmatch((reference or "").strip())
        if not m:
            raise ReleveError(REFERENCE_INVALIDE)
        if m.group(1) != self.prefixe:
            raise ReleveError("reference d'un autre dossier (« E » : dossier des envoyés).")
        if m.group(2) != self.validite:
            raise ReleveError("reference périmée (la boîte a été renumérotée par le serveur) : relancer "
                              "courrier_releve.")
        self.etape = "lecture du message"
        try:
            donnees = self._uid("FETCH", m.group(3), "(UID RFC822.SIZE)")
            taille = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(d for d in donnees if isinstance(d, bytes)))
            if not taille:
                raise MessageRefuse("Message introuvable : relancer courrier_releve.")
            if int(taille.group(1)) > MESSAGE_MAX:
                raise MessageRefuse(f"Message de plus de {MESSAGE_MAX // (1024 * 1024)} Mo : à ouvrir dans votre "
                                  "messagerie.")
            donnees = self._uid("FETCH", m.group(3), "(UID BODY.PEEK[])")
        except Exception as exc:  # noqa: BLE001
            raise self._erreur(exc) from None
        brut = next((e[1] for e in donnees if isinstance(e, tuple)), None)
        if not brut:
            raise MessageRefuse("Message introuvable : relancer courrier_releve.")
        msg = email.message_from_bytes(brut, policy=policy.default)
        texte = texte_de(msg)
        pieces, ecartees = pieces_de(msg)
        return Message(_entete(reference.strip(), brut), texte[:TEXTE_MAX], len(texte) > TEXTE_MAX, pieces, ecartees,
                       contient_des_liens(msg))


def reglages(env=None) -> smtp.Reglages:
    """Réglages de la relève ; ReleveError si elle n'est pas activée ou si les réglages sont invalides."""
    try:
        r = smtp.lire(env)
    except smtp.ReglagesInvalides as exc:
        raise ReleveError(str(exc)) from None
    if r.releve == "non":
        raise ReleveError(f"Relève des réponses désactivée : définir {smtp.RELEVE}=entetes ou texte dans le .env "
                          "local (docs/courrier.md). Aucune connexion n'a été ouverte.")
    return r


def depuis(aujourdhui: date, jours: int) -> date:
    return aujourdhui - timedelta(days=max(1, min(int(jours), JOURS_MAX)))


def fenetre(aujourdhui: date, jours: int, envois: list[str]) -> date | None:
    """Début de la fenêtre des messages non rattachés (#478) : ``jours`` au plus (plafond JOURS_MAX), et jamais
    avant le premier envoi d'un courrier (``envois`` : valeurs ``envoye_le`` des notes). None sans envoi daté :
    aucune connexion. La borne est appliquée par le serveur IMAP (SEARCH SINCE, date de réception)."""
    dates = []
    for valeur in envois:
        try:
            dates.append(date.fromisoformat(valeur))
        except (TypeError, ValueError):
            continue
    return max(depuis(aujourdhui, jours), min(dates)) if dates else None


def domaine_admis(expediteur: str, domaines: tuple[str, ...]) -> bool:
    """Vrai sans liste ; sinon l'expéditeur doit être d'un domaine listé ou d'un de ses sous-domaines."""
    domaine = expediteur.rpartition("@")[2].lower()
    return not domaines or any(domaine == d or domaine.endswith("." + d) for d in domaines)


