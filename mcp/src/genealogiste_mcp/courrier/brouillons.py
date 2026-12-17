"""Notes « Courrier » du coffre Obsidian (#470) : ``<notes>/courriers/<id>.md``, sur le modèle du kit
(``obsidian/modeles/Courrier.md`` : type, personne, destinataire, objet, envoye_le, reponse_le).

L'identifiant d'un courrier est le nom de sa note, sans extension. Une note écrite à la main d'après le modèle est
acceptée à l'envoi si elle porte ``personne_id`` (identifiant de l'arbre, pour la garde des vivants). Le texte
envoyé est celui de la section « ## Texte envoyé », que l'utilisateur peut corriger dans Obsidian avant l'envoi.
Rien n'est écrasé : un brouillon de même nom reçoit un suffixe « (n) » ; après l'envoi, seule la ligne
``envoye_le`` du frontmatter change."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ..chemins import CheminRefuse, nom_simple, sous
from ..notes import _frontmatter, _safe, _split
from .smtp import adresse_valide

DOSSIER = "courriers"
SECTION = "## Texte envoyé"
OBJET_MAX, CORPS_MAX = 200, 20000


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
          jour: date) -> Courrier:
    nom, adresse, objet, corps = controler(destinataire, objet, corps)
    dossier = Path(notes_dir) / DOSSIER
    dossier.mkdir(parents=True, exist_ok=True)
    base = f"{jour.isoformat()} {_safe(nom or adresse, 50)} - {_safe(objet, 60)}".strip(" -")
    ident, n = base, 1
    while (dossier / f"{ident}.md").exists():
        n += 1
        ident = f"{base} ({n})"
    champs = {"type": "courrier", "personne": lien_personne, "personne_id": personne_id,
              "destinataire": f"{nom} <{adresse}>" if nom else adresse, "objet": objet}
    entete = _frontmatter(champs, ["envoye_le:", "reponse_le:"])
    texte = (f"{entete}# {objet}\n\n## Demande\n\nBrouillon préparé le {jour.isoformat()} pour {lien_personne} "
             f"({personne_id}). À relire et corriger avant l'envoi.\n\n{SECTION}\n\n{corps}\n\n## Réponse\n")
    chemin = dossier / f"{ident}.md"
    with chemin.open("x", encoding="utf-8") as f:  # création exclusive : jamais d'écrasement
        f.write(texte)
    return Courrier(ident, chemin, {**champs, "envoye_le": "", "reponse_le": ""}, corps)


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


def marquer_envoye(courrier: Courrier, jour: date) -> None:
    """Renseigne ``envoye_le`` dans le frontmatter, sans toucher au reste ; remplacement atomique."""
    texte = courrier.chemin.read_text(encoding="utf-8")
    lignes, corps = _split(texte)
    ligne = f"envoye_le: {jour.isoformat()}"
    if any(x.startswith("envoye_le:") for x in lignes):
        lignes = [ligne if x.startswith("envoye_le:") else x for x in lignes]
    else:
        lignes.append(ligne)
    tmp = courrier.chemin.with_name(courrier.chemin.name + ".tmp")
    tmp.write_text("---\n" + "\n".join(lignes) + "\n---\n" + corps, encoding="utf-8")
    os.replace(tmp, courrier.chemin)
    courrier.champs["envoye_le"] = jour.isoformat()
