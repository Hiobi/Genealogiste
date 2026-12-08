"""Fonds dédiés des services Mnesys Expo hors AD59 (#392) : état de chaque fonds, service par service.

Un fonds est **ouvert** quand son formulaire dédié est déclaré dans ``recherche_registres.formulaires`` du référentiel
(relevé sur réponse réelle, date dans ``releves``) ; sinon son état est consigné dans
``referentiels/mnesys_fonds.json`` avec la date du relevé, le motif et la page consultée :

- ``absent`` : aucun formulaire dédié sur les pages des fonds relevées (ce n'est pas la preuve que le fonds
  n'existe pas : il peut être en salle de lecture ou décrit dans un inventaire) ;
- ``nominatif`` : le seul formulaire interroge par nom de personne ; aucun nom n'est envoyé, il reste fermé ;
- ``non_etabli`` : formulaire relevé mais pas exploitable en l'état (notices sans image, page sans réponse…) ;
- ``bloque`` : recherche interdite par le ``robots.txt`` ou protection anti-robot ; aucun contournement.

Aucun réseau ici : lecture du référentiel embarqué seulement (utilisé par ``archives_registres`` pour ses refus,
par le tableau de ``docs/couverture-archives.md`` et par les tests).
"""

from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

PATH = Path(__file__).parent / "referentiels" / "mnesys_fonds.json"
# Hypothèques : trois formulaires, un par étape de la méthode (indicateur, table alphabétique, répertoire)
FORMULAIRES_HYP = {"indicateur": "hypotheques_indicateur", "tables": "hypotheques_tables",
                   "repertoires": "hypotheques_repertoires"}
# fonds -> (type_acte d'archives_registres, clés de formulaire du référentiel qui l'ouvrent)
FONDS = {"recensements": ("REC", ("recensements",)), "matricules": ("RM", ("matricules",)),
         "successions": ("SUCC", ("successions",)), "hypotheques": ("HYP", tuple(FORMULAIRES_HYP.values())),
         "cadastre": ("CAD", ("cadastre",)), "fiches_deces": ("FD", ())}
STATUTS = {"absent": "aucun formulaire dédié sur les pages des fonds relevées",
           "nominatif": "formulaire par nom de personne : aucun nom envoyé, non ouvert",
           "non_etabli": "formulaire relevé, non exploitable en l'état",
           "bloque": "recherche interdite (robots.txt) ou protégée : aucun contournement"}


@lru_cache(maxsize=1)
def referentiel() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


def fonds_du_type(type_acte: str) -> str | None:
    """Fonds d'un type_acte d'archives_registres (HYPI, HYPT, HYPR : hypotheques)."""
    t = (type_acte or "").upper()
    t = "HYP" if t in ("HYPI", "HYPT", "HYPR") else t
    return next((f for f, (code, _) in FONDS.items() if code == t), None)


def etat(service: dict, fonds: str) -> dict:
    """État d'un fonds pour un service : ``{"etat": "ouvert", "releve_le": …}`` si ses formulaires sont déclarés,
    sinon l'entrée consignée (``etat`` = statut, ``releve_le``, ``motif``, ``reference``), sinon ``inconnu``."""
    rr = service.get("recherche_registres") or {}
    formulaires, releves = rr.get("formulaires") or {}, rr.get("releves") or {}
    cles = FONDS[fonds][1]
    if cles and all(c in formulaires for c in cles):
        dates = sorted({releves.get(c) or rr.get("releve_le") for c in cles} - {None})
        return {"etat": "ouvert", "releve_le": dates[-1] if dates else None}
    note = (referentiel()["non_ouverts"].get(service.get("code", "")) or {}).get(fonds)
    if note:
        return {"etat": note["statut"], **{k: v for k, v in note.items() if k != "statut"}}
    return {"etat": "inconnu"}


def motif_refus(service: dict, type_acte: str) -> str:
    """Phrase ajoutée à un refus d'archives_registres : état consigné du fonds pour ce service, ou ''."""
    fonds = fonds_du_type(type_acte)
    if not fonds:
        return ""
    e = etat(service, fonds)
    if e["etat"] in ("ouvert", "inconnu"):
        return ""
    return (f" État relevé le {e['releve_le']} ({e['etat']}) : {e['motif']}"
            + (f" Page consultée : {e['reference']}." if e.get("reference") else ""))


def valider(services) -> list[str]:
    """Problèmes de format de mnesys_fonds.json, et contradictions avec les formulaires déclarés."""
    errs: list[str] = []
    data = referentiel()
    par_code = {s.get("code"): s for s in services}
    if not isinstance(data.get("non_ouverts"), dict):
        return ["mnesys_fonds.json : non_ouverts = {service: {fonds: {statut, releve_le, motif, reference}}}"]
    for code, fonds in data["non_ouverts"].items():
        svc = par_code.get(code)
        acces = (svc or {}).get("visionneuse_acces") or {}
        if not svc or acces.get("editeur") != "naoned":
            errs.append(f"mnesys_fonds.json : {code} n'est pas un service Mnesys du référentiel")
            continue
        if not isinstance(fonds, dict):
            errs.append(f"mnesys_fonds.json : {code} : {{fonds: état}} attendu")
            continue
        for nom, note in fonds.items():
            ou = f"mnesys_fonds.json : {code}.{nom}"
            if nom not in FONDS:
                errs.append(f"{ou} : fonds inconnu ({', '.join(FONDS)})")
                continue
            if not isinstance(note, dict) or note.get("statut") not in STATUTS:
                errs.append(f"{ou} : statut parmi {', '.join(STATUTS)}")
                continue
            try:
                date.fromisoformat(note.get("releve_le") or "")
            except ValueError:
                errs.append(f"{ou} : releve_le doit être une date ISO")
            if not isinstance(note.get("motif"), str) or len(note["motif"].strip()) < 10:
                errs.append(f"{ou} : motif obligatoire")
            ref = note.get("reference")
            if ref is not None and (not isinstance(ref, str) or urlsplit(ref).scheme != "https"
                                    or not re.search(r"\.", urlsplit(ref).hostname or "")):
                errs.append(f"{ou} : reference = URL https de la page consultée")
            cles = FONDS[nom][1]
            formulaires = (svc.get("recherche_registres") or {}).get("formulaires") or {}
            if cles and any(c in formulaires for c in cles):
                errs.append(f"{ou} : fonds consigné non ouvert alors que son formulaire est déclaré")
    return errs


def tableau(services) -> list[str]:
    """Lignes Markdown du tableau service × fonds des services Mnesys hors AD59 (docs/couverture-archives.md)."""
    lignes = ["| Service | " + " | ".join(f"{f} ({FONDS[f][0]})" for f in FONDS) + " |",
              "|---|" + "---|" * len(FONDS)]
    codes = set(referentiel()["non_ouverts"])
    for s in services:
        acces = s.get("visionneuse_acces") or {}
        if s.get("code") == "AD59" or acces.get("editeur") != "naoned" or not (
                s.get("recherche_registres") or s.get("code") in codes):
            continue
        cellules = []
        for f in FONDS:
            e = etat(s, f)
            cellules.append(e["etat"] if e["etat"] == "inconnu" else f"{e['etat']} ({e.get('releve_le') or '?'})")
        lignes.append(f"| {s['code']} | " + " | ".join(cellules) + " |")
    return lignes
