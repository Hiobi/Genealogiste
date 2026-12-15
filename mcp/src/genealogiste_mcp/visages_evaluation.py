"""Mesures agrégées expérimentales sur des paires annotées indépendamment.

Le rapport ne contient ni photographie, ni identité, ni valeur individuelle,
ni vecteur. De petits effectifs peuvent néanmoins permettre une réidentification.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass

RELATIONS = {"meme", "fratrie", "parent_enfant", "cousins", "jumeaux", "sans_lien", "autre"}
FORMAT_REGLE = "genealogiste-visages-regle/1"
LOTS = ("developpement", "etalonnage", "test")
RESPECTE, NE_RESPECTE_PAS, NON_CONCLUANT = "respecte", "ne_respecte_pas", "non_concluant"
TRANCHES_ECART = ("0-9", "10-19", "20-29", "30-39", "40+", "inconnu", "date_incertaine", "enfance_adulte", "toutes")
CELLULES_FMR = tuple(sorted(RELATIONS - {"meme"})) + ("imposteurs", "parent_enfant_age_comparable")
RELATIONS_EXIGEES = ("cousins", "fratrie", "jumeaux", "parent_enfant", "sans_lien")
RAPPELS = ("rang_1", "rang_5", "suggestion_correcte")
BUDGETS = ("pic_ram_mo", "p95_secondes_par_photo", "debit_minimal_photos_par_seconde")
Observation = tuple[tuple[str, ...], bool]


@dataclass(frozen=True)
class Paire:
    score: float
    meme_personne: bool
    relation: str
    ecart_age: int | None
    famille: str = ""

    def __post_init__(self) -> None:
        if not math.isfinite(self.score) or not -1 <= self.score <= 1:
            raise ValueError("Score invalide")
        if not isinstance(self.meme_personne, bool) or self.relation not in RELATIONS:
            raise ValueError("Annotation invalide")
        if self.meme_personne != (self.relation == "meme"):
            raise ValueError("Relation et identité incohérentes")
        if self.ecart_age is not None and (not isinstance(self.ecart_age, int) or self.ecart_age < 0):
            raise ValueError("Écart d'âge invalide")


def tranche_age(ecart: int | None) -> str:
    if ecart is None:
        return "inconnu"
    if ecart >= 40:
        return "40+"
    debut = (ecart // 10) * 10
    return f"{debut}-{debut + 9}"


def rapport(paires: list[Paire], seuil: float) -> dict:
    """Compte les faux rapprochements et faux rejets avec leurs dénominateurs.

    Le seuil doit être figé avant l'évaluation finale. Les mesures sur paires
    ne remplacent pas une validation par famille ni une recherche en galerie.
    """
    if not math.isfinite(seuil) or not -1 <= seuil <= 1:
        raise ValueError("Seuil invalide")
    par_relation: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    par_age: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for paire in paires:
        if paire.meme_personne:
            compteur = par_age[tranche_age(paire.ecart_age)]
            compteur[0] += int(paire.score < seuil)
        else:
            compteur = par_relation[paire.relation]
            compteur[0] += int(paire.score >= seuil)
        compteur[1] += 1

    def presenter(groupes: dict[str, list[int]]) -> dict:
        return {nom: {"erreurs": erreurs, "paires": total, "taux": erreurs / total}
                for nom, (erreurs, total) in sorted(groupes.items())}

    return {"seuil": seuil, "faux_rapprochements_par_relation": presenter(par_relation),
            "faux_rejets_par_ecart_age": presenter(par_age)}


def intervalle_par_famille(paires: list[Paire], seuil: float, *, meme_personne: bool,
                            repetitions: int = 2000, graine: int = 0) -> dict:
    """Intervalle bootstrap à 95 %, les familles étant les unités de rééchantillonnage."""
    if not math.isfinite(seuil) or not -1 <= seuil <= 1 or repetitions < 100:
        raise ValueError("Paramètres invalides")
    groupes: dict[str, list[Paire]] = defaultdict(list)
    for paire in paires:
        if paire.meme_personne == meme_personne:
            if not paire.famille:
                raise ValueError("Famille absente")
            groupes[paire.famille].append(paire)
    if len(groupes) < 2:
        raise ValueError("Au moins deux familles sont requises")
    familles = sorted(groupes)
    rng = random.Random(graine)
    echantillons = []
    for _ in range(repetitions):
        selection = [p for _ in familles for p in groupes[rng.choice(familles)]]
        erreurs = sum((p.score < seuil) if meme_personne else (p.score >= seuil) for p in selection)
        echantillons.append(erreurs / len(selection))
    echantillons.sort()
    return {"familles": len(familles), "repetitions": repetitions,
            "borne_basse": echantillons[int(0.025 * (repetitions - 1))],
            "borne_haute": echantillons[int(0.975 * (repetitions - 1))]}


def intersection_union(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """Intersection sur union de deux rectangles (x, y, largeur, hauteur)."""
    for r in (a, b):
        if len(r) != 4 or not all(math.isfinite(x) for x in r) or r[2] <= 0 or r[3] <= 0:
            raise ValueError("Rectangle invalide")
    gauche = max(a[0], b[0])
    haut = max(a[1], b[1])
    droite = min(a[0] + a[2], b[0] + b[2])
    bas = min(a[1] + a[3], b[1] + b[3])
    intersection = max(0.0, droite - gauche) * max(0.0, bas - haut)
    return intersection / (a[2] * a[3] + b[2] * b[3] - intersection)


def associer_zones(verite: list[tuple], predictions: list[tuple], seuil_iou: float = 0.5) -> list[int | None]:
    """Indice de la prédiction associée à chaque zone de vérité, ou None.

    Chaque prédiction, dans l'ordre fourni, prend la zone libre qui la recouvre le mieux.
    """
    if not math.isfinite(seuil_iou) or not 0 < seuil_iou <= 1:
        raise ValueError("Seuil d'intersection invalide")
    # Vérifier même les rectangles sans correspondance potentielle.
    for rectangle in (*verite, *predictions):
        intersection_union(rectangle, rectangle)
    libres = set(range(len(verite)))
    associations: list[int | None] = [None] * len(verite)
    for indice, prediction in enumerate(predictions):
        if not libres:
            break
        meilleur = max(sorted(libres), key=lambda i: intersection_union(prediction, verite[i]))
        if intersection_union(prediction, verite[meilleur]) >= seuil_iou:
            libres.remove(meilleur)
            associations[meilleur] = indice
    return associations


def detection(verite: list[tuple], predictions: list[tuple], seuil_iou: float = 0.5) -> dict:
    """Associe chaque prédiction, dans l'ordre fourni, à une zone de vérité unique."""
    trouves = sum(i is not None for i in associer_zones(verite, predictions, seuil_iou))
    return {"vrais_positifs": trouves, "faux_positifs": len(predictions) - trouves,
            "faux_negatifs": len(verite) - trouves,
            "precision": trouves / len(predictions) if predictions else None,
            "rappel": trouves / len(verite) if verite else None}


