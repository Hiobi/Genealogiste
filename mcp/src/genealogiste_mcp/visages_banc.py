"""Banc local produisant les fichiers de scores du protocole d'évaluation des visages.

Lit un corpus privé conservé hors dépôt (annotations arbitrées, répartition, correspondance
entre pseudonymes de photographies et fichiers locaux), fait calculer les vecteurs par le
processus isolé sans réseau, puis écrit un fichier de scores pseudonymisé par moteur ou
témoin. Les vecteurs ne quittent jamais la mémoire. Les messages ne citent que le rôle d'un
fichier et un numéro de ligne : ni chemin, ni pseudonyme, ni score, ni vecteur.

Le banc ne mesure rien par lui-même : étalonnage, taux et verdicts restent au lanceur
`visages_evaluation_cli`. Aucun résultat n'existe tant qu'aucun corpus réel n'est fourni.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import platform
import random
import re
import stat
import statistics
from collections.abc import Callable
from dataclasses import asdict, dataclass
from itertools import combinations
from pathlib import Path, PurePosixPath

from .config import Config, load_config
from .visages import (
    ARCFACE_AUTORISE,
    DLIB_REPERES_AUTORISE,
    DLIB_RESEAU_AUTORISE,
    SFACE_AUTORISE,
    YUNET_AUTORISE,
    Espace,
    Vecteur,
    charger_photo,
    comparer_galerie,
    contexte_chronologique,
    quasi_doublon,
    regrouper,
    signature_visuelle,
    similarite_cosinus,
)
from .visages_evaluation import (
    LOTS,
    Regle,
    associer_zones,
    cout_execution,
    empreinte_sha256,
    etalonner_seuil,
    json_strict,
    masquer_effectif,
)
from .visages_evaluation_cli import (
    FORMAT_REPARTITION,
    FORMAT_SCORES,
    NOM_MOTEUR,
    TAILLE_MAX,
    Corpus,
    ErreurEntree,
    _lignes,
    _regle,
    charger_corpus,
    controler_sortie,
    lire_prive,
    verifier_emplacement,
)
from .visages_processus import executer

FORMAT_CORRESPONDANCE = "genealogiste-visages-correspondance/1"
MODELES = {"opencv": (YUNET_AUTORISE, SFACE_AUTORISE), "dlib": (DLIB_REPERES_AUTORISE, DLIB_RESEAU_AUTORISE),
           "arcface": (YUNET_AUTORISE, ARCFACE_AUTORISE)}
# « detection » : bout en bout, la zone annotée reçoit le vecteur de la détection automatique associée (IoU ≥ 0,5).
# « cadres » : variante déclarée, extraction sur le cadre annoté ; elle écarte les échecs de détection.
ZONES = ("detection", "cadres")
TEMOIN_CONTEXTE = "contexte-seul"
LOTS_EVALUES = ("etalonnage", "test")
ORDRES_REGROUPEMENT = 3
SCHEMA_URL = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:")


@dataclass(frozen=True)
class Fichier:
    """Fichier local d'une photographie, désigné par sa ligne dans la correspondance."""

    ligne: int
    chemin: str
    sha256: str | None


@dataclass(frozen=True)
class RequetePlanifiee:
    zone: str
    taille: int
    presente: bool
    galerie: tuple[str, ...]


@dataclass
class Plan:
    """Ce que tout moteur ou témoin doit couvrir ; ne dépend que des annotations, de la règle et des options."""

    lots: tuple[str, ...]
    paires: dict[str, list[tuple[str, str]]]
    requetes: list[RequetePlanifiee]
    references: dict[str, list[str]]
    photos: list[str]


def _cle_tirage(graine: int, *elements: str) -> bytes:
    return hashlib.sha256("\x00".join((str(graine), *elements)).encode()).digest()


