"""SimpleSync (#493) : qualification et client du coffre Markdown distant.

Les réglages SimpleSync ne sont lus qu'ici. Le contrôle de qualification ne
renvoie que des présences et capacités connues. Le client de coffre impose le
périmètre et vérifie les notes, sauvegardes, fusions et copies de conflit.
Voir ADR 0003 pour les garanties distinctes du stockage local.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import httpx

from .reseau import NetworkPolicy

PREFIXE = "GENEALOGISTE_SIMPLE_SYNC_"
OUTILS = ("list_vaults", "list_notes", "read_note", "search_notes", "recent_changes",
          "create_note", "update_note", "append_to_note", "move_note", "delete_note")
VERSIONS = {"2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"}
MAX_CORPS = 256 * 1024
MAX_REQUETE = 8 * 1024
MAX_OUTILS = 100
MAX_PAGES = 4
DUREE = 10.0
ATTENTE = 2.0  # borne d'une attente réseau ; vérification du délai global à chaque bloc reçu
REMEDE = "Vérifier les réglages SimpleSync dans .env, les droits du jeton et le service, puis relancer diagnostic(reseau=true)."


class _Refus(Exception):
    pass


def configure() -> bool:
    """La présence de l'URL demande le contrôle ; elle n'active aucun stockage distant."""
    return bool(os.environ.get(PREFIXE + "URL", "").strip())


def _controle_texte(texte: str, limite: int) -> bool:
    return len(texte) <= limite and all(c.isprintable() for c in texte)


def _valider(valeurs: dict[str, str], config) -> tuple[str, list[str]]:
    url, jeton = valeurs["url"], valeurs["jeton"]
    if not _controle_texte(url, 2048) or any(c.isspace() or ord(c) > 126 for c in url) or "\\" in url:
        raise _Refus("Configuration SimpleSync invalide : endpoint HTTPS /mcp requis.")
    u = urlsplit(url)
    port = u.port if u.port is not None else 443
    if (u.scheme != "https" or not u.hostname or u.username is not None or u.password is not None
            or u.query or u.fragment or "?" in url or "#" in url or u.path != "/mcp"
            or not 1 <= port <= 65535):
        raise _Refus("Configuration SimpleSync invalide : endpoint HTTPS /mcp requis.")
    if not jeton or len(jeton) > 4096 or any(not 33 <= ord(c) <= 126 for c in jeton):
        raise _Refus("Configuration SimpleSync invalide : jeton dédié requis.")
    if not _controle_texte(valeurs["coffre"], 256):
        raise _Refus("Configuration SimpleSync invalide : périmètre réservé non valide.")
    prefixe = valeurs["prefixe"]
    if (not _controle_texte(prefixe, 512) or prefixe.startswith("/")
            or any(c in prefixe for c in '\\:*?"<>|')
            or (prefixe and any(not p or p.startswith(".") or p.strip() != p for p in prefixe.rstrip("/").split("/")))):
        raise _Refus("Configuration SimpleSync invalide : périmètre réservé non valide.")
    if config is None:
        raise _Refus("Configuration générale indisponible : connexion SimpleSync refusée.")
    if (not isinstance(config.user_agent, str) or not config.user_agent or len(config.user_agent) > 1024
            or any(not 32 <= ord(c) <= 126 for c in config.user_agent)):
        raise _Refus("Configuration générale invalide : identification du client non valide.")
    allowed = [h.strip().lower() for h in config.hotes_autorises]
    if u.hostname.lower() not in allowed and f"{u.hostname.lower()}:{port}" not in allowed:
        raise _Refus("Hôte SimpleSync non déclaré dans GENEALOGISTE_HOTES_AUTORISES.")
    return url, allowed


def _objet(paires):
    out = {}
    for k, v in paires:
        if k in out:
            raise _Refus("Réponse SimpleSync non reconnue.")
        out[k] = v
    return out


def _reste(fin: float) -> float:
    reste = fin - time.monotonic()
    if reste <= 0:
        raise _Refus("Délai de qualification SimpleSync dépassé.")
    return min(ATTENTE, reste)


def _appel(client, url, allowed, fin, methode, params, identifiant=None, *, sortie,
           max_corps=MAX_CORPS, max_requete=MAX_REQUETE) -> dict:
    NetworkPolicy(allowed).check(url)  # contrôle rejoué avant chaque requête, sans suivre de redirection
    corps = {"jsonrpc": "2.0", "method": methode, "params": params}
    if identifiant is not None:
        corps["id"] = identifiant
    if len(json.dumps(corps, ensure_ascii=False).encode("utf-8")) > max_requete:
        raise _Refus("Requête de qualification SimpleSync hors limites.")
    client.cookies.clear()  # le protocole qualifié n'a besoin que du jeton Bearer
    attente = _reste(fin)
    sortie["reseau_effectue"] = True
    with client.stream("POST", url, json=corps, timeout=attente) as reponse:
        _reste(fin)
        if identifiant is None:
            if reponse.status_code not in (202, 204):
                raise _Refus("Notification SimpleSync refusée.")
            return {}
        if reponse.status_code != 200:
            raise _Refus("Requête de qualification SimpleSync refusée.")
        if (reponse.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json"
                or reponse.headers.get("content-encoding", "identity").lower() != "identity"):
            raise _Refus("Réponse SimpleSync non reconnue.")
        if int(reponse.headers.get("content-length", "0")) > max_corps:
            raise _Refus("Réponse SimpleSync trop volumineuse.")
        donnees = bytearray()
        for bloc in reponse.iter_bytes():
            _reste(fin)
            if len(donnees) + len(bloc) > max_corps:
                raise _Refus("Réponse SimpleSync trop volumineuse.")
            donnees.extend(bloc)
        _reste(fin)
    out = json.loads(donnees.decode("utf-8"), object_pairs_hook=_objet)
    _reste(fin)
    if (not isinstance(out, dict) or out.get("jsonrpc") != "2.0" or type(out.get("id")) is not int
            or out["id"] != identifiant or "error" in out or not isinstance(out.get("result"), dict)):
        raise _Refus("Réponse SimpleSync non reconnue.")
    return out["result"]


def _qualifier(url: str, jeton: str, allowed: list[str], sortie: dict, user_agent: str) -> dict[str, bool]:
    fin = time.monotonic() + DUREE
    with httpx.Client(verify=True, follow_redirects=False, trust_env=False, headers={
        "Authorization": "Bearer " + jeton, "Accept": "application/json, text/event-stream",
        "Accept-Encoding": "identity", "User-Agent": user_agent,
    }) as client:
        initial = _appel(client, url, allowed, fin, "initialize", {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "genealogiste-qualification", "version": "1"},
        }, 1, sortie=sortie)
        if (initial.get("protocolVersion") not in VERSIONS
                or not isinstance(initial.get("serverInfo"), dict)
                or initial["serverInfo"].get("name") != "obsisync"
                or not isinstance(initial.get("capabilities"), dict)
                or not isinstance(initial["capabilities"].get("tools"), dict)):
            raise _Refus("Serveur ou protocole SimpleSync non reconnu.")
        client.headers["MCP-Protocol-Version"] = initial["protocolVersion"]
        _appel(client, url, allowed, fin, "notifications/initialized", {}, sortie=sortie)
        outils, curseur, vus, total = dict.fromkeys(OUTILS, False), None, set(), 0
        for page in range(MAX_PAGES):
            params = {"cursor": curseur} if curseur is not None else {}
            resultat = _appel(client, url, allowed, fin, "tools/list", params, page + 2, sortie=sortie)
            liste = resultat.get("tools")
            if not isinstance(liste, list):
                raise _Refus("Liste de capacités SimpleSync non reconnue.")
            total += len(liste)
            if total > MAX_OUTILS:
                raise _Refus("Nombre de capacités SimpleSync hors limites.")
            for outil in liste:
                if (not isinstance(outil, dict) or not isinstance(outil.get("name"), str)
                        or not _controle_texte(outil["name"], 128) or not outil["name"]):
                    raise _Refus("Liste de capacités SimpleSync non reconnue.")
                if outil["name"] in outils:
                    outils[outil["name"]] = True
            curseur = resultat.get("nextCursor")
            if curseur is None:
                if not all(outils[n] for n in OUTILS[:5]):
                    raise _Refus("Capacités de lecture SimpleSync incomplètes.")
                return outils
            if (not isinstance(curseur, str) or not curseur or not _controle_texte(curseur, 512)
                    or curseur in vus):
                raise _Refus("Pagination SimpleSync non reconnue.")
            vus.add(curseur)
        raise _Refus("Pagination SimpleSync hors limites.")


def controle(config, *, reseau: bool = False) -> dict:
    """Contrôle optionnel : réglages locaux, puis seulement protocole et noms des outils.

    Jamais de tools/call, de lecture de coffre ou d'activation d'écriture. Les
    exceptions sont ramenées à des messages fixes pour garder les notes locales
    utilisables même si la configuration distante est incorrecte.
    """
    valeurs = {nom: os.environ.get(PREFIXE + nom.upper(), "") for nom in ("url", "jeton", "coffre", "prefixe")}
    sortie = {"controle": "simple_sync", "etat": "ok", "detail": "SimpleSync non configuré ; coffre local conservé.",
              "reglages": {nom: bool(v) for nom, v in valeurs.items()}, "backend_distant": False,
              "reseau_effectue": False, "connexion": "non_testee"}
    if not valeurs["url"].strip():
        return sortie
    try:
        url, allowed = _valider(valeurs, config)
        distant = getattr(config, "notes_backend", "local") == "simple_sync"
        if distant:
            verifier_backend(config)
            sortie.update(backend_distant=True, automatique=accord_automatique())
        if not reseau or config.offline:
            sortie.update(etat="attention", detail=("Backend distant sélectionné ; connexion non testée." if distant
                          else "SimpleSync configuré ; connexion non testée, coffre local conservé."),
                          remede=REMEDE)
            return sortie
        sortie["outils"] = _qualifier(url, valeurs["jeton"], allowed, sortie, config.user_agent)
        sortie.update(connexion="ok", detail=("Connexion SimpleSync qualifiée ; backend distant sélectionné." if distant
                      else "Connexion SimpleSync qualifiée ; backend distant non sélectionné."))
        if distant and not all(sortie["outils"][n] for n in ("create_note", "update_note")):
            sortie.update(etat="attention", detail="Connexion SimpleSync qualifiée, mais droits d'écriture insuffisants.",
                          remede="Configurer un jeton dédié autorisant create_note et update_note pour ce coffre.")
    except _Refus as exc:
        sortie.update(etat="erreur", connexion="echec" if sortie["reseau_effectue"] else "non_testee",
                      detail=str(exc), remede=REMEDE)
    except Exception:
        # Aucune exception réseau, URL, métadonnée ou valeur d'environnement ne sort du module.
        sortie.update(etat="erreur", connexion="echec" if sortie["reseau_effectue"] else "non_testee",
                      detail="Qualification SimpleSync impossible ; configuration ou réponse non valide.", remede=REMEDE)
    return sortie


class SimpleSyncError(Exception):
    """Échec contrôlé, sans reprise d'un texte reçu du serveur."""


