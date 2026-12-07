"""Veille de dérive des formulaires déclarés des services Mnesys hors AD59 (#392), sur le modèle de la veille AD59
(#380, ``veille_ad59``) dont elle reprend la lecture et la comparaison.

Aucun outil MCP : étape réseau explicite du mainteneur, ``scripts/veiller_mnesys.py`` (``make veille-mnesys``).
Chaque formulaire déclaré dans ``recherche_registres.formulaires`` du référentiel est comparé au contrat relevé
(``referentiels/mnesys_formulaires.json`` : UUID servi, titre et champs). Un passage ne dépasse pas un **budget**
de requêtes (``BUDGET`` par défaut) : les formulaires jamais vérifiés passent d'abord, puis les plus anciennement
vérifiés d'après le journal (source ``veille_mnesys``), de sorte que des passages successifs couvrent tous les
services sans requête massive. Les requêtes passent par le client HTTP du dépôt (politique réseau, intervalle et
plafond par hôte, coupe-circuit), sans cache, espacées de ``PAUSE`` secondes ; après un échec qui vaut pour tout un
hôte (défi, coupe-circuit, 429, 5xx, réseau), ses formulaires suivants ne sont pas demandés.

Une page de formulaire seulement : aucune recherche, aucune notice, aucune image, aucun nom de personne. Le
vocabulaire (communes, bureaux) n'est pas lu. Un écart est un signalement à vérifier, jamais une correction.
"""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from .. import archives
from . import veille_ad59
from .base import SourceContext, SourceError

PATH = Path(__file__).parent.parent / "referentiels" / "mnesys_formulaires.json"
SOURCE_JOURNAL = "veille_mnesys"
BUDGET = 20  # requêtes au plus par passage
PAUSE = veille_ad59.PAUSE
LIMITE = ("Veille indicative : un formulaire conforme ne prouve pas que ses résultats ni son vocabulaire sont "
          "inchangés ; un écart est à vérifier sur le site du service avant de corriger le référentiel.")
REMEDE = ("Vérifier le formulaire sur le site du service ; si le changement est confirmé, corriger le référentiel "
          "(archives_fr.json, recherche_registres) et les tests, puis réenregistrer le contrat : "
          "scripts/veiller_mnesys.py --enregistrer-contrat --services <code> (docs/veille-ad59.md, services Mnesys).")


@lru_cache(maxsize=1)
def contrat() -> dict:
    """Contrat relevé : ``{"releve_le", "services": {code: {"releve_le", "formulaires": {clé: {uuid, titre,
    champs}}}}}``."""
    return json.loads(PATH.read_text(encoding="utf-8"))


def formulaires_declares(services: list[str] | None = None) -> list[dict]:
    """Formulaires déclarés au référentiel, hors AD59 (sa veille est propre) : service, clé, UUID et URL."""
    connus = {s["code"]: s for s in archives.services() if s.get("recherche_registres") and s["code"] != "AD59"}
    inconnus = [c for c in services or [] if c not in connus]
    if inconnus:
        raise ValueError(f"Service(s) sans formulaire Mnesys déclaré : {', '.join(inconnus)} ; "
                         f"connus : {', '.join(sorted(connus))}.")
    out = []
    for code in sorted(services or connus):
        s = connus[code]
        host = s["site"].rstrip("/")
        for cle, uuid in sorted(s["recherche_registres"]["formulaires"].items()):
            out.append({"service": code, "cle": cle, "formulaire": uuid, "url": f"{host}/search/form/{uuid}"})
    return out


def _derniers(ctx: SourceContext) -> dict[str, str]:
    """URL de formulaire -> date de sa dernière vérification (passages précédents du journal)."""
    vus: dict[str, str] = {}
    for e in ctx.journal.entries(source=SOURCE_JOURNAL, limite=1000):
        for url in (e.get("parametres") or {}).get("verifies") or []:
            vus[url] = max(vus.get(url, ""), e["date"])
    return vus