def planifier(corpus: Corpus, regle: Regle, tailles: list[int], *, avec_developpement: bool = False) -> Plan:
    """Paires, requêtes et photographies à traiter, identiques pour tous les moteurs et témoins.

    Paires : toutes les zones identifiées et certaines d'un lot, prises deux à deux hors d'une même prise de vue.
    Galerie : personnes du lot ayant un portrait de référence, dans un ordre tiré de la graine de répartition ;
    une taille inférieure retient les premières, la même sélection servant à toutes les requêtes du lot.
    """
    lots = (LOTS if avec_developpement else LOTS_EVALUES)
    plan = Plan(tuple(lots), {}, [], {}, [])
    photos: set[str] = set()
    for lot in lots:
        du_lot = sorted(identifiant for identifiant, zone in corpus.zones.items() if corpus.lot(zone) == lot)
        identifiees = [z for z in du_lot if corpus.zones[z].personne is not None and not corpus.zones[z].incertain]
        plan.paires[lot] = [(a, b) for a, b in combinations(identifiees, 2)
                            if corpus.zones[a].capture != corpus.zones[b].capture]
        for identifiant in identifiees:
            zone = corpus.zones[identifiant]
            if zone.role == "reference":
                plan.references.setdefault(zone.personne, []).append(identifiant)
        galerie = sorted({corpus.zones[z].personne for z in identifiees if corpus.zones[z].role == "reference"},
                         key=lambda personne: _cle_tirage(regle.graine_repartition, personne))
        requetes = [z for z in du_lot if corpus.zones[z].role == "requete"]
        if any(corpus.zones[z].personne is None and not corpus.zones[z].incertain for z in requetes):
            raise ErreurEntree("annotations : zone de requête sans identité ni marque d'incertitude")
        for taille in tailles:
            if requetes and len(galerie) < taille:
                raise ErreurEntree(f"annotations : la galerie du lot « {lot} » compte moins de personnes que la "
                                   "taille de galerie demandée (option --taille-galerie)")
            selection = tuple(galerie[:taille])
            plan.requetes += [RequetePlanifiee(z, taille, corpus.zones[z].personne in selection, selection)
                              for z in requetes]
        photos.update(corpus.zones[z].photo for z in du_lot)
    plan.photos = sorted(photos)
    return plan


def charger_lots(octets: bytes, regle: Regle, annotations: bytes, corpus: Corpus) -> None:
    """Vérifie que la répartition figée est bien celle de cette règle et de ces annotations."""
    try:
        brut = json_strict(octets)
    except ValueError:
        raise ErreurEntree("lots : JSON invalide") from None
    if not isinstance(brut, dict) or brut.get("format") != FORMAT_REPARTITION:
        raise ErreurEntree(f"lots : fichier au format {FORMAT_REPARTITION} attendu")
    if brut.get("empreintes_sha256") != {"regle": regle.empreinte, "annotations": empreinte_sha256(annotations)}:
        raise ErreurEntree("lots : répartition établie avec une autre règle ou d'autres annotations")
    if brut.get("lots") != corpus.lots:
        raise ErreurEntree("lots : répartition différente de celle que donnent la règle et les annotations")


def charger_correspondance(octets: bytes, corpus: Corpus) -> dict[str, Fichier]:
    """Valide la table privée pseudonyme de photographie → chemin relatif à la racine des photographies."""
    entete, *lignes = _lignes(octets, "correspondance", FORMAT_CORRESPONDANCE)
    entete.fin()
    fichiers: dict[str, Fichier] = {}
    chemins: set[str] = set()
    for ligne in lignes:
        if ligne.objet["type"] != "photo":
            raise ligne.erreur("type de ligne inconnu")
        photo = ligne.identifiant("photo")
        chemin = ligne._valeur("fichier", str, False)
        sha256 = ligne._valeur("sha256", str, True)
        ligne.fin()
        relatif = PurePosixPath(chemin)
        if (not chemin or len(chemin) > 1024 or not chemin.isprintable() or "\\" in chemin or chemin.startswith("~")
                or SCHEMA_URL.match(chemin) or relatif.is_absolute() or str(relatif) != chemin
                or ".." in relatif.parts or chemin == "."):
            raise ligne.erreur("champ « fichier » invalide, chemin local relatif à la racine des photographies "
                               "attendu, sans URL ni « .. »")
        if sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ligne.erreur("champ « sha256 » invalide")
        if photo not in corpus.photos:
            raise ligne.erreur("photographie absente des annotations")
        if photo in fichiers or chemin in chemins:
            raise ligne.erreur("photographie ou fichier en double")
        chemins.add(chemin)
        fichiers[photo] = Fichier(ligne.numero, chemin, sha256)
    return fichiers