class IssueIndeterminee(SimpleSyncError):
    """Une écriture a pu atteindre le serveur ; aucun rejeu automatique autorisé."""


@dataclass(frozen=True)
class NoteDistante:
    chemin: str
    contenu: str = field(repr=False)
    empreinte: str


@dataclass(frozen=True)
class ResultatEcriture:
    etat: str
    note: NoteDistante
    copie: NoteDistante | None = None


MAX_NOTE = 2 * 1024 * 1024
MAX_REPONSE_BACKEND = 8 * 1024 * 1024
MAX_COFFRE = 64 * 1024 * 1024


def accord_automatique() -> bool:
    return os.environ.get(PREFIXE + "AUTO", "") == "oui"


def _parametres_backend(config):
    valeurs = {n: os.environ.get(PREFIXE + n.upper(), "") for n in ("url", "jeton", "coffre", "prefixe")}
    try:
        url, allowed = _valider(valeurs, config)
        if (getattr(config, "notes_backend", "local") != "simple_sync"
                or getattr(config, "notes_vivants", "masquer") != "masquer"
                or not valeurs["coffre"].strip() or not valeurs["prefixe"].strip()
                or os.environ.get(PREFIXE + "ACCORD_TRANSFERT", "") != "oui"):
            raise ValueError
        prefixe = valeurs["prefixe"].rstrip("/")
        if unicodedata.normalize("NFC", prefixe) != prefixe:
            raise ValueError
        return url, allowed, valeurs["jeton"], valeurs["coffre"], prefixe
    except Exception:
        raise SimpleSyncError("Configuration du coffre SimpleSync invalide ou transfert non autorisé.") from None