def _lire(passage, url: str) -> tuple[dict | None, SourceError | None]:
    try:
        return veille_ad59.lire_formulaire(passage.lire(url)), None
    except SourceError as exc:
        return None, exc


def sonder(ctx: SourceContext, services: list[str] | None = None, budget: int = BUDGET,
           passage=None) -> dict:
    """Un passage : au plus ``budget`` requêtes, une par formulaire, dans l'ordre de rotation. États : conforme,
    derive (titre, champs ou UUID servi changés), disparu (HTTP 404), non_reconnu (page sans le formulaire),
    non_verifie (réseau, protection, aucun contrat : aucune conclusion), reporte (budget atteint)."""
    if type(budget) is not int or budget < 1:
        raise ValueError("budget : entier à partir de 1.")
    passage = passage or veille_ad59._Passage(ctx)
    attendus = contrat()["services"]
    derniers = _derniers(ctx)
    formes = sorted(formulaires_declares(services), key=lambda f: (derniers.get(f["url"], ""), f["service"], f["cle"]))
    resultats, arrets, emises, verifies = [], {}, 0, []
    for f in formes:
        r = dict(f, derniere_verification=derniers.get(f["url"]))
        resultats.append(r)
        hote = urlsplit(f["url"]).hostname
        attendu = (attendus.get(f["service"]) or {}).get("formulaires", {}).get(f["cle"])
        if attendu is None:
            r.update(etat="non_verifie", message="Aucun contrat relevé pour ce formulaire (mnesys_formulaires.json).")
            continue
        if hote in arrets:
            r.update(etat="non_verifie", message=f"Non demandé : {arrets[hote]}")
            continue
        if emises >= budget:
            r.update(etat="reporte", message=f"Budget du passage atteint ({budget} requête(s)) : au prochain passage.")
            continue
        emises += 1
        lu, exc = _lire(passage, f["url"])
        if exc is not None:
            if exc.status == 404:
                r.update(etat="disparu", message="Formulaire introuvable (HTTP 404) : UUID retiré ou remplacé.")
                verifies.append(f["url"])
            else:
                r.update(etat="non_verifie", message=str(exc))
                if veille_ad59._bloquant(exc):
                    arrets[hote] = "échec précédent sur le même hôte, aucune nouvelle requête."
            continue
        verifies.append(f["url"])
        if lu is None:
            r.update(etat="non_reconnu", message="Page sans le formulaire de recherche attendu.")
            continue
        ecarts = veille_ad59.comparer(attendu, lu)
        if lu["uuid"] and lu["uuid"] != f["formulaire"]:
            ecarts["formulaire_servi"] = lu["uuid"]
        r.update(etat="derive" if ecarts else "conforme", titre=lu["titre"], **ecarts)
        if ecarts:
            r["champs_lus"] = lu["champs"]
    compte = {e: sum(r["etat"] == e for r in resultats)
              for e in ("conforme", "derive", "disparu", "non_reconnu", "non_verifie", "reporte")}
    derives = [f"{r['service']}/{r['cle']}" for r in resultats if r["etat"] in ("derive", "disparu", "non_reconnu")]
    non_verifies = [f"{r['service']}/{r['cle']}" for r in resultats if r["etat"] == "non_verifie"]
    resume = (f"{compte['conforme']} formulaire(s) conforme(s) sur {len(resultats)} déclaré(s), {emises} requête(s)"
              + (f" ; dérive : {', '.join(derives)}" if derives else "")
              + (f" ; non vérifié : {', '.join(non_verifies)}" if non_verifies else "")
              + (f" ; {compte['reporte']} reporté(s) au prochain passage" if compte["reporte"] else ""))
    jid = ctx.journal.add(
        source=SOURCE_JOURNAL, operation="formulaires",
        parametres={"services": services or "tous", "budget": budget, "verifies": verifies},
        statut="erreur" if emises and not verifies else "positif", nb_resultats=len(derives), resume=resume,
        references=[r["url"] for r in resultats if f"{r['service']}/{r['cle']}" in derives],
        note="Contrat relevé le " + contrat()["releve_le"] + ". " + LIMITE)
    return {"etat": "derive" if derives else "non_verifie" if non_verifies else "conforme",
            "contrat_releve_le": contrat()["releve_le"], "budget": budget, "requetes": emises,
            "compte": compte, "derives": derives, "non_verifies": non_verifies, "resume": resume,
            **({"remede": REMEDE} if derives else {}), "journal": jid, "formulaires": resultats, "limite": LIMITE}