def verifier_racine(config: Config, racine: Path) -> Path:
    """La racine des photographies est un répertoire privé, hors dépôt, arbre, pièces et dépôt Git."""
    role = "racine des photographies"
    verifier_emplacement(config, racine, role)
    try:
        infos = os.lstat(racine)
    except OSError:
        raise ErreurEntree(f"{role} : répertoire privé existant requis") from None
    if (not stat.S_ISDIR(infos.st_mode) or infos.st_mode & 0o077
            or (hasattr(os, "geteuid") and infos.st_uid != os.geteuid())):
        raise ErreurEntree(f"{role} : répertoire privé (mode 700) appartenant à l'utilisateur requis")
    return racine.resolve()


@dataclass(frozen=True)
class PhotoVerifiee:
    fichier: Fichier
    empreinte: str
    dimensions: tuple[int, int]


def verifier_photos(racine: Path, photos: list[str], fichiers: dict[str, Fichier],
                    captures: dict[str, str]) -> dict[str, PhotoVerifiee]:
    """Décode chaque photographie avant tout calcul : présence, confinement à la racine, intégrité, copies.

    Deux fichiers au contenu identique ou quasi identique (copie réenregistrée, redimensionnée) doivent porter
    la même `capture` : sinon leurs paires compteraient comme deux prises de vue distinctes et fausseraient les
    taux. `captures` donne la prise de vue annotée de chaque photographie."""
    verifiees = {}
    signatures: list[tuple[int, str, int, str]] = []
    for photo in photos:
        fichier = fichiers.get(photo)
        if fichier is None:
            raise ErreurEntree("correspondance : une photographie des lots traités n'a pas de fichier déclaré")
        try:
            chargee = charger_photo([racine], fichier.chemin)
        except (ValueError, OSError):
            raise ErreurEntree(f"correspondance, ligne {fichier.ligne} : photographie absente, illisible, altérée "
                               "ou hors de la racine des photographies") from None
        if fichier.sha256 is not None and fichier.sha256 != chargee.empreinte:
            raise ErreurEntree(f"correspondance, ligne {fichier.ligne} : empreinte SHA-256 différente de celle "
                               "déclarée")
        verifiees[photo] = PhotoVerifiee(fichier, chargee.empreinte, chargee.image.size)
        signatures.append((fichier.ligne, chargee.empreinte, signature_visuelle(chargee.image), captures[photo]))
    signatures.sort()
    for (ligne_a, empreinte_a, signature_a, capture_a), (ligne_b, empreinte_b, signature_b, capture_b) in (
            combinations(signatures, 2)):
        if capture_a != capture_b and (empreinte_a == empreinte_b or quasi_doublon(signature_a, signature_b)):
            raise ErreurEntree(f"correspondance, lignes {ligne_a} et {ligne_b} : photographies identiques ou quasi "
                               "identiques annotées dans deux prises de vue différentes ; leur donner la même "
                               "« capture » ou retirer la copie, puis refaire la répartition")
    return verifiees


def _motif(erreur: Exception, interdits: list[str]) -> str:
    """Message d'un moteur, remplacé s'il risque de citer un chemin ou un identifiant du corpus."""
    texte = str(erreur)
    if (not texte or len(texte) > 200 or "/" in texte or "\\" in texte
            or any(interdit and interdit in texte for interdit in interdits)):
        return "échec du calcul local isolé"
    return texte


def _cadre_entier(cadre: tuple[float, float, float, float], dimensions: tuple[int, int]) -> list[int] | None:
    """Cadre annoté ramené à des pixels entiers dans la photographie orientée, ou None s'il en sort entièrement."""
    gauche, haut = max(0, math.floor(cadre[0])), max(0, math.floor(cadre[1]))
    droite = min(dimensions[0], math.ceil(cadre[0] + cadre[2]))
    bas = min(dimensions[1], math.ceil(cadre[1] + cadre[3]))
    return [gauche, haut, droite - gauche, bas - haut] if droite > gauche and bas > haut else None


def _vecteur(espace: Espace, valeurs: object) -> Vecteur | None:
    """Vecteur d'une réponse du moteur ; absent, nul ou non fini, il vaut échec d'extraction."""
    if not isinstance(valeurs, (list, tuple)):
        return None
    try:
        return Vecteur(espace, tuple(float(x) for x in valeurs))
    except (TypeError, ValueError):
        return None


