"""Anciennes URL de l'ANOM (``anom.archivesnationales.culture.gouv.fr``, application ``caomec2``) : reconnaissance,
signalement « hors service » et, quand la correspondance est établie, équivalent sur le site actuel (#429, c).

Aucune requête : tout est déduit de l'URL. L'hôte entier ne répond plus (délai de connexion dépassé les 5 et
7 décembre 2026) ; ses URL enregistrées dans un arbre ou passées à un outil sont mortes.

Correspondance relevée le 7 décembre 2026 sur des cas publics (captures de la Wayback Machine des anciennes pages,
comparées aux réponses du site actuel ; ``tests/fixtures/anom_caomec2/MANIFESTE.json``) :

- **image** ``/caomec2/collection/<TERRITOIRE>/<dossier>/<fichier>`` (suffixes ``_thn.jpg``, ``.jpg``, ``.dzi``) :
  même arborescence sous ``/iiif/ETAT_CIVIL/ETAT_CIVIL/`` du site actuel (quatre images vérifiées : Algérie,
  Guyane ; le moteur garde l'ancien chemin dans ses « données originales »). Seule forme **convertie** ;
- **registre par critères** ``osd.php`` ou ``pix2web.php?territoire=…&commune=…&annee=…&typeacte=AC_MA`` : les
  paramètres sont les champs du moteur (territoire, commune, année, type d'acte ; mêmes vues retrouvées pour
  Cayenne 1689 et Edough 1904). Rendus comme une recherche ``anom_recherche`` **pré-remplie**, à lancer : la
  notice et son ARK viennent du moteur, jamais d'une URL construite ;
- **acte** ``?acte=<n>`` et **registre** ``?registre=<n>`` : numéros internes de l'ancienne base, absents des
  notices du moteur actuel (ni champ, ni « données originales ») : **aucune correspondance**. L'outil ne propose
  qu'une recherche à compléter d'après la citation (commune, année, type d'acte, nom).

Rien n'est deviné : une forme non reconnue, un territoire ou un nom de fichier inattendu ne sont pas convertis.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, unquote, urlsplit

from . import anom

HOTE = "anom.archivesnationales.culture.gouv.fr"
RELEVE = "2026-12-07"
HORS_SERVICE = (f"URL de l'ancien site de l'ANOM ({HOTE}) : hors service (délai de connexion dépassé, relevé du "
                f"{RELEVE}). Aucune requête n'est envoyée.")
# URL de l'ancien hôte dans un texte libre (note, page de citation) ; la ponctuation finale est retirée ensuite.
_URL = re.compile(r"https?://" + re.escape(HOTE) + r"(?::\d+)?(?:/[^\s<>\"'|\\]*)?", re.IGNORECASE)
_IMAGE = re.compile(r"/caomec2/collection/([A-Z][A-Z-]*)/([A-Z0-9_]+)/([A-Z0-9_]+?)(?:_thn)?(?:\.jpg|\.dzi)?")
# Codes de type d'acte de l'ancienne base, gardés par le moteur actuel dans ses « données originales ».
TYPES_ACTE = {"AC_NA": "N", "AC_MA": "M", "AC_DE": "D"}
# Dossiers de territoire dont le chemin a été vérifié des deux côtés (ancienne page et site actuel).
TERRITOIRES_IMAGE = ("ALGERIE", "GUYANE")
_PAGES = {"osd.php": "visionneuse", "pix2web.php": "visionneuse", "recherche.php": "formulaire",
          "resultats.php": "formulaire"}


def trouver(texte: str) -> list[str]:
    """Anciennes URL de l'ANOM présentes dans un texte (ordre d'apparition, sans doublon)."""
    vues: list[str] = []
    for m in _URL.finditer(texte or ""):
        url = m.group(0).rstrip(".,;:!?)]}»")
        if url not in vues:
            vues.append(url)
    return vues


def _un(params: dict[str, list[str]], nom: str) -> str:
    valeurs = params.get(nom) or [""]
    return " ".join(valeurs[0].split())


def _annee(valeur: str) -> int:
    return int(valeur) if re.fullmatch(r"\d{4}", valeur) and 1600 <= int(valeur) <= 2100 else 0


def analyser(url: str) -> dict | None:
    """Ancienne URL de l'ANOM : forme, paramètres lus, équivalent établi ou recherche à lancer ; None : autre URL.

    ``conversion`` : « etablie » (``nouvelle_url`` et ``info_json`` IIIF), « recherche » (``recherche`` complète,
    à lancer avec anom_recherche) ou « aucune » (``recherche`` à compléter, ou rien hors de l'état civil)."""
    brut = (url or "").strip()
    try:
        p = urlsplit(brut)
        hote = (p.hostname or "").lower()
    except ValueError:
        return None
    if p.scheme.lower() not in ("http", "https") or hote != HOTE:
        return None
    chemin = unquote(p.path)
    out: dict = {"ancienne_url": brut, "hors_service": True, "releve_le": RELEVE, "forme": "autre",
                 "conversion": "aucune", "message": HORS_SERVICE}
    if not chemin.lower().startswith("/caomec2"):
        out["suite"] = ("Hors de l'état civil (application " + (chemin.strip("/").split("/")[0] or "inconnue")
                        + ") : aucune correspondance relevée ; reprendre la recherche sur le site actuel de l'ANOM "
                        "(archives_service ANOM).")
        return out
    if m := _IMAGE.fullmatch(chemin):
        territoire, dossier, fichier = m.groups()
        out["forme"] = "image"
        out["parametres"] = {"territoire": territoire, "dossier": dossier, "fichier": fichier}
        if territoire in TERRITOIRES_IMAGE:
            base = f"{anom.SITE}/iiif/ETAT_CIVIL/ETAT_CIVIL/{territoire}/{dossier}/{fichier}.jpg"
            out.update(conversion="etablie", nouvelle_url=base + "/full/max/0/default.jpg",
                       info_json=base + "/info.json",
                       suite="Même image sur le site actuel (correspondance de chemin relevée le " + RELEVE
                             + ") : vérifier avec archive_image(nouvelle_url) avant de citer ; l'ARK de la notice "
                               "s'obtient par anom_recherche (territoire, commune, année).")
        else:
            out["suite"] = (f"Dossier de territoire « {territoire} » non vérifié sur le site actuel : aucune URL "
                            "n'est proposée ; chercher le registre avec anom_recherche.")
        return out
    page = chemin.rstrip("/").rsplit("/", 1)[-1].lower()
    params = {k.lower(): v for k, v in parse_qs(p.query, keep_blank_values=True).items()}
    if page not in _PAGES:
        out["suite"] = "Page de l'ancien site sans équivalent relevé ; chercher avec anom_recherche."
        return out
    lus = {k: _un(params, k) for k in ("territoire", "acte", "registre", "commune", "annee", "typeacte", "debut",
                                      "fin") if _un(params, k)}
    out["parametres"] = lus
    arguments: dict = {}
    notes: list[str] = []
    if lus.get("territoire"):
        try:
            arguments["territoire"] = anom.territoire_officiel(lus["territoire"])
        except ValueError:
            notes.append(f"territoire « {lus['territoire']} » inconnu du moteur actuel")
    if lus.get("acte") or lus.get("registre"):
        out["forme"] = "acte" if lus.get("acte") else "registre"
        out["recherche"] = {"outil": "anom_recherche", "arguments": arguments, "complete": False,
                            "a_completer": "commune, annee, type_acte (N, M, D) et nom d'après la citation"}
        out["suite"] = ("Le numéro « " + out["forme"] + " = " + (lus.get("acte") or lus.get("registre", ""))
                        + " » est un identifiant interne de l'ancienne base, absent du moteur actuel : aucune "
                          "correspondance possible. Retrouver l'acte avec anom_recherche d'après la citation "
                          "(commune, année, type d'acte, nom), puis citer l'ARK du résultat.")
        return out
    if lus.get("commune"):
        arguments["commune"] = lus["commune"]
    debut, fin = _annee(lus.get("annee", "") or lus.get("debut", "")), _annee(lus.get("fin", ""))
    if debut:
        arguments["annee"] = debut
        if fin > debut:
            arguments["annee_fin"] = fin
    if code := lus.get("typeacte", "").upper().replace(" ", "_"):
        if code in TYPES_ACTE:
            arguments["type_acte"] = TYPES_ACTE[code]
        else:
            notes.append(f"type d'acte « {lus['typeacte']} » de l'ancienne base sans équivalent relevé : non repris")
    complete = bool(arguments.get("territoire")) and bool(arguments.get("commune") or arguments.get("annee"))
    out["forme"] = "criteres" if arguments.get("commune") or arguments.get("annee") else _PAGES[page]
    out["recherche"] = {"outil": "anom_recherche", "arguments": arguments, "complete": complete}
    if complete:
        out["conversion"] = "recherche"
        out["suite"] = ("Mêmes critères sur le moteur actuel : lancer anom_recherche avec ces arguments, puis citer "
                        "l'ARK du registre trouvé (aucune URL n'est construite ici).")
    else:
        out["recherche"]["a_completer"] = "commune ou annee (un territoire seul est trop large)"
        out["suite"] = "Critères insuffisants pour une recherche : compléter d'après la citation."
    if notes:
        out["notes"] = notes
    return out


def refus(source: str) -> dict | None:
    """Réponse d'un outil qui reçoit une ancienne URL de l'ANOM : erreur structurée, sans requête ; None sinon."""
    analyse = analyser(source) if HOTE in (source or "").lower() else None
    if analyse is None:
        return None
    return {"erreur": analyse["message"] + " " + analyse.get("suite", ""), "statut": "hors_service",
            "service": anom.CODE, "anom_ancienne_url": analyse}


# --- inventaire d'un arbre -----------------------------------------------------------------------------------------

_TYPE_EVENEMENT = {"BIRT": "N", "CHR": "N", "BAPM": "N", "MARR": "M", "DEAT": "D", "BURI": "D"}
_AN = re.compile(r"\b(1[6-9]\d\d|20\d\d)\b")
NOTE_ANCIENNE = "Ancienne URL de l'ANOM (caomec2, hors service) : "
MAX_RECHERCHES = 3  # recherches suggérées par ancienne URL (une par événement qui la cite)


def _contexte(personnes: list, evenement, vivant) -> dict | None:
    """Critères tirés de l'arbre pour l'événement qui cite l'ancienne URL ; None : personne présumée vivante
    (ses nom et dates ne sont pas proposés à l'envoi) ou rien d'utilisable."""
    if not personnes or any(vivant(p) for p in personnes):
        return None
    arguments: dict = {}
    if nom := personnes[0].nom_principal.nom:
        arguments["nom"] = nom
    if m := _AN.search(evenement.date or ""):
        arguments["annee"] = int(m.group(1))
    if t := _TYPE_EVENEMENT.get(evenement.type):
        arguments["type_acte"] = t
    if not arguments.get("nom") and not arguments.get("annee"):
        return None
    out = {"arguments": arguments, "personne": personnes[0].id}
    if evenement.lieu is not None and evenement.lieu.nom:
        out["lieu_arbre"] = evenement.lieu.nom  # à rapprocher des communes du moteur, jamais envoyé tel quel
    return out


def inventaire(tree, vivant=lambda p: False) -> dict:
    """Anciennes URL de l'ANOM d'un arbre : où elles sont, ce que chacune devient, opérations d'arbre_proposer pour
    celles dont l'équivalent est établi (URL d'une source, fichier d'un média). Lecture seule, aucune requête.

    ``vivant(personne)`` : présomption de vie ; les critères d'une personne présumée vivante ne sont pas proposés."""
    constats: list[dict] = []
    ops: list[dict] = []
    # événements qui citent chaque source, et événement porteur de chaque citation
    par_source: dict[str, list[dict]] = {}
    par_citation: dict[int, dict] = {}

    def noter(personnes: list, evenement) -> None:
        ctx = _contexte(personnes, evenement, vivant)
        if ctx is None:
            return
        for c in evenement.citations:
            par_citation[id(c)] = ctx
            liste = par_source.setdefault(c.source, [])
            if ctx not in liste:
                liste.append(ctx)

    for p in tree.personnes.values():
        for e in p.evenements:
            noter([p], e)
    for f in tree.familles.values():
        epoux = [tree.personnes[x] for x in (f.epoux, f.epouse) if x in tree.personnes]
        for e in f.evenements:
            noter(epoux, e)

    def constater(ou: str, champ: str, texte: str, contextes: list[dict] | None = None) -> list[dict]:
        trouves = []
        for url in trouver(texte):
            a = analyser(url)
            if a is None:
                continue
            c = {"ou": ou, "champ": champ, **{k: a[k] for k in ("ancienne_url", "forme", "conversion")},
                 "suite": a.get("suite", "")}
            for k in ("nouvelle_url", "info_json", "parametres", "notes"):
                if k in a:
                    c[k] = a[k]
            if rech := a.get("recherche"):
                c["recherche"] = rech
                if not rech["complete"] and contextes:  # numéro interne : critères de l'événement qui cite
                    c["recherches_suggerees"] = [
                        {"outil": "anom_recherche", "arguments": {**rech["arguments"], **x["arguments"]},
                         **{k: x[k] for k in ("personne", "lieu_arbre") if k in x}}
                        for x in contextes[:MAX_RECHERCHES]]
            constats.append(c)
            trouves.append(c)
        return trouves

    for sid, s in tree.sources.items():
        for c in constater(f"source {sid}", "url", s.url, par_source.get(sid)):
            if c["conversion"] == "etablie" and s.url.strip() == c["ancienne_url"]:
                note = s.note + ("\n" if s.note else "") + NOTE_ANCIENNE + c["ancienne_url"]
                ops.append({"op": "modifier_source", "id": sid, "champs": {"url": c["nouvelle_url"], "note": note}})
                c["operation"] = "modifier_source"
        constater(f"source {sid}", "note", s.note, par_source.get(sid))
    for rid, d in tree.depots.items():
        constater(f"dépôt {rid}", "url", d.url)
    for mid, m in tree.medias.items():
        for c in constater(f"média {mid}", "fichier", m.fichier):
            if c["conversion"] == "etablie" and m.fichier.strip() == c["ancienne_url"]:
                ops.append({"op": "modifier_media", "id": mid, "champs": {"fichier": c["nouvelle_url"]}})
                c["operation"] = "modifier_media"
    # import tardif : les sources ne dépendent pas des opérations
    from ..tree.ops import _toutes_listes_citations

    for porteur, citations in _toutes_listes_citations(tree):
        for c in citations:
            ctx = [par_citation[id(c)]] if id(c) in par_citation else par_source.get(c.source)
            for champ in ("page", "note", "texte"):
                constater(f"citation de {c.source} ({porteur})", champ, getattr(c, champ), ctx)
    for p in tree.personnes.values():
        for e in p.evenements:
            constater(f"{p.id} événement {e.type}", "note", e.note)
    for f in tree.familles.values():
        for e in f.evenements:
            constater(f"{f.id} événement {e.type}", "note", e.note)
    for nid, texte in tree.notes.items():
        constater(f"note {nid}", "texte", texte)
    bilan = {k: sum(1 for c in constats if c["conversion"] == k) for k in ("etablie", "recherche", "aucune")}
    return {"constats": constats, "operations": ops, "bilan": bilan}