def releve_contrat(ctx: SourceContext, services: list[str] | None = None, aujourdhui: date | None = None,
                   passage=None) -> dict:
    """Relevé du contrat (étape du mainteneur, après vérification d'une dérive) : une requête par formulaire
    déclaré des services demandés ; titre et champs lus. Rend ``{"contrat", "echecs"}`` ; le contrat des services
    non demandés est repris tel quel ; un formulaire illisible n'est pas réécrit (son ancien contrat reste)."""
    passage = passage or veille_ad59._Passage(ctx)
    jour = (aujourdhui or date.today()).isoformat()
    ancien = contrat() if PATH.exists() else {}
    nouveau = {"releve_le": jour, "services": json.loads(json.dumps(ancien.get("services") or {}))}
    echecs, arrets = [], {}
    for f in formulaires_declares(services):
        hote = urlsplit(f["url"]).hostname
        if hote in arrets:
            echecs.append({**f, "message": arrets[hote]})
            continue
        lu, exc = _lire(passage, f["url"])
        if exc is not None or lu is None:
            echecs.append({**f, "message": str(exc) if exc else "page sans le formulaire attendu"})
            if exc is not None and veille_ad59._bloquant(exc):
                arrets[hote] = "échec précédent sur le même hôte, aucune nouvelle requête."
            continue
        svc = nouveau["services"].setdefault(f["service"], {"formulaires": {}})
        svc["releve_le"] = jour
        svc["formulaires"][f["cle"]] = {"uuid": lu["uuid"] or f["formulaire"], "titre": lu["titre"],
                                        "champs": lu["champs"]}
    declares = {(f["service"], f["cle"]) for f in formulaires_declares()}
    for code in list(nouveau["services"]):  # formulaires retirés du référentiel : plus de contrat
        forms = nouveau["services"][code]["formulaires"]
        for cle in [c for c in forms if (code, c) not in declares]:
            del forms[cle]
        if not forms:
            del nouveau["services"][code]
    nouveau["services"] = dict(sorted(nouveau["services"].items(), key=lambda kv: (len(kv[0]), kv[0])))
    return {"contrat": nouveau, "echecs": echecs, "requetes": passage.requetes}


def ecrire_contrat(contenu: dict, chemin: Path = PATH) -> None:
    """Écrit le contrat (une ligne par formulaire, relisible en revue de code)."""
    lignes = ["{", f' "releve_le": {json.dumps(contenu["releve_le"])},', ' "services": {']
    services = list(contenu["services"].items())
    for i, (code, svc) in enumerate(services):
        lignes.append(f'  {json.dumps(code)}: {{"releve_le": {json.dumps(svc.get("releve_le"))}, "formulaires": {{')
        forms = list(svc["formulaires"].items())
        for j, (cle, f) in enumerate(forms):
            lignes.append(f"   {json.dumps(cle)}: {json.dumps(f, ensure_ascii=False)}" + ("," if j < len(forms) - 1
                                                                                         else ""))
        lignes.append("  }}" + ("," if i < len(services) - 1 else ""))
    lignes.extend([" }", "}", ""])
    chemin.write_text("\n".join(lignes), encoding="utf-8")
    contrat.cache_clear()