@dataclass
class Analyse:
    """Résultat en mémoire de l'analyse d'un corpus par un moteur. Jamais écrit, jamais affiché."""

    espace: Espace
    vecteurs: dict[str, Vecteur | None]
    detections: dict[str, list[tuple[float, float, float, float]]]
    cout: dict


def analyser(corpus: Corpus, plan: Plan, racine: Path, verifiees: dict[str, PhotoVerifiee], *, moteur: str,
             detection: Path, reconnaissance: Path, zones: str = "detection") -> Analyse:
    """Fait analyser chaque photographie par le processus isolé et rattache un vecteur à chaque zone annotée."""
    if moteur not in MODELES or zones not in ZONES:
        raise ErreurEntree("moteur : moteur ou mode de zones inconnu")
    if not plan.photos:
        raise ErreurEntree("annotations : aucune photographie dans les lots traités")
    annotees = {photo: corpus.photos[photo] for photo in plan.photos}
    if any(corpus.zones[z].cadre is None for identifiants in annotees.values() for z in identifiants):
        raise ErreurEntree("annotations : un cadre est requis pour chaque zone des lots traités")
    sha_detection, sha_reconnaissance = MODELES[moteur]
    demandes: dict[str, list[tuple[str, list[int]]]] = {}
    reponses: dict[str, dict] = {}

    def traiter(photo: str) -> None:
        verifiee = verifiees[photo]
        demandes[photo] = [] if zones == "detection" else [
            (z, cadre) for z in annotees[photo]
            if (cadre := _cadre_entier(corpus.zones[z].cadre, verifiee.dimensions)) is not None]
        try:
            reponse = executer({
                "operation": "analyser", "racines": [str(racine)], "photo": verifiee.fichier.chemin,
                "detection": str(detection), "sha_detection": sha_detection,
                "reconnaissance": str(reconnaissance), "sha_reconnaissance": sha_reconnaissance,
                "moteur": moteur, "masques": [], "cadres": [cadre for _, cadre in demandes[photo]]})
        except (RuntimeError, ValueError, OSError) as erreur:
            motif = _motif(erreur, [str(racine), verifiee.fichier.chemin, photo, *annotees[photo]])
            raise ErreurEntree(f"moteur, photographie de la ligne {verifiee.fichier.ligne} de la correspondance : "
                               f"{motif}") from None
        if not isinstance(reponse, dict) or reponse.get("empreinte") != verifiee.empreinte:
            raise ErreurEntree(f"correspondance, ligne {verifiee.fichier.ligne} : la photographie a changé pendant "
                               "l'analyse ou la réponse du moteur est invalide")
        reponses[photo] = reponse

    cout = cout_execution(traiter, plan.photos)
    espace: Espace | None = None
    vecteurs: dict[str, Vecteur | None] = {}
    detections: dict[str, list[tuple[float, float, float, float]]] = {}
    for photo in plan.photos:
        reponse = reponses[photo]
        try:
            courant = Espace(**reponse["espace"])
            visages = list(reponse["visages"])
            regions = [tuple(float(visage["region"][cle]) for cle in ("x", "y", "largeur", "hauteur"))
                       for visage in visages]
            associations = associer_zones([corpus.zones[z].cadre for z in annotees[photo]], regions)
            if espace is not None and courant != espace:
                raise ValueError
            espace = courant
            if zones == "detection":
                for identifiant, association in zip(annotees[photo], associations, strict=True):
                    vecteurs[identifiant] = (None if association is None
                                             else _vecteur(espace, visages[association].get("vecteur")))
            else:
                extraits = list(reponse["cadres"])
                if len(extraits) != len(demandes[photo]):
                    raise ValueError
                vecteurs.update(dict.fromkeys(annotees[photo]))
                for (identifiant, _), extrait in zip(demandes[photo], extraits, strict=True):
                    vecteurs[identifiant] = _vecteur(espace, extrait.get("vecteur"))
        except (KeyError, TypeError, ValueError, AttributeError):
            raise ErreurEntree("moteur : réponse invalide, espace de représentation variable ou extraction sur "
                               "cadre annoté indisponible") from None
        detections[photo] = regions
    cotes = sorted(max(verifiees[photo].dimensions) for photo in plan.photos)
    cout |= {"resolution": f"grand côté de {cotes[0]} à {cotes[-1]} px, médiane {statistics.median(cotes):g} px"}
    return Analyse(espace, vecteurs, detections, cout)


