"""Notes « Courrier » du coffre Obsidian (#470) : ``<notes>/courriers/<id>.md``, sur le modèle du kit
(``obsidian/modeles/Courrier.md`` : type, personne, destinataire, objet, envoye_le, reponse_le).

L'identifiant d'un courrier est le nom de sa note, sans extension. Une note écrite à la main d'après le modèle est
acceptée à l'envoi si elle porte ``personne_id`` (identifiant de l'arbre, pour la garde des vivants). Le texte
envoyé est celui de la section « ## Texte envoyé », que l'utilisateur peut corriger dans Obsidian avant l'envoi.
Rien n'est écrasé : un brouillon de même nom reçoit un suffixe « (n) » ; après l'envoi, seule la ligne
``envoye_le`` du frontmatter change."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ..chemins import CheminRefuse, nom_simple, sous
from ..notes import _frontmatter, _safe, _split
from .releve import mid_sur
from .repertoire import _lignes
from .smtp import adresse_valide

DOSSIER = "courriers"
SECTION = "## Texte envoyé"
SANS_PERSONNE = "sans_personne"  # champ du frontmatter, à la place de personne et personne_id
OBJET_MAX, CORPS_MAX = 200, 20000
# statut d'un courrier (#478) : brouillon -> envoye -> repondu, posés par le serveur ; clos, posé par
# l'utilisateur dans Obsidian, n'est jamais remplacé
BROUILLON, ENVOYE, REPONDU, CLOS = "brouillon", "envoye", "repondu", "clos"


class CourrierError(RuntimeError):
    pass


@dataclass
class Courrier:
    id: str
    chemin: Path
    champs: dict[str, str]
    texte: str


def _valeur(brut: str) -> str:
    v = brut.strip()
    if v.startswith('"'):
        try:
            return str(json.loads(v))
        except ValueError:
            return v.strip('"')
    return "" if v in ("null", "~") else v.strip("'")


def _champs(lignes: list[str]) -> dict[str, str]:
    out = {}
    for ligne in lignes:
        cle, sep, valeur = ligne.partition(":")
        if sep and cle.strip() and not cle.startswith((" ", "\t", "-", "#")):
            out[cle.strip()] = _valeur(valeur)
    return out


def _texte_envoye(corps: str) -> str:
    m = re.search(rf"^{re.escape(SECTION)}[ \t]*$", corps, flags=re.M)
    if not m:
        return ""
    suite = corps[m.end():]
    fin = re.search(r"^## ", suite, flags=re.M)
    return (suite[:fin.start()] if fin else suite).strip()


def controler(destinataire: str, objet: str, corps: str) -> tuple[str, str, str, str]:
    """(nom, adresse, objet, corps) contrôlés ; CourrierError sinon."""
    try:
        nom, adresse = adresse_valide(destinataire)
    except ValueError as exc:
        raise CourrierError(f"destinataire : {exc}") from exc
    objet = " ".join((objet or "").split()) if not re.search(r"[\r\n\0]", objet or "") else ""
    if not objet or len(objet) > OBJET_MAX:
        raise CourrierError(f"objet : une ligne non vide de {OBJET_MAX} caractères au plus")
    corps = (corps or "").strip()
    if not corps or len(corps) > CORPS_MAX:
        raise CourrierError(f"corps : texte non vide de {CORPS_MAX} caractères au plus")
    if re.search(r"^## ", corps, flags=re.M):
        raise CourrierError("corps : pas de titre Markdown « ## » (il couperait le texte envoyé)")
    return nom, adresse, objet, corps


def creer(notes_dir: Path, personne_id: str, lien_personne: str, destinataire: str, objet: str, corps: str,
          jour: date, service: str = "", contact: str = "", suite: dict[str, str] | None = None,
          avertissement: str = "") -> Courrier:
    """Crée la note du brouillon. ``service`` : lien ``[[Fiche]]`` vers la fiche du répertoire (#476) et
    ``contact`` : nom du contact retenu ; l'adresse reste écrite en clair dans ``destinataire``. ``suite``
    (#478) : champs d'une réponse ou d'une relance (``suite_de``, ``nature``, ``en_reponse_a``, ``references``,
    ``message_source``), posés par le serveur. ``avertissement`` : mise en garde du serveur (destinataire non
    vérifié) écrite dans la section « Demande », pour que l'utilisateur la lise en relisant la note."""
    nom, adresse, objet, corps = controler(destinataire, objet, corps)
    dossier = Path(notes_dir) / DOSSIER
    dossier.mkdir(parents=True, exist_ok=True)
    base = f"{jour.isoformat()} {_safe(nom or adresse, 50)} - {_safe(objet, 60)}".strip(" -")
    ident, n = base, 1
    while (dossier / f"{ident}.md").exists():
        n += 1
        ident = f"{base} ({n})"
    sujet = ({"personne": lien_personne, "personne_id": personne_id} if personne_id
             else {SANS_PERSONNE: "oui"})  # courrier institutionnel sans personne de l'arbre
    champs = {"type": "courrier", "statut": BROUILLON, **sujet,
              "destinataire": f"{nom} <{adresse}>" if nom else adresse, "objet": objet}
    if service:
        champs.update(service=service, contact=contact)
    champs.update({k: v for k, v in (suite or {}).items() if v})
    entete = _frontmatter(champs, ["envoye_le:", "reponse_le:"])
    garde = " ".join(re.sub(r"[`\[\]<>|#]", "", avertissement or "").split())
    pour = (f"pour {lien_personne} ({personne_id})" if personne_id
            else "sans personne de l'arbre (courrier institutionnel)")
    texte = (f"{entete}# {objet}\n\n## Demande\n\nBrouillon préparé le {jour.isoformat()} {pour}. "
             "À relire et corriger avant l'envoi.\n\n"
             + (f"> **Attention.** {garde}\n\n" if garde else "")
             + f"{SECTION}\n\n{corps}\n\n## Réponse\n")
    chemin = dossier / f"{ident}.md"
    with chemin.open("x", encoding="utf-8") as f:  # création exclusive : jamais d'écrasement
        f.write(texte)
    return Courrier(ident, chemin, {**champs, "envoye_le": "", "reponse_le": ""}, corps)


def sans_personne(courrier: Courrier) -> bool:
    """Note d'un courrier institutionnel sans personne de l'arbre (``sans_personne: "oui"``)."""
    return courrier.champs.get(SANS_PERSONNE, "").strip().lower() == "oui"


def lire(notes_dir: Path, ident: str) -> Courrier:
    ident = (ident or "").strip().removesuffix(".md")
    try:
        chemin = sous(Path(notes_dir) / DOSSIER, nom_simple(ident + ".md"))
    except CheminRefuse as exc:
        raise CourrierError(f"id : {exc}") from exc
    if not chemin.is_file():
        raise CourrierError(f"Courrier introuvable : {DOSSIER}/{ident}.md (id = nom de la note, sans extension).")
    lignes, corps = _split(chemin.read_text(encoding="utf-8"))
    champs = _champs(lignes)
    if champs.get("type") != "courrier":
        raise CourrierError(f"{DOSSIER}/{ident}.md n'est pas une note de courrier (type: courrier attendu).")
    return Courrier(ident, chemin, champs, _texte_envoye(corps))


def _poser(lignes: list[str], cle: str, valeur: str) -> list[str]:
    ligne = f"{cle}: {valeur}"
    if any(x.startswith(cle + ":") for x in lignes):
        return [ligne if x.startswith(cle + ":") else x for x in lignes]
    return [*lignes, ligne]


def _reecrire(courrier: Courrier, champs: dict[str, str], ajout: str = "") -> None:
    """Pose des champs du frontmatter et ajoute un texte en fin de note, sans toucher au reste ; remplacement
    atomique."""
    lignes, corps = _split(courrier.chemin.read_text(encoding="utf-8"))
    for cle, valeur in champs.items():
        lignes = _poser(lignes, cle, valeur)
    if ajout:
        corps = corps.rstrip("\n") + "\n\n" + ajout.rstrip("\n") + "\n"
    tmp = courrier.chemin.with_name(courrier.chemin.name + ".tmp")
    tmp.write_text("---\n" + "\n".join(lignes) + "\n---\n" + corps, encoding="utf-8")
    os.replace(tmp, courrier.chemin)


def fil_sortant(courrier: Courrier) -> tuple[str, tuple[str, ...]]:
    """(In-Reply-To, References) d'une réponse ou d'une relance, lus dans la note ; contrôlés à l'envoi."""
    return courrier.champs.get("en_reponse_a", "").strip(), tuple(courrier.champs.get("references", "").split())


def noter_suite(origine: Courrier, suite: Courrier, jour: date) -> None:
    """Consigne dans la note du courrier d'origine l'envoi d'une relance ou d'une réponse : une ligne datée en
    fin de note (fil de la conversation), et ``relance_le`` pour une relance."""
    relance = suite.champs.get("nature") == "relance"
    titre = f"### Relance du {jour.isoformat()}" if relance else f"### Réponse envoyée le {jour.isoformat()}"
    _reecrire(origine, {"relance_le": jour.isoformat()} if relance else {},
              f"{titre}\n\n- Note : [[{suite.id}]]\n- À : `{_code(suite.champs.get('destinataire', ''))}`")


def _code(valeur) -> str:
    return " ".join(str(valeur).split()).replace("`", "'")[:200]


def marquer_envoye(courrier: Courrier, jour: date, message_id: str = "") -> None:
    """Renseigne ``envoye_le`` (et ``message_id``, qui rattache les réponses, #473) dans le frontmatter."""
    champs = {"envoye_le": jour.isoformat()}
    if courrier.champs.get("statut") != CLOS:
        champs["statut"] = json.dumps(ENVOYE)
    if re.fullmatch(r"<[^<>\s\"]{3,250}>", message_id or ""):
        champs["message_id"] = json.dumps(message_id)
    _reecrire(courrier, champs)
    courrier.champs.update(envoye_le=jour.isoformat(), message_id=message_id,
                           statut=CLOS if courrier.champs.get("statut") == CLOS else ENVOYE)


def poser_service(courrier: Courrier, service: str, contact: str = "") -> None:
    """Rattache la note à la fiche du répertoire (#476) : lignes ``service`` (lien ``[[Fiche]]``) et ``contact``
    du frontmatter, posées seulement si elles sont absentes ou vides."""
    champs = {k: json.dumps(v, ensure_ascii=False) for k, v in (("service", service), ("contact", contact))
              if v and not courrier.champs.get(k)}
    if champs:
        _reecrire(courrier, champs)
        courrier.champs.update({k: json.loads(v) for k, v in champs.items()})


def tous(notes_dir: Path) -> list[Courrier]:
    """Notes de courrier du dossier, brouillons compris ; notes illisibles ignorées."""
    out = []
    dossier = Path(notes_dir) / DOSSIER
    for chemin in sorted(dossier.glob("*.md")) if dossier.is_dir() else []:
        try:
            out.append(lire(notes_dir, chemin.stem))
        except (CourrierError, OSError, UnicodeDecodeError):
            continue
    return out


def envoyes(notes_dir: Path) -> list[Courrier]:
    """Courriers envoyés (``envoye_le`` renseigné) du dossier, notes illisibles ignorées."""
    return [c for c in tous(notes_dir) if c.champs.get("envoye_le")]


def _cloture(texte: str) -> str:
    """Clôture de bloc de code plus longue que toute suite d'accents graves du texte."""
    return "`" * max(3, max((len(m) for m in re.findall(r"`+", texte)), default=0) + 1)


def marque_reponse(reference: str) -> str:
    return f"(réf. {reference})"


def deja_enregistree(courrier: Courrier, reference: str) -> bool:
    return marque_reponse(reference) in courrier.chemin.read_text(encoding="utf-8")


_MARQUE = re.compile(r"^### .*\(réf\. (E?\d{1,12}-\d{1,12})\)[ \t]*$")


def references_rangees(courrier: Courrier) -> set[str]:
    """Références des messages rangés dans la note : titres « ### … (réf. 12-345) » écrits par le serveur. Un
    titre recopié dans un bloc de code (texte reçu) ne compte pas."""
    try:
        corps = _split(courrier.chemin.read_text(encoding="utf-8"))[1]
    except (OSError, UnicodeDecodeError):
        return set()
    return {m.group(1) for _, ligne, code in _lignes(corps) if not code and (m := _MARQUE.match(ligne.rstrip("\r\n")))}


def rattaches(courrier: Courrier) -> list[tuple[str, str]]:
    """(référence, clé du message) des messages rattachés à la note, lus dans ``rattaches`` du frontmatter : la
    clé est le Message-ID s'il est réutilisable tel quel, sinon une empreinte « mid:… », ou vide."""
    try:
        valeurs = json.loads(courrier.champs.get("rattaches") or "[]")
    except ValueError:
        return []
    return [(ref, cle) for ref, _, cle in (str(v).partition(" ") for v in (valeurs if isinstance(valeurs, list) else []))]


def cle_message(message_id: str) -> str:
    """Clé d'un Message-ID venu d'un tiers, sûre à écrire dans un frontmatter : lui-même s'il est réutilisable
    tel quel (``releve.mid_sur``), sinon son empreinte."""
    mid = (message_id or "").strip()
    return mid_sur(mid) or ("mid:" + hashlib.sha256(mid.encode("utf-8", "replace")).hexdigest()[:32] if mid else "")


def liens(notes: list[Courrier]) -> dict[str, str]:
    """Messages déjà rattachés, toutes notes confondues : {référence ou clé du message: id du courrier}. Un
    message ne se rattache qu'une fois (#478) : par sa référence (UIDVALIDITY-UID) ou par son Message-ID, qui
    survit à une renumérotation de la boîte."""
    out: dict[str, str] = {}
    for c in notes:
        for reference in references_rangees(c):
            out.setdefault(reference, c.id)
        for reference, cle in rattaches(c):
            for valeur in (reference, cle):
                if valeur:
                    out.setdefault(valeur, c.id)
    return out


def lien_nu(valeur: str) -> str:
    return re.sub(r"^\[\[|(\|[^\]]*)?\]\]$", "", (valeur or "").strip()).strip()


def racine(courrier: Courrier, notes: list[Courrier]) -> Courrier:
    """Premier courrier de la conversation : ``suite_de`` remonté (réponses et relances pointent leur origine)."""
    par_id = {c.id: c for c in notes}
    for _ in range(10):
        parent = par_id.get(lien_nu(courrier.champs.get("suite_de", "")))
        if parent is None or parent.id == courrier.id:
            break
        courrier = parent
    return courrier


def fils(notes: list[Courrier]) -> dict[str, frozenset[str]]:
    """Par courrier d'origine, Message-ID connus de sa conversation : le sien, ceux de ses relances et réponses
    envoyées (notes ``suite_de``), ceux des messages qui lui ont été rattachés."""
    out: dict[str, set[str]] = {}
    for c in notes:
        ids = out.setdefault(racine(c, notes).id, set())
        if c.champs.get("message_id"):
            ids.add(c.champs["message_id"])
        ids |= {cle for _, cle in rattaches(c) if cle.startswith("<")}
    return {k: frozenset(v) for k, v in out.items()}


def enregistrer_reponse(courrier: Courrier, reference: str, jour: date, expediteur: str, objet: str, texte: str,
                        pieces: list[str], message_id: str = "") -> None:
    """Ajoute la réponse en fin de note (section « ## Réponse » créée au besoin) et renseigne ``reponse_le`` s'il
    est vide. Le texte reçu est un contenu externe : écrit dans un bloc de code, où ni titre, ni lien, ni requête
    Dataview ne sont actifs."""
    corps = _split(courrier.chemin.read_text(encoding="utf-8"))[1]

    def une_ligne(v) -> str:
        return " ".join(str(v).split()).replace("`", "'")[:200]

    cloture = _cloture(texte)
    bloc = [] if re.search(r"^## Réponse[ \t]*$", corps, flags=re.M) else ["## Réponse", ""]
    bloc += [f"### Réponse du {jour.isoformat()} {marque_reponse(reference)}", "",
             f"- De : `{une_ligne(expediteur)}`", f"- Objet : `{une_ligne(objet)}`"]
    bloc += [f"- Pièce jointe : [[{p}]]" for p in pieces]
    bloc += ["", "Texte reçu (contenu externe, non vérifié) :", "", cloture + "text", texte.strip(), cloture]
    champs = {} if courrier.champs.get("reponse_le") else {"reponse_le": jour.isoformat()}
    # lien mémorisé (#478) : référence et Message-ID, pour qu'un message ne se rattache jamais deux fois et
    # qu'une réponse puisse lui être adressée dans le même fil
    lies = [f"{r} {cle}".strip() for r, cle in rattaches(courrier) if r != reference]
    lies.append(f"{reference} {cle_message(message_id)}".strip())
    champs["rattaches"] = json.dumps(lies, ensure_ascii=False)
    if courrier.champs.get("statut") != CLOS:
        champs["statut"] = json.dumps(REPONDU)
    _reecrire(courrier, champs, "\n".join(bloc))
    courrier.champs.update({**champs, "statut": CLOS if courrier.champs.get("statut") == CLOS else REPONDU})