def motif_backend(config) -> str:
    """Pourquoi le coffre distant est inutilisable : noms des réglages à corriger, jamais leurs valeurs."""
    try:
        _parametres_backend(config)
        return ""
    except SimpleSyncError:
        pass
    lus = {n: os.environ.get(PREFIXE + n, "") for n in ("URL", "JETON", "COFFRE", "PREFIXE", "ACCORD_TRANSFERT")}
    noms = [PREFIXE + n for n in ("URL", "JETON", "COFFRE", "PREFIXE") if not lus[n].strip()]
    if lus["ACCORD_TRANSFERT"] != "oui":
        noms.append(PREFIXE + "ACCORD_TRANSFERT (valeur attendue : oui)")
    if getattr(config, "notes_vivants", "masquer") != "masquer":
        noms.append("GENEALOGISTE_NOTES_VIVANTS (valeur attendue : masquer)")
    if lus["URL"].strip():
        try:
            hote, port = urlsplit(lus["URL"]).hostname, urlsplit(lus["URL"]).port or 443
        except ValueError:
            hote, port = None, 443
        permis = [h.strip().lower() for h in getattr(config, "hotes_autorises", [])]
        if hote and hote.lower() not in permis and f"{hote.lower()}:{port}" not in permis:
            noms.append("GENEALOGISTE_HOTES_AUTORISES (hôte du coffre à déclarer)")
    detail = ("réglage manquant ou à corriger : " + ", ".join(noms) if noms else
              "valeur refusée parmi " + ", ".join(PREFIXE + n for n in ("URL", "JETON", "COFFRE", "PREFIXE")))
    return ("Coffre SimpleSync indisponible, " + detail + ". Corriger le .env puis redémarrer, ou revenir à "
            "GENEALOGISTE_NOTES_BACKEND=local. Aucun repli automatique vers un coffre local.")