def recherche(requetes: list[tuple[bool, int | None, bool]]) -> dict:
    """Mesure rangs 1/5 et suggestions en galerie ouverte.

    Chaque tuple contient présence dans la galerie, rang de l'identité correcte
    ou None, puis existence d'une suggestion après application de l'abstention.
    """
    presentes = absentes = rang1 = rang5 = faux = abstentions = 0
    for presente, rang, suggestion in requetes:
        if (not isinstance(presente, bool) or not isinstance(suggestion, bool)
                or (rang is not None and (type(rang) is not int or rang < 1))
                or (not presente and rang is not None)):
            raise ValueError("Requête annotée invalide")
        abstentions += not suggestion
        if presente:
            presentes += 1
            rang1 += rang == 1
            rang5 += rang is not None and rang <= 5
        else:
            absentes += 1
            faux += suggestion
    return {"presentes": presentes, "absentes": absentes, "rappel_rang_1": rang1 / presentes if presentes else None,
            "rappel_rang_5": rang5 / presentes if presentes else None,
            "suggestions_erronees_absentes": faux / absentes if absentes else None,
            "abstentions": abstentions, "requetes": len(requetes)}


def regroupement(verite: dict[str, str], groupes: list[list[str]]) -> dict:
    """Précision et rappel par paires, avec isolés, groupes mixtes et fragmentation.

    La fragmentation compte, pour chaque personne, les groupes ou isolés en trop.
    """
    if any(not zone or not personne for zone, personne in verite.items()):
        raise ValueError("Annotation invalide")
    vus: set[str] = set()
    predites: set[tuple[str, str]] = set()
    mixtes = 0
    morceaux: dict[str, int] = defaultdict(int)
    for groupe in groupes:
        if (not groupe or len(set(groupe)) != len(groupe) or not set(groupe) <= verite.keys()
                or vus.intersection(groupe)):
            raise ValueError("Groupes invalides")
        vus.update(groupe)
        personnes = {verite[z] for z in groupe}
        mixtes += len(personnes) > 1
        for personne in personnes:
            morceaux[personne] += 1
        tries = sorted(groupe)
        predites.update((a, b) for i, a in enumerate(tries) for b in tries[i + 1:])
    for zone in set(verite) - vus:
        morceaux[verite[zone]] += 1
    ids = sorted(verite)
    correctes = {(a, b) for i, a in enumerate(ids) for b in ids[i + 1:] if verite[a] == verite[b]}
    communes = len(predites & correctes)
    return {"paires_correctes": communes, "paires_predites": len(predites), "paires_attendues": len(correctes),
            "precision": communes / len(predites) if predites else None,
            "rappel": communes / len(correctes) if correctes else None,
            "groupes_mixtes": mixtes, "isoles": len(set(verite) - vus) + sum(len(g) == 1 for g in groupes),
            "fragmentation": sum(morceaux.values()) - len(morceaux)}