def _octets_pour_1000_visages(analyse: Analyse) -> int | None:
    """Estimation, en mémoire, de la taille des lignes chiffrées de l'index local pour 1 000 visages.

    Reproduit le document JSON de `visages_index.IndexVisages` et la taille d'un jeton Fernet (en-tête de
    57 octets, chiffré AES-CBC complété à 16 octets, base64), plus la clé de 64 caractères ; hors surcoût
    SQLite. Rien n'est écrit.
    """
    tailles = []
    for vecteur in analyse.vecteurs.values():
        if vecteur is not None:
            document = {"arbre": "0" * 64, "zone": "0" * 64, "espace": asdict(vecteur.espace),
                        "valeurs": vecteur.valeurs,
                        "metadonnees": {"media": "O0000", "photo": "0" * 64, "cadre": [0, 0, 0, 0]}}
            clair = len(json.dumps(document, separators=(",", ":")).encode())
            tailles.append(64 + 4 * -(-(57 + 16 * (clair // 16 + 1)) // 3))
    return round(1000 * statistics.fmean(tailles)) if tailles else None


def _processeur() -> str:
    nom = ""
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as fichier:
            nom = next((ligne.split(":", 1)[1] for ligne in fichier if ligne.startswith("model name")), "")
    except (OSError, IndexError):
        pass
    nom = " ".join((nom or platform.processor() or platform.machine() or "inconnu").split())
    return nom[:200] if nom.isprintable() else "inconnu"


def _fils_disponibles() -> int:
    """Cœurs logiques accordés au processus ; le banc ne bride pas les moteurs (employer `taskset` pour cela)."""
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def _gpu(moteur: str) -> bool:
    """YuNet, SFace et ArcFace (ONNX Runtime, fournisseur CPU imposé) tournent sur CPU ; dlib peut avoir été
    compilé avec CUDA."""
    if moteur != "dlib":
        return False
    try:
        import dlib
    except ImportError:
        return False
    return bool(getattr(dlib, "DLIB_USE_CUDA", False))


def _lignes_paires(corpus: Corpus, plan: Plan, score: Callable[[str, str], float | None]) -> list[dict]:
    return [{"type": "paire", "a": a, "b": b, "score": score(a, b)} for lot in plan.lots for a, b in plan.paires[lot]]


def _lignes_groupes(corpus: Corpus, regle: Regle, plan: Plan, analyse: Analyse, scores: dict, minimum: int
                    ) -> list[dict]:
    """Regroupe les zones identifiées du lot de test, au seuil étalonné sur le seul lot d'étalonnage.

    L'étalonnage reprend celui du lanceur (même population, même FMR cible). Chaque ordre d'arrivée renomme
    les zones avant le regroupement, dont le parcours suit l'ordre des identifiants.
    """
    imposteurs = [scores[a, b] for a, b in plan.paires["etalonnage"]
                  if (relation := corpus.relation(corpus.zones[a], corpus.zones[b])) != "meme"
                  and (regle.population_etalonnage == "imposteurs" or relation == "sans_lien")]
    zones = sorted(identifiant for identifiant, zone in corpus.zones.items()
                   if corpus.lot(zone) == "test" and not zone.incertain and zone.personne is not None
                   and analyse.vecteurs[identifiant] is not None)
    lignes = []
    try:
        seuil = etalonner_seuil(imposteurs, regle.fmr_cible)["seuil"]
        for rang in range(ORDRES_REGROUPEMENT):
            ordre = list(zones)
            if rang:
                random.Random(f"{regle.graine_repartition}:{rang}").shuffle(ordre)
            alias = {zone: f"{indice:08d}" for indice, zone in enumerate(ordre)}
            groupes, _ = regrouper({alias[z]: analyse.vecteurs[z] for z in zones}, seuil=seuil, minimum=minimum,
                                   photos={alias[z]: corpus.zones[z].photo for z in zones})
            lignes.append({"type": "groupes", "ordre": f"ordre-{rang + 1}",
                           "groupes": sorted(sorted(ordre[int(a)] for a in groupe) for groupe in groupes)})
    except ValueError:
        return []  # étalonnage impossible ou lot trop volumineux : le regroupement n'est pas évalué
    return lignes if zones else []


def scores_moteur(corpus: Corpus, regle: Regle, plan: Plan, analyse: Analyse, *, nom: str, moteur: str,
                  zones: str, minimum_groupe: int = 2) -> list[dict]:
    """Lignes du fichier de scores d'un moteur, dans un ordre déterministe."""
    vecteurs = analyse.vecteurs
    scores: dict[tuple[str, str], float | None] = {}

    def score(a: str, b: str) -> float | None:
        resultat = None
        if vecteurs[a] is not None and vecteurs[b] is not None:
            resultat = similarite_cosinus(vecteurs[a], vecteurs[b])
        scores[a, b] = resultat
        return resultat

    espace = analyse.espace
    configuration = (f"espace={espace.moteur}; zones={'cadre_annote' if zones == 'cadres' else 'detection_iou_0.5'}; "
                     f"galerie=moyenne_cosinus; regroupement_minimum={minimum_groupe}")
    entete = {"type": "entete", "format": FORMAT_SCORES, "moteur": nom, "temoin": zones != "detection",
              "version": espace.version, "empreinte_modele": espace.empreinte_modele,
              "pretraitement": espace.pretraitement, "dimension": espace.dimension, "configuration": configuration}
    if any(not isinstance(entete[cle], str) or not entete[cle].isprintable() or len(entete[cle]) > 200
           for cle in ("version", "empreinte_modele", "pretraitement", "configuration")):
        raise ErreurEntree("moteur : description de l'espace de représentation invalide")
    lignes = [entete, *_lignes_paires(corpus, plan, score)]
    for requete in plan.requetes:
        galerie = {personne: portraits for personne in requete.galerie
                   if (portraits := [vecteurs[z] for z in plan.references[personne] if vecteurs[z] is not None])}
        candidats = (comparer_galerie(vecteurs[requete.zone], galerie)
                     if vecteurs[requete.zone] is not None and galerie else [])
        lignes.append({"type": "requete", "zone": requete.zone, "taille_galerie": requete.taille,
                       "presente": requete.presente,
                       "candidats": [{"personne": c.personne, "score": c.score} for c in candidats]})
    lignes += [{"type": "detection", "photo": photo, "cadres": [list(cadre) for cadre in analyse.detections[photo]]}
               for photo in plan.photos if corpus.lot(corpus.zones[corpus.photos[photo][0]]) == "test"]
    lignes += _lignes_groupes(corpus, regle, plan, analyse, scores, minimum_groupe)
    cout = {cle: valeur for cle, valeur in analyse.cout.items() if valeur is not None}
    espace_disque = _octets_pour_1000_visages(analyse)
    if espace_disque is not None:
        cout["octets_pour_1000_visages"] = espace_disque
    lignes.append({"type": "cout", "cpu": _processeur(), "fils": _fils_disponibles(), "gpu": _gpu(moteur), **cout})
    return lignes


def scores_contexte(corpus: Corpus, regle: Regle, plan: Plan, *, nom: str = TEMOIN_CONTEXTE) -> list[dict]:
    """Témoin sans aucun visage : classe la galerie d'après la seule chronologie des annotations.

    Un candidat vaut -1 si la prise de vue précède sa naissance ou suit son décès, 1 si elle est compatible
    avec au moins une date connue, 0 faute de date. Les ex æquo sont départagés par un tirage dérivé de la
    graine de répartition, sans rapport avec l'identité annotée. L'âge annoté, déduit de l'identité, n'est
    pas employé. Le témoin ne fournit ni paire, ni détection, ni regroupement.
    """
    zones_datees = any(corpus.zones[r.zone].prise_de_vue is not None for r in plan.requetes)
    personnes_datees = any(any(corpus.chronologie.get(p, ())) for r in plan.requetes for p in r.galerie)
    if not zones_datees or not personnes_datees:
        raise ErreurEntree("annotations : témoin « contexte seul » irréalisable sans intervalle « prise_de_vue » "
                           "sur des zones de requête et sans ligne « personne » datée pour la galerie")
    lignes: list[dict] = [{"type": "entete", "format": FORMAT_SCORES, "moteur": nom, "temoin": True,
                           "configuration": "chronologie seule : prise de vue, naissance, décès ; aucun visage"}]
    for requete in plan.requetes:
        prise = corpus.zones[requete.zone].prise_de_vue
        candidats = []
        for personne in requete.galerie:
            naissance, deces = corpus.chronologie.get(personne, (None, None))
            if contexte_chronologique(prise, naissance, deces):
                score = -1.0
            else:
                score = 1.0 if prise is not None and (naissance or deces) else 0.0
            candidats.append((-score, _cle_tirage(regle.graine_repartition, requete.zone, personne), personne))
        lignes.append({"type": "requete", "zone": requete.zone, "taille_galerie": requete.taille,
                       "presente": requete.presente,
                       "candidats": [{"personne": personne, "score": -oppose}
                                     for oppose, _, personne in sorted(candidats)]})
    return lignes


def ecrire_scores(chemin: Path, lignes: list[dict]) -> None:
    """Écrit le fichier complet ou rien : jamais de fichier partiel que le lanceur d'évaluation accepterait.

    Le fichier provisoire commence par une ligne blanche, donc sans en-tête, jusqu'à ce que tout le reste
    soit sur le disque ; il prend son nom définitif par un lien atomique qui n'écrase jamais rien.
    """
    entete, *corps = (json.dumps(ligne, sort_keys=True).encode("ascii") + b"\n" for ligne in lignes)
    if len(entete) + sum(map(len, corps)) > TAILLE_MAX:
        raise ErreurEntree("sortie : fichier de scores trop volumineux pour le lanceur d'évaluation")
    provisoire = chemin.with_name(f".{chemin.name}.partiel")
    try:
        descripteur = os.open(provisoire, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError:
        raise ErreurEntree("sortie : écriture impossible, ou reste d'une exécution interrompue à supprimer") from None
    try:
        with os.fdopen(descripteur, "wb") as fichier:
            fichier.write(b" " * (len(entete) - 1) + b"\n")
            fichier.writelines(corps)
            fichier.flush()
            os.fsync(fichier.fileno())
            fichier.seek(0)
            fichier.write(entete)
            fichier.flush()
            os.fsync(fichier.fileno())
        os.link(provisoire, chemin)
    except OSError:
        raise ErreurEntree("sortie : écriture impossible ou fichier déjà présent") from None
    finally:
        with contextlib.suppress(OSError):
            os.unlink(provisoire)


def _preparer(arguments: argparse.Namespace, config: Config) -> tuple[Regle, Corpus, Plan]:
    regle = _regle(arguments)
    controler_sortie(config, arguments.sortie)
    if not NOM_MOTEUR.fullmatch(arguments.nom):
        raise ErreurEntree("nom de moteur invalide")
    annotations = lire_prive(config, arguments.annotations, "annotations")
    corpus = charger_corpus(annotations, "annotations", regle)
    charger_lots(lire_prive(config, arguments.lots, "lots"), regle, annotations, corpus)
    tailles = sorted(set(arguments.taille_galerie or [regle.taille_galerie_reference]))
    if tailles[0] < 1:
        raise ErreurEntree("taille de galerie invalide")
    return regle, corpus, planifier(corpus, regle, tailles, avec_developpement=arguments.avec_developpement)


def _moteur(arguments: argparse.Namespace, config: Config) -> None:
    arguments.nom = arguments.nom or (arguments.moteur if arguments.zones == "detection"
                                      else f"{arguments.moteur}+cadres")
    if arguments.minimum_groupe < 2:
        raise ErreurEntree("minimum de regroupement invalide")
    regle, corpus, plan = _preparer(arguments, config)
    racine = verifier_racine(config, arguments.racine_photos)
    fichiers = charger_correspondance(lire_prive(config, arguments.correspondance, "correspondance"), corpus)
    verifiees = verifier_photos(racine, plan.photos, fichiers,
                                {photo: corpus.zones[corpus.photos[photo][0]].capture for photo in plan.photos})
    analyse = analyser(corpus, plan, racine, verifiees, moteur=arguments.moteur, detection=arguments.detection,
                       reconnaissance=arguments.reconnaissance, zones=arguments.zones)
    lignes = scores_moteur(corpus, regle, plan, analyse, nom=arguments.nom, moteur=arguments.moteur,
                           zones=arguments.zones, minimum_groupe=arguments.minimum_groupe)
    ecrire_scores(arguments.sortie, lignes)
    regroupement = "produit" if any(ligne["type"] == "groupes" for ligne in lignes) else "non produit"
    print(f"{arguments.nom} : {masquer_effectif(len(plan.photos), regle.cellule_minimale)} photographie(s) "
          f"analysée(s), regroupement {regroupement}. Fichier de scores privé écrit ; aucun résultat n'est affiché.")


def _contexte(arguments: argparse.Namespace, config: Config) -> None:
    arguments.nom = arguments.nom or TEMOIN_CONTEXTE
    regle, corpus, plan = _preparer(arguments, config)
    ecrire_scores(arguments.sortie, scores_contexte(corpus, regle, plan, nom=arguments.nom))
    print(f"{arguments.nom} : témoin sans visage. Fichier de scores privé écrit ; aucun résultat n'est affiché.")


def main(argv: list[str] | None = None) -> None:
    """Point d'entrée : `moteur` (opencv, dlib ou arcface) ou `contexte` (témoin sans visage)."""
    analyseur = argparse.ArgumentParser(
        prog="genealogiste-visages-banc",
        description="Banc local, hors ligne, produisant les fichiers de scores d'un corpus privé autorisé.")
    commandes = analyseur.add_subparsers(dest="commande", required=True)

    def commande(nom: str, aide: str, action: Callable) -> argparse.ArgumentParser:
        sous = commandes.add_parser(nom, help=aide, description=aide)
        sous.set_defaults(action=action)
        sous.add_argument("--regle", type=Path, required=True, help="règle de décision pré-enregistrée (JSON)")
        sous.add_argument("--annotations", type=Path, required=True, help="annotations arbitrées (JSONL privé)")
        sous.add_argument("--lots", type=Path, required=True, help="répartition figée par « repartir » (JSON privé)")
        sous.add_argument("--sortie", type=Path, required=True, help="fichier de scores à créer, hors dépôt")
        sous.add_argument("--nom", help="nom du moteur ou du témoin dans le rapport")
        sous.add_argument("--taille-galerie", type=int, action="append",
                          help="taille de galerie à produire, option répétable (défaut : celle de la règle)")
        sous.add_argument("--avec-developpement", action="store_true",
                          help="produire aussi le lot de développement, ignoré par l'évaluation")
        return sous

    sous = commande("moteur", "Calcule les scores d'un moteur local dans le processus isolé sans réseau.", _moteur)
    sous.add_argument("--moteur", choices=sorted(MODELES), required=True)
    sous.add_argument("--correspondance", type=Path, required=True,
                      help="table privée photographie → fichier (JSONL privé)")
    sous.add_argument("--racine-photos", type=Path, required=True,
                      help="répertoire privé auquel les fichiers de la correspondance sont confinés")
    sous.add_argument("--detection", type=Path, required=True, help="modèle de détection ou de repères (local)")
    sous.add_argument("--reconnaissance", type=Path, required=True, help="modèle de reconnaissance (local)")
    sous.add_argument("--zones", choices=ZONES, default="detection",
                      help="« detection » : bout en bout (défaut) ; « cadres » : variante sur cadres annotés, "
                           "déclarée comme témoin")
    sous.add_argument("--minimum-groupe", type=int, default=2, help="voisins requis pour former un groupe")
    commande("contexte", "Produit le témoin « contexte seul », sans aucun visage.", _contexte)
    arguments = analyseur.parse_args(argv)
    try:
        arguments.action(arguments, load_config())
    except ErreurEntree as erreur:
        raise SystemExit(f"Erreur : {erreur}") from None
    except Exception:
        # Une trace pourrait citer un chemin ou un identifiant du corpus.
        raise SystemExit("Erreur : échec inattendu du banc, aucun détail n'est affiché par confidentialité") from None


if __name__ == "__main__":
    main()