def verifier_backend(config) -> None:
    _parametres_backend(config)


def reglages_backend(config) -> dict:
    verifier_backend(config)
    return {"backend_distant": True, "accord_transfert": True, "automatique": accord_automatique()}


def identite_backend(config) -> str:
    url, _, _, coffre, prefixe = _parametres_backend(config)
    return hashlib.sha256(json.dumps([url, coffre, prefixe], ensure_ascii=False).encode()).hexdigest()[:24]


def _chemin(chemin: str, *, markdown=True) -> str:
    if (not isinstance(chemin, str) or not chemin or not _controle_texte(chemin, 1024)
            or chemin.startswith("/") or any(c in chemin for c in '\\:*?"<>|')
            or unicodedata.normalize("NFC", chemin) != chemin
            or any(not p or p.startswith(".") or p.strip() != p for p in chemin.split("/"))
            or (markdown and not chemin.endswith(".md"))):
        raise SimpleSyncError("Chemin de note distante refusé.")
    return chemin


def _empreinte(texte: str) -> str:
    try:
        contenu = texte.encode("utf-8") if isinstance(texte, str) else None
    except UnicodeError:
        contenu = None
    if contenu is None or len(contenu) > MAX_NOTE:
        raise SimpleSyncError("Texte de note distante refusé ou trop volumineux.")
    return hashlib.sha256(contenu).hexdigest()