def stabilite_regroupement(partitions: list[list[list[str]]]) -> dict:
    """Indice de Jaccard minimal des paires regroupées, entre le premier ordre d'arrivée et les autres."""
    if not partitions:
        raise ValueError("Aucun regroupement")
    ensembles = []
    for groupes in partitions:
        ensembles.append({(a, b) for groupe in groupes for a in groupe for b in groupe if a < b})
    reference = ensembles[0]
    indices = [len(reference & autre) / len(reference | autre) if reference | autre else 1.0
               for autre in ensembles[1:]]
    return {"ordres": len(partitions), "jaccard_minimal": min(indices) if indices else None}


def temps_execution(traiter: Callable[[], object], repetitions: int) -> dict:
    """Mesure la première itération puis médiane et p95, en secondes."""
    if not 1 <= repetitions <= 10000:
        raise ValueError("Nombre de répétitions invalide")
    temps = []
    for _ in range(repetitions):
        debut = time.perf_counter()
        traiter()
        temps.append(time.perf_counter() - debut)
    ordonnes = sorted(temps)
    return {"repetitions": repetitions, "premier": temps[0], "mediane": statistics.median(temps),
            "p95": ordonnes[math.ceil(0.95 * repetitions) - 1]}


def pic_memoire_mo() -> float | None:
    """Pic de mémoire résidente du processus ou de ses enfants terminés, en Mo (None hors POSIX).

    Le pic couvre toute la vie du processus : mesurer dans un processus dédié au moteur.
    """
    try:
        import resource
    except ImportError:
        return None
    pic = max(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    return pic * (1 if sys.platform == "darwin" else 1024) / 2**20


def cout_execution(traiter: Callable[[object], object], elements: list) -> dict:
    """Temps à froid, médiane, p95, débit et pic mémoire d'un traitement appliqué photo par photo."""
    if not elements:
        raise ValueError("Aucun élément à traiter")
    temps = []
    for element in elements:
        debut = time.perf_counter()
        traiter(element)
        temps.append(time.perf_counter() - debut)
    ordonnes = sorted(temps)
    total = math.fsum(temps)
    return {"photos": len(temps), "secondes_a_froid": temps[0],
            "mediane_secondes_par_photo": statistics.median(temps),
            "p95_secondes_par_photo": ordonnes[math.ceil(0.95 * len(temps)) - 1],
            "debit_photos_par_seconde": len(temps) / total if total else None,
            "pic_ram_mo": pic_memoire_mo()}


def empreinte_sha256(octets: bytes) -> str:
    return hashlib.sha256(octets).hexdigest()


def json_strict(texte: str | bytes):
    """Décode du JSON en refusant les clés dupliquées et les constantes non finies."""
    def objet(elements: list[tuple[str, object]]) -> dict:
        resultat = dict(elements)
        if len(resultat) != len(elements):
            raise ValueError("Clé dupliquée")
        return resultat

    def constante(nom: str):
        raise ValueError("Constante non finie")

    try:
        return json.loads(texte, object_pairs_hook=objet, parse_constant=constante)
    except (ValueError, RecursionError):
        raise ValueError("JSON invalide") from None


@dataclass(frozen=True)
class Regle:
    """Règle de décision pré-enregistrée, liée à l'empreinte du fichier qui la porte."""

    empreinte: str
    contenu: dict
    fmr_cible: float
    population_etalonnage: str
    marge_fixe: float | None
    suggestions_erronees_cible: float | None
    plafonds_fmr: dict[str, float]
    relations_facultatives: frozenset[str]
    plafonds_fnmr: dict[str, float]
    taille_galerie_reference: int
    plafond_suggestions_erronees: float
    rappels_minimaux: dict[str, float]
    budget: dict[str, float]
    accord_zones_minimal: float
    accord_identites_minimal: float
    familles_minimum: int
    denominateur_minimum: int
    part_maximale_famille: float
    cellule_minimale: int
    graine_repartition: int
    proportions: dict[str, float]
    repetitions: int
    graine_bootstrap: int


def _champs(valeur: object, obligatoires: Iterable[str], facultatifs: Iterable[str] = ()) -> dict:
    obligatoires = set(obligatoires)
    if (not isinstance(valeur, dict) or not obligatoires <= valeur.keys()
            or not valeur.keys() <= obligatoires | set(facultatifs)):
        raise ValueError("Règle : champs absents ou inconnus")
    return valeur


def _nombre(valeur: object, minimum: float, maximum: float, *, entier: bool = False):
    if (isinstance(valeur, bool) or not isinstance(valeur, int if entier else (int, float))
            or not math.isfinite(valeur) or not minimum <= valeur <= maximum):
        raise ValueError("Règle : valeur numérique invalide")
    return valeur if entier else float(valeur)


def _taux_par_cle(valeur: object, autorisees: Iterable[str], obligatoires: Iterable[str] = ()) -> dict[str, float]:
    champs = _champs(valeur, obligatoires, autorisees)
    if not champs:
        raise ValueError("Règle : au moins une limite est requise")
    return {cle: _nombre(taux, 0, 1) for cle, taux in sorted(champs.items())}


def lire_regle(octets: bytes) -> Regle:
    """Valide une règle de décision et lui associe l'empreinte SHA-256 du fichier exact."""
    brut = _champs(json_strict(octets), ("format", "etalonnage", "plafonds_fmr", "plafonds_fnmr", "recherche",
                                         "budget", "annotation", "effectifs", "repartition", "bootstrap"),
                   ("relations_facultatives",))
    if brut["format"] != FORMAT_REGLE:
        raise ValueError("Règle : format inconnu")
    etalonnage = _champs(brut["etalonnage"], ("fmr_cible", "population", "marge"))
    marge = etalonnage["marge"]
    if not isinstance(marge, dict) or len(marge) != 1 or not marge.keys() <= {"fixe", "suggestions_erronees_cible"}:
        raise ValueError("Règle : la marge est soit fixe, soit étalonnée sur une cible")
    if etalonnage["population"] not in ("sans_lien", "imposteurs"):
        raise ValueError("Règle : population d'étalonnage inconnue")
    fmr_cible = _nombre(etalonnage["fmr_cible"], 0, 1)
    if not 0 < fmr_cible < 1:
        raise ValueError("Règle : FMR cible hors de ]0, 1[")
    plafonds_fmr = _taux_par_cle(brut["plafonds_fmr"], CELLULES_FMR, RELATIONS_EXIGEES)
    facultatives = brut.get("relations_facultatives", [])
    if (not isinstance(facultatives, list) or len(set(facultatives)) != len(facultatives)
            or not set(facultatives) <= plafonds_fmr.keys() - {"fratrie", "parent_enfant", "sans_lien"}):
        raise ValueError("Règle : relations facultatives invalides")
    recherche_ = _champs(brut["recherche"], ("taille_galerie_reference", "plafond_suggestions_erronees_absentes",
                                              "rappels_minimaux"))
    budget = _champs(brut["budget"], (), BUDGETS)
    if not budget:
        raise ValueError("Règle : budget matériel absent")
    annotation = _champs(brut["annotation"], ("accord_zones_minimal", "accord_identites_minimal"))
    effectifs = _champs(brut["effectifs"], ("familles_minimum", "denominateur_minimum", "part_maximale_famille",
                                            "cellule_minimale"))
    cellule = _nombre(effectifs["cellule_minimale"], 2, 10**9, entier=True)
    part = _nombre(effectifs["part_maximale_famille"], 0, 1)
    repartition = _champs(brut["repartition"], ("graine", "proportions"))
    proportions = _taux_par_cle(repartition["proportions"], (), LOTS)
    if min(proportions.values()) <= 0 or not math.isclose(math.fsum(proportions.values()), 1, abs_tol=1e-9):
        raise ValueError("Règle : proportions strictement positives de somme 1 requises")
    bootstrap = _champs(brut["bootstrap"], ("repetitions", "graine"))
    if part <= 0:
        raise ValueError("Règle : part maximale d'une famille nulle")
    return Regle(
        empreinte=empreinte_sha256(octets), contenu=brut, fmr_cible=fmr_cible,
        population_etalonnage=etalonnage["population"],
        marge_fixe=_nombre(marge["fixe"], 0, 2) if "fixe" in marge else None,
        suggestions_erronees_cible=(_nombre(marge["suggestions_erronees_cible"], 0, 1)
                                    if "suggestions_erronees_cible" in marge else None),
        plafonds_fmr=plafonds_fmr, relations_facultatives=frozenset(facultatives),
        plafonds_fnmr=_taux_par_cle(brut["plafonds_fnmr"], TRANCHES_ECART, ("toutes",)),
        taille_galerie_reference=_nombre(recherche_["taille_galerie_reference"], 1, 10**9, entier=True),
        plafond_suggestions_erronees=_nombre(recherche_["plafond_suggestions_erronees_absentes"], 0, 1),
        rappels_minimaux=_taux_par_cle(recherche_["rappels_minimaux"], RAPPELS),
        budget={cle: _nombre(valeur, 0, 10**12) for cle, valeur in sorted(budget.items())},
        accord_zones_minimal=_nombre(annotation["accord_zones_minimal"], 0, 1),
        accord_identites_minimal=_nombre(annotation["accord_identites_minimal"], 0, 1),
        familles_minimum=_nombre(effectifs["familles_minimum"], 2, 10**9, entier=True),
        denominateur_minimum=_nombre(effectifs["denominateur_minimum"], cellule, 10**9, entier=True),
        part_maximale_famille=part, cellule_minimale=cellule,
        graine_repartition=_nombre(repartition["graine"], 0, 2**63, entier=True), proportions=proportions,
        repetitions=_nombre(bootstrap["repetitions"], 100, 100_000, entier=True),
        graine_bootstrap=_nombre(bootstrap["graine"], 0, 2**63, entier=True))


def unites_familiales(familles: Iterable[str], liens: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Fusionne les familles liées (prise de vue, séance, copie ou parenté) en unités indépendantes.

    Chaque famille reçoit pour unité le plus petit identifiant de son groupe.
    """
    parent = {famille: famille for famille in familles}
    if not all(parent):
        raise ValueError("Famille sans identifiant")

    def racine(famille: str) -> str:
        while parent[famille] != famille:
            parent[famille] = parent[parent[famille]]
            famille = parent[famille]
        return famille

    for a, b in liens:
        if a not in parent or b not in parent:
            raise ValueError("Lien vers une famille inconnue")
        petite, grande = sorted((racine(a), racine(b)))
        parent[grande] = petite
    return {famille: racine(famille) for famille in sorted(parent)}


def repartir_familles(unites: dict[str, str], *, graine: int, proportions: dict[str, float]) -> dict[str, str]:
    """Affecte chaque unité familiale entière à un lot, de façon déterministe.

    L'ordre dépend seulement de la graine et des identifiants. Ajouter ou retirer
    une famille change la répartition : la figer avant tout calcul de score.
    """
    if set(proportions) != set(LOTS) or min(proportions.values()) <= 0:
        raise ValueError("Proportions invalides")
    ordre = sorted(set(unites.values()), key=lambda u: hashlib.sha256(f"{graine}\x00{u}".encode()).digest())
    if len(ordre) < len(LOTS):
        raise ValueError("Au moins une unité familiale indépendante par lot est requise")
    total = math.fsum(proportions.values())
    ideal = {lot: proportions[lot] / total * len(ordre) for lot in LOTS}
    tailles = {lot: max(1, math.floor(ideal[lot])) for lot in LOTS}
    while sum(tailles.values()) > len(ordre):
        lot = max((lot for lot in LOTS if tailles[lot] > 1), key=lambda lot: tailles[lot] - ideal[lot])
        tailles[lot] -= 1
    while sum(tailles.values()) < len(ordre):
        lot = max(LOTS, key=lambda lot: ideal[lot] - tailles[lot])
        tailles[lot] += 1
    lots = {}
    debut = 0
    for lot in LOTS:
        lots.update(dict.fromkeys(ordre[debut:debut + tailles[lot]], lot))
        debut += tailles[lot]
    return {famille: lots[unite] for famille, unite in sorted(unites.items())}


def _score_valide(score: object) -> bool:
    return isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score) and -1 <= score <= 1


def etalonner_seuil(scores_imposteurs: list[float | None], fmr_cible: float) -> dict:
    """Plus petit seuil dont le FMR ne dépasse pas la cible, sur le seul lot de calibration.

    Un score absent (échec de détection ou d'extraction) reste au dénominateur.
    """
    if not math.isfinite(fmr_cible) or not 0 < fmr_cible < 1:
        raise ValueError("FMR cible invalide")
    if any(score is not None and not _score_valide(score) for score in scores_imposteurs):
        raise ValueError("Score invalide")
    if not scores_imposteurs:
        raise ValueError("Aucune paire d'imposteurs pour l'étalonnage")
    valides = sorted((score for score in scores_imposteurs if score is not None), reverse=True)
    autorisees = math.floor(fmr_cible * len(scores_imposteurs))
    if autorisees >= len(valides):
        seuil = -1.0
    else:
        seuil = math.nextafter(valides[autorisees], math.inf)
        if seuil > 1:
            raise ValueError("Étalonnage impossible : trop d'imposteurs au score maximal")
    fausses = sum(score >= seuil for score in valides)
    return {"seuil": seuil, "fmr_cible": fmr_cible, "paires": len(scores_imposteurs),
            "fausses_correspondances": fausses, "fmr_observe": fausses / len(scores_imposteurs),
            "resolution_suffisante": autorisees >= 1}


@dataclass(frozen=True)
class Requete:
    """Scores des candidats classés d'une requête, sans identité."""

    scores: tuple[float, ...]
    presente: bool
    rang: int | None
    unite: str = ""

    def __post_init__(self) -> None:
        if not all(_score_valide(score) for score in self.scores):
            raise ValueError("Score invalide")
        if any(a < b for a, b in zip(self.scores, self.scores[1:], strict=False)):
            raise ValueError("Candidats non triés")
        if not isinstance(self.presente, bool) or (self.rang is not None and (
                type(self.rang) is not int or not 1 <= self.rang <= len(self.scores) or not self.presente)):
            raise ValueError("Requête annotée invalide")


def suggestion(requete: Requete, seuil: float, marge: float) -> bool:
    """Indique si le premier candidat serait proposé (même règle que `visages.retenir_candidat`)."""
    scores = requete.scores
    return bool(scores) and scores[0] >= seuil and (len(scores) == 1 or scores[0] - scores[1] >= marge)


def etalonner_marge(requetes: list[Requete], seuil: float, taux_cible: float) -> dict:
    """Plus petite marge limitant à la cible les suggestions quand la bonne personne est absente."""
    if not math.isfinite(taux_cible) or not 0 <= taux_cible <= 1 or not _score_valide(seuil):
        raise ValueError("Paramètres d'étalonnage invalides")
    absentes = [requete for requete in requetes if not requete.presente]
    if not absentes:
        raise ValueError("Aucune requête sans identité en galerie pour étalonner la marge")
    ecarts = sorted((math.inf if len(r.scores) == 1 else r.scores[0] - r.scores[1]
                     for r in absentes if r.scores and r.scores[0] >= seuil), reverse=True)
    autorisees = math.floor(taux_cible * len(absentes))
    marge = 0.0 if autorisees >= len(ecarts) else math.nextafter(ecarts[autorisees], math.inf)
    if not marge <= 2:
        raise ValueError("Étalonnage de la marge impossible : aucun second candidat à comparer")
    erronees = sum(suggestion(requete, seuil, marge) for requete in absentes)
    return {"marge": marge, "taux_cible": taux_cible, "requetes_absentes": len(absentes),
            "suggestions_erronees": erronees, "taux_observe": erronees / len(absentes)}


def intervalle_wilson(evenements: int, total: int) -> tuple[float, float]:
    """Intervalle de Wilson à 95 %, valable pour des observations indépendantes."""
    if total < 1 or not 0 <= evenements <= total:
        raise ValueError("Effectifs invalides")
    z = 1.959963984540054
    taux = evenements / total
    centre = (taux + z * z / (2 * total)) / (1 + z * z / total)
    demi = z * math.sqrt(taux * (1 - taux) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, centre - demi), min(1.0, centre + demi)


def _cumuler(observations: list, largeur: int) -> tuple[dict[tuple[str, ...], list[int]], Counter]:
    cumul: dict[tuple[str, ...], list[int]] = defaultdict(lambda: [0] * (largeur + 1))
    presence: Counter = Counter()
    for unites, *evenements in observations:
        cle = tuple(sorted(set(unites)))
        if not 1 <= len(cle) <= 2 or not all(cle):
            raise ValueError("Unité familiale absente")
        for indice, evenement in enumerate(evenements):
            cumul[cle][indice] += bool(evenement)
        cumul[cle][largeur] += 1
        presence.update(cle)
    return cumul, presence


def _tirages(cumul: dict, presence: Counter, repetitions: int, graine: int, statistique: Callable) -> list[float]:
    """Rééchantillonne les unités ; une paire entre deux unités pèse le produit de leurs tirages."""
    unites = sorted(presence)
    elements = list(cumul.items())
    rng = random.Random(graine)
    valeurs = []
    for _ in range(repetitions):
        tirage = Counter(rng.choices(unites, k=len(unites)))
        sommes = [0] * len(elements[0][1])
        for cle, comptes in elements:
            poids = tirage[cle[0]] * (tirage[cle[1]] if len(cle) == 2 else 1)
            if poids:
                for indice, compte in enumerate(comptes):
                    sommes[indice] += poids * compte
        if sommes[-1]:
            valeurs.append(statistique(sommes))
    return sorted(valeurs) if len(valeurs) >= 0.9 * repetitions else []


def mesurer(observations: list[Observation], *, repetitions: int = 2000, graine: int = 0) -> dict:
    """Taux, dénominateurs et intervalle à 95 % par rééchantillonnage des unités familiales.

    Chaque observation porte une ou deux unités (paire entre deux familles) et un
    événement. L'intervalle retient les bornes extrêmes du rééchantillonnage et de
    Wilson : ce dernier évite un intervalle nul quand aucun événement n'est observé,
    mais suppose des observations indépendantes et ne remplace pas le nombre de familles.
    """
    if repetitions < 100:
        raise ValueError("Paramètres invalides")
    cumul, presence = _cumuler(observations, 1)
    total = len(observations)
    evenements = sum(comptes[0] for comptes in cumul.values())
    resultat = {"numerateur": evenements, "denominateur": total, "taux": evenements / total if total else None,
                "familles": len(presence),
                "part_maximale_famille": max(presence.values()) / total if total else None, "ic95": None}
    if total and len(presence) >= 2:
        taux = _tirages(cumul, presence, repetitions, graine, lambda sommes: sommes[0] / sommes[1])
        if taux:
            basse, haute = intervalle_wilson(evenements, total)
            resultat["ic95"] = {"basse": min(basse, taux[int(0.025 * (len(taux) - 1))]),
                                "haute": max(haute, taux[int(0.975 * (len(taux) - 1))])}
    return resultat


def difference_appariee(premieres: list[Observation], secondes: list[Observation], *,
                        repetitions: int = 2000, graine: int = 0) -> dict:
    """Écart de taux entre deux moteurs sur les mêmes observations, rééchantillonné par unité familiale."""
    if repetitions < 100:
        raise ValueError("Paramètres invalides")
    if len(premieres) != len(secondes) or any(a[0] != b[0] for a, b in zip(premieres, secondes, strict=True)):
        raise ValueError("Protocole non constant : observations non appariées")
    cumul, presence = _cumuler([(a[0], a[1], b[1]) for a, b in zip(premieres, secondes, strict=True)], 2)
    total = len(premieres)
    ecart = sum(comptes[0] - comptes[1] for comptes in cumul.values())
    resultat = {"denominateur": total, "familles": len(presence), "ecart": ecart / total if total else None,
                "ic95": None}
    if total and len(presence) >= 2:
        ecarts = _tirages(cumul, presence, repetitions, graine, lambda sommes: (sommes[0] - sommes[1]) / sommes[2])
        if ecarts:
            resultat["ic95"] = {"basse": ecarts[int(0.025 * (len(ecarts) - 1))],
                                "haute": ecarts[int(0.975 * (len(ecarts) - 1))]}
    return resultat


def verdict(mesure: dict | None, regle: Regle, *, plafond: float | None = None,
            plancher: float | None = None) -> dict:
    """Confronte une mesure à une limite pré-enregistrée : respecte, ne respecte pas ou non concluant.

    Sans effectifs suffisants ou sans intervalle, la mesure ne conclut dans aucun sens.
    Sinon l'intervalle entier doit se trouver du bon côté de la limite.
    """
    if (plafond is None) == (plancher is None):
        raise ValueError("Une limite et une seule est requise")
    limite = {"plafond": plafond} if plancher is None else {"plancher": plancher}
    if mesure is None or not mesure["denominateur"]:
        return {"verdict": NON_CONCLUANT, "motifs": ["mesure_absente"], **limite}
    motifs = []
    if mesure["denominateur"] < regle.denominateur_minimum:
        motifs.append("denominateur_insuffisant")
    if mesure["familles"] < regle.familles_minimum:
        motifs.append("familles_insuffisantes")
    if mesure["part_maximale_famille"] > regle.part_maximale_famille:
        motifs.append("famille_dominante")
    if mesure["ic95"] is None:
        motifs.append("intervalle_indisponible")
    if motifs:
        return {"verdict": NON_CONCLUANT, "motifs": motifs, **limite}
    basse, haute = mesure["ic95"]["basse"], mesure["ic95"]["haute"]
    if plancher is None:
        etat = RESPECTE if haute <= plafond else NE_RESPECTE_PAS if basse > plafond else NON_CONCLUANT
    else:
        etat = RESPECTE if basse >= plancher else NE_RESPECTE_PAS if haute < plancher else NON_CONCLUANT
    return {"verdict": etat, "motifs": ["intervalle_chevauche_la_limite"] if etat == NON_CONCLUANT else [], **limite}


def verdict_budget(valeur: float | None, *, maximum: float | None = None, minimum: float | None = None) -> dict:
    """Compare une mesure matérielle à son budget ; une mesure absente ne conclut pas."""
    if (maximum is None) == (minimum is None):
        raise ValueError("Une limite et une seule est requise")
    limite = {"maximum": maximum} if minimum is None else {"minimum": minimum}
    if valeur is None:
        return {"verdict": NON_CONCLUANT, "motifs": ["mesure_absente"], "valeur": None, **limite}
    conforme = valeur <= maximum if minimum is None else valeur >= minimum
    return {"verdict": RESPECTE if conforme else NE_RESPECTE_PAS, "motifs": [], "valeur": valeur, **limite}


def verdict_global(verdicts: Iterable[str]) -> str:
    """Un seul échec suffit à ne pas respecter la règle ; un seul doute empêche de conclure."""
    verdicts = list(verdicts)
    if NE_RESPECTE_PAS in verdicts:
        return NE_RESPECTE_PAS
    if not verdicts or any(etat != RESPECTE for etat in verdicts):
        return NON_CONCLUANT
    return RESPECTE


def masquer_petites_cellules(valeur: object, minimum: int) -> object:
    """Supprime du rapport toute cellule d'effectif inférieur au minimum (risque de réidentification)."""
    if isinstance(valeur, list):
        return [masquer_petites_cellules(element, minimum) for element in valeur]
    if not isinstance(valeur, dict):
        return valeur
    for cle in ("denominateur", "paires"):
        effectif = valeur.get(cle)
        if type(effectif) is int and effectif < minimum:
            return {"masquee": True, "effectif_inferieur_a": minimum}
    return {cle: masquer_petites_cellules(element, minimum) for cle, element in valeur.items()}


def masquer_effectif(effectif: int, minimum: int) -> int | str:
    """Remplace un petit effectif non nul par une borne."""
    return effectif if effectif == 0 or effectif >= minimum else f"<{minimum}"


def accord_annotateurs(premier: list[Hashable], second: list[Hashable]) -> dict:
    """Accord observé et kappa de Cohen entre deux lecteurs indépendants, étiquette par étiquette."""
    if len(premier) != len(second):
        raise ValueError("Annotations non appariées")
    total = len(premier)
    if not total:
        return {"denominateur": 0, "accords": 0, "accord_observe": None, "accord_attendu": None, "kappa": None}
    accords = sum(a == b for a, b in zip(premier, second, strict=True))
    frequences_a, frequences_b = Counter(premier), Counter(second)
    attendu = sum(frequences_a[etiquette] * frequences_b[etiquette] for etiquette in frequences_a) / total**2
    return {"denominateur": total, "accords": accords, "accord_observe": accords / total, "accord_attendu": attendu,
            "kappa": (accords / total - attendu) / (1 - attendu) if attendu < 1 else None}