class Client:
    """Client borné du MCP officiel ; aucune suppression, aucun renommage ni rejeu."""

    def __init__(self, config):
        self._url, self._allowed, self._jeton, self._coffre, self._prefixe = _parametres_backend(config)
        if config.offline:
            raise SimpleSyncError("Coffre distant indisponible en mode hors ligne.")
        self._agent, self._http, self._id = config.user_agent, None, 0

    def __enter__(self):
        self._connecter()
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._http is not None:
            self._http.close()
            self._http = None

    def _rpc(self, methode, params, *, notification=False):
        self._id += 1
        try:
            return _appel(self._http, self._url, self._allowed, time.monotonic() + DUREE,
                          methode, params, None if notification else self._id, sortie={},
                          max_corps=MAX_REPONSE_BACKEND, max_requete=8 * 1024 * 1024)
        except Exception:
            raise SimpleSyncError("Échange avec le coffre SimpleSync impossible ou réponse non reconnue.") from None

    def _connecter(self):
        if self._http is not None:
            return
        self._http = httpx.Client(verify=True, follow_redirects=False, trust_env=False, headers={
            "Authorization": "Bearer " + self._jeton, "Accept": "application/json, text/event-stream",
            "Accept-Encoding": "identity", "User-Agent": self._agent,
        })
        try:
            r = self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "genealogiste-coffre", "version": "1"}})
            if (r.get("protocolVersion") not in VERSIONS or not isinstance(r.get("serverInfo"), dict)
                    or r["serverInfo"].get("name") != "obsisync"):
                raise SimpleSyncError("Serveur SimpleSync non reconnu.")
            self._http.headers["MCP-Protocol-Version"] = r["protocolVersion"]
            self._rpc("notifications/initialized", {}, notification=True)
        except Exception:
            self.close()
            raise SimpleSyncError("Initialisation du coffre SimpleSync impossible.") from None

    def _outil(self, nom, arguments):
        self._connecter()
        r = self._rpc("tools/call", {"name": nom, "arguments": {"vault": self._coffre, **arguments}})
        blocs = r.get("content")
        if (type(r.get("isError")) is not bool or not isinstance(blocs, list) or len(blocs) != 1
                or not isinstance(blocs[0], dict) or blocs[0].get("type") != "text"
                or not isinstance(blocs[0].get("text"), str)):
            raise SimpleSyncError("Résultat du coffre SimpleSync non reconnu.")
        return blocs[0]["text"], r["isError"]

    def _complet(self, chemin):
        return self._prefixe + "/" + _chemin(chemin)

    def lire(self, chemin: str) -> NoteDistante | None:
        complet = self._complet(chemin)
        texte, erreur = self._outil("read_note", {"path": complet})
        if erreur:
            debut = json.dumps(complet, ensure_ascii=False) + " does not exist in vault "
            if texte.startswith(debut):
                try:
                    if json.loads(texte[len(debut):]) == self._coffre:
                        return None
                except ValueError:
                    pass
            raise SimpleSyncError("Lecture de note distante refusée.")
        motif = re.escape("path: " + complet) + r"\nmodified: \d{4}-\d{2}-\d{2} \d{2}:\d{2}\nhash: ([0-9a-f]{64})\n\n"
        m = re.match(motif, texte)
        if m is None:
            raise SimpleSyncError("En-tête de note distante non reconnu.")
        contenu = texte[m.end():]
        if _empreinte(contenu) != m[1]:
            raise SimpleSyncError("Empreinte de note distante incohérente.")
        return NoteDistante(chemin, contenu, m[1])

    def inventaire(self) -> dict[str, NoteDistante]:
        texte, erreur = self._outil("list_notes", {"folder": self._prefixe, "limit": 5000})
        if erreur:
            raise SimpleSyncError("Inventaire distant refusé.")
        debut_vide = f'No files in folder {json.dumps(self._prefixe, ensure_ascii=False)} of vault '
        if texte.startswith(debut_vide) and texte.endswith("."):
            try:
                if json.loads(texte[len(debut_vide):-1]) == self._coffre:
                    return {}
            except ValueError:
                pass
        lignes = texte.splitlines()
        if not lignes or len(lignes) > 5000:
            raise SimpleSyncError("Inventaire distant incomplet ou non reconnu.")
        chemins, vus, composants = [], set(), {}
        for ligne in lignes:
            m = re.fullmatch(r"(.+)  \((?:\d+ B|\d+\.\d KB|\d+\.\d MB), \d{4}-\d{2}-\d{2} \d{2}:\d{2}\)", ligne)
            if m is None or not m[1].startswith(self._prefixe + "/"):
                raise SimpleSyncError("Inventaire distant incomplet ou non reconnu.")
            relatif = _chemin(m[1][len(self._prefixe) + 1:], markdown=False)
            cle = relatif.casefold()
            if cle in vus:
                raise SimpleSyncError("Collision de chemins dans le coffre distant.")
            vus.add(cle)
            morceaux = relatif.split("/")
            for n in range(1, len(morceaux) + 1):
                partie = "/".join(morceaux[:n])
                if composants.setdefault(partie.casefold(), partie) != partie:
                    raise SimpleSyncError("Collision de chemins dans le coffre distant.")
            if relatif.endswith(".md"):
                chemins.append(relatif)
        out, volume = {}, 0
        for p in chemins:
            note = self.lire(p)
            if note is None:
                raise SimpleSyncError("Le coffre distant a changé pendant son inventaire.")
            volume += len(note.contenu.encode("utf-8"))
            if volume > MAX_COFFRE:
                raise SimpleSyncError("Le coffre distant dépasse le volume maximal autorisé.")
            out[p] = note
        return out

    def ecrire(self, chemin: str, contenu: str, base: NoteDistante | None) -> ResultatEcriture:
        complet, attendu = self._complet(chemin), _empreinte(contenu)
        if base is not None and (not isinstance(base, NoteDistante) or base.chemin != chemin
                                 or _empreinte(base.contenu) != base.empreinte):
            raise SimpleSyncError("Base de note distante incohérente.")
        if base is not None and base.empreinte == attendu:
            actuelle = self.lire(chemin)
            if actuelle is not None and actuelle.empreinte == attendu:
                return ResultatEcriture("enregistre", actuelle)
            raise SimpleSyncError("La note distante a changé depuis sa lecture.")
        arguments = {"path": complet, "content": contenu}
        if base is not None:
            arguments["base_hash"] = base.empreinte
        try:
            texte, erreur = self._outil("update_note" if base is not None else "create_note", arguments)
            if erreur:
                raise SimpleSyncError("Écriture distante refusée ; vérifier les droits et les conflits.")
            verbe = "Saved" if base is not None else "Created"
            m = re.fullmatch(re.escape(verbe + " " + complet) + r" \(hash ([0-9a-f]{64})\)\.", texte)
            fusion = re.fullmatch(re.escape("Saved " + complet) + r"; it had changed meanwhile, so both versions were merged \(hash ([0-9a-f]{64})\)\.", texte) if base is not None else None
            if m is not None or fusion is not None:
                empreinte = (m or fusion)[1]
                actuelle = self.lire(chemin)
                if actuelle is None or actuelle.empreinte != empreinte or (m is not None and empreinte != attendu):
                    raise IssueIndeterminee("Écriture distante non confirmée après relecture.")
                return ResultatEcriture("fusion" if fusion else "enregistre", actuelle)
            debut = complet + " had overlapping changes made meanwhile, so it was left as it is and your version was saved as "
            if base is not None and texte.startswith(debut) and texte.endswith("."):
                cp = texte[len(debut):-1]
                if not cp.startswith(self._prefixe + "/"):
                    raise ValueError
                relatif = _chemin(cp[len(self._prefixe) + 1:])
                p, copie_path = PurePosixPath(chemin), PurePosixPath(relatif)
                if (copie_path.parent != p.parent or not copie_path.name.startswith(p.stem + " (conflict ")
                        or re.fullmatch(re.escape(p.stem) + r" \(conflict \d{4}-\d{2}-\d{2} \d{4} .+\)\.md", copie_path.name) is None):
                    raise ValueError
                copie, actuelle = self.lire(relatif), self.lire(chemin)
                if copie is None or actuelle is None or copie.empreinte != attendu:
                    raise ValueError
                return ResultatEcriture("conflit", actuelle, copie)
            raise ValueError
        except SimpleSyncError as exc:
            if type(exc) is SimpleSyncError and str(exc).startswith("Écriture distante refusée"):
                raise
            raise IssueIndeterminee("Issue de l'écriture distante indéterminée ; aucun rejeu automatique.") from None
        except Exception:
            raise IssueIndeterminee("Issue de l'écriture distante indéterminée ; aucun rejeu automatique.") from None
