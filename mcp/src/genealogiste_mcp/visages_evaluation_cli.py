"""Lanceur local de l'évaluation des rapprochements de visages sur corpus privé.

Lit des annotations et des scores pseudonymisés conservés hors dépôt, applique la
règle de décision pré-enregistrée et écrit un rapport agrégé. Aucun accès réseau,
aucune photographie, aucun vecteur. Les messages ne citent que le rôle du fichier
et un numéro de ligne, jamais un identifiant du corpus.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import stat
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

from .config import Config, load_config
from .visages_evaluation import (
    BUDGETS,
    CELLULES_FMR,
    LOTS,
    NON_CONCLUANT,
    RELATIONS,
    RESPECTE,
    TRANCHES_ECART,
    Observation,
    Regle,
    Requete,
    accord_annotateurs,
    associer_zones,
    difference_appariee,
    empreinte_sha256,
    etalonner_marge,
    etalonner_seuil,
    json_strict,
    lire_regle,
    masquer_effectif,
    masquer_petites_cellules,
    mesurer,
    regroupement,
    repartir_familles,
    stabilite_regroupement,
    suggestion,
    tranche_age,
    unites_familiales,
    verdict,
    verdict_budget,
    verdict_global,
)

FORMAT_ANNOTATIONS = "genealogiste-visages-annotations/1"
FORMAT_SCORES = "genealogiste-visages-scores/1"
FORMAT_RAPPORT = "genealogiste-visages-rapport/1"
FORMAT_REPARTITION = "genealogiste-visages-repartition/1"
FORMAT_ACCORD = "genealogiste-visages-accord/1"
NOM_MOTEUR = re.compile(r"[A-Za-z0-9._+-]{1,64}")
TAILLE_MAX = 256 * 2**20
ROLES = ("reference", "requete")
AXES = {"taille": ("petit", "moyen", "grand"), "pose": ("face", "trois_quarts", "profil"),
        "qualite": ("bonne", "moyenne", "degradee")}
AGE_ENFANCE_MAX, AGE_ADULTE_MIN = 12, 18
COUTS = ("photos", "fils", "secondes_a_froid", "mediane_secondes_par_photo", "p95_secondes_par_photo",
         "debit_photos_par_seconde", "pic_ram_mo", "octets_pour_1000_visages", "secondes_reindexation")
NON_EVALUE = "non_evalue"
AVERTISSEMENT = ("Rapport agrégé expérimental. Le verdict ne porte que sur les limites pré-enregistrées ; "
                 "licences, droits sur les images, cadre légal et validation humaine restent à vérifier. "
                 "De petits effectifs peuvent permettre une réidentification.")
INTERVALLES = ("IC 95 % : rééchantillonnage des unités familiales (percentiles), élargi aux bornes de Wilson "
               "calculées sur les observations.")


class ErreurEntree(ValueError):
    """Entrée refusée ; le message ne contient aucun identifiant du corpus."""


def verifier_emplacement(config: Config, chemin: Path, role: str) -> None:
    """Refuse le dépôt du plugin, l'arbre, les pièces, les médias et tout dépôt Git."""
    chemin = chemin.resolve()
    racines = {config.data_dir.resolve(), config.pieces_root.resolve(),
               *(Path(racine).resolve() for racine in config.media_racines)}
    depot = Path(__file__).resolve().parents[3]
    if (depot / "mcp" / "pyproject.toml").is_file():
        racines.add(depot)
    if any(chemin == racine or chemin.is_relative_to(racine) for racine in racines):
        raise ErreurEntree(f"{role} : emplacement refusé, à placer hors du dépôt, de l'arbre et des pièces")
    for parent in (chemin, *chemin.parents):
        if parent.is_dir() and ((parent / ".git").exists() or (
                (parent / "HEAD").is_file() and (parent / "objects").is_dir() and (parent / "refs").is_dir())):
            raise ErreurEntree(f"{role} : emplacement refusé, à placer hors de tout dépôt Git")


def _lire(chemin: Path, role: str, *, prive: bool) -> bytes:
    try:
        descripteur = os.open(chemin, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        raise ErreurEntree(f"{role} : fichier illisible") from None
    with os.fdopen(descripteur, "rb") as fichier:
        infos = os.fstat(fichier.fileno())
        if not stat.S_ISREG(infos.st_mode) or infos.st_size > TAILLE_MAX:
            raise ErreurEntree(f"{role} : fichier ordinaire de taille raisonnable requis")
        if prive and (infos.st_mode & 0o077 or (hasattr(os, "geteuid") and infos.st_uid != os.geteuid())):
            raise ErreurEntree(f"{role} : fichier privé (mode 600) appartenant à l'utilisateur requis")
        return fichier.read()


def lire_prive(config: Config, chemin: Path, role: str) -> bytes:
    """Lit un fichier privé situé hors dépôt, arbre et dépôt Git."""
    verifier_emplacement(config, chemin, role)
    return _lire(chemin, role, prive=True)


def controler_sortie(config: Config, chemin: Path) -> None:
    """Vérifie avant tout calcul que la sortie sera privée, nouvelle et hors dépôt."""
    verifier_emplacement(config, chemin, "sortie")
    try:
        infos = os.stat(chemin.parent)
    except OSError:
        raise ErreurEntree("sortie : répertoire privé existant requis") from None
    if (not stat.S_ISDIR(infos.st_mode) or infos.st_mode & 0o077
            or (hasattr(os, "geteuid") and infos.st_uid != os.geteuid())):
        raise ErreurEntree("sortie : répertoire privé (mode 700) appartenant à l'utilisateur requis")
    if os.path.lexists(chemin):
        raise ErreurEntree("sortie : le fichier existe déjà et n'est jamais écrasé")


def ecrire_prive(chemin: Path, contenu: dict) -> None:
    """Écrit un JSON déterministe, lisible par l'utilisateur seul, sans remplacer un fichier."""
    texte = json.dumps(contenu, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    try:
        descripteur = os.open(chemin, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError:
        raise ErreurEntree("sortie : écriture impossible ou fichier déjà présent") from None
    with os.fdopen(descripteur, "w", encoding="utf-8") as fichier:
        fichier.write(texte)


class _Ligne:
    """Ligne JSONL en cours de validation ; ses erreurs ne citent aucune valeur."""

    def __init__(self, role: str, numero: int, objet: dict) -> None:
        self.role, self.numero, self.objet = role, numero, objet
        self.lus = {"type"}

    def erreur(self, motif: str) -> ErreurEntree:
        return ErreurEntree(f"{self.role}, ligne {self.numero} : {motif}")

    def _valeur(self, cle: str, types: type | tuple, facultatif: bool):
        self.lus.add(cle)
        valeur = self.objet.get(cle)
        if valeur is None:
            if facultatif:
                return None
            raise self.erreur(f"champ « {cle} » absent")
        if isinstance(valeur, bool) != (types is bool) or not isinstance(valeur, types):
            raise self.erreur(f"champ « {cle} » invalide")
        return valeur

    def identifiant(self, cle: str, *, facultatif: bool = False) -> str | None:
        valeur = self._valeur(cle, str, facultatif)
        if valeur is not None and (not valeur or valeur != valeur.strip() or len(valeur) > 128):
            raise self.erreur(f"champ « {cle} » invalide")
        return valeur

    def texte(self, cle: str) -> str | None:
        valeur = self._valeur(cle, str, True)
        if valeur is not None and (not valeur.isprintable() or len(valeur) > 200):
            raise self.erreur(f"champ « {cle} » invalide")
        return valeur

    def nombre(self, cle: str, minimum: float, maximum: float, *, facultatif: bool = False,
               entier: bool = False) -> float | int | None:
        valeur = self._valeur(cle, int if entier else (int, float), facultatif)
        if valeur is not None and not minimum <= valeur <= maximum:
            raise self.erreur(f"champ « {cle} » hors bornes")
        return valeur

    def booleen(self, cle: str, *, defaut: bool | None = False) -> bool:
        valeur = self._valeur(cle, bool, defaut is not None)
        return defaut if valeur is None else valeur

    def choix(self, cle: str, valeurs: tuple[str, ...], *, facultatif: bool = True) -> str | None:
        valeur = self._valeur(cle, str, facultatif)
        if valeur is not None and valeur not in valeurs:
            raise self.erreur(f"champ « {cle} » hors vocabulaire")
        return valeur

    def liste(self, cle: str) -> list:
        return self._valeur(cle, list, False)

    def cadre(self, valeur: object) -> tuple[float, float, float, float]:
        if (not isinstance(valeur, list) or len(valeur) != 4
                or any(isinstance(x, bool) or not isinstance(x, (int, float)) or abs(x) > 1e9 for x in valeur)
                or valeur[2] <= 0 or valeur[3] <= 0):
            raise self.erreur("cadre invalide, [x, y, largeur, hauteur] attendu")
        return tuple(float(x) for x in valeur)

    def intervalle(self, cle: str) -> tuple[int, int] | None:
        """Intervalle facultatif d'années inclusives, [début, fin]."""
        valeur = self._valeur(cle, list, True)
        if valeur is not None and (len(valeur) != 2 or any(type(x) is not int for x in valeur)
                                   or not 1000 <= valeur[0] <= valeur[1] <= 2200):
            raise self.erreur(f"champ « {cle} » invalide, [année de début, année de fin] attendu")
        return None if valeur is None else (valeur[0], valeur[1])

    def fin(self) -> None:
        if self.objet.keys() - self.lus:
            raise self.erreur("champ inconnu")


def _lignes(octets: bytes, role: str, format_attendu: str) -> list[_Ligne]:
    try:
        texte = octets.decode("utf-8")
    except UnicodeDecodeError:
        raise ErreurEntree(f"{role} : UTF-8 requis") from None
    lignes = []
    for numero, brute in enumerate(texte.splitlines(), 1):
        if not brute.strip():
            continue
        try:
            objet = json_strict(brute)
        except ValueError:
            raise ErreurEntree(f"{role}, ligne {numero} : JSON invalide") from None
        if not isinstance(objet, dict) or not isinstance(objet.get("type"), str):
            raise ErreurEntree(f"{role}, ligne {numero} : objet muni d'un champ « type » attendu")
        lignes.append(_Ligne(role, numero, objet))
    if not lignes or lignes[0].objet["type"] != "entete" or lignes[0].objet.get("format") != format_attendu:
        raise ErreurEntree(f"{role} : première ligne d'en-tête au format {format_attendu} attendue")
    lignes[0].lus.add("format")
    return lignes


@dataclass(frozen=True)
class Zone:
    photo: str
    capture: str
    famille: str
    personne: str | None
    age: int | None
    age_incertain: bool
    incertain: bool
    role: str | None
    cadre: tuple[float, float, float, float] | None
    taille: str | None
    pose: str | None
    qualite: str | None
    prise_de_vue: tuple[int, int] | None = None


@dataclass
class Corpus:
    zones: dict[str, Zone]
    personnes: dict[str, str]
    photos: dict[str, list[str]]
    relations: dict[frozenset[str], str]
    unites: dict[str, str]
    lots: dict[str, str]
    chronologie: dict[str, tuple[tuple[int, int] | None, tuple[int, int] | None]] = field(default_factory=dict)

    def relation(self, a: Zone, b: Zone) -> str:
        if a.personne == b.personne:
            return "meme"
        declaree = self.relations.get(frozenset((a.personne, b.personne)))
        return declaree or ("autre" if a.famille == b.famille else "sans_lien")

    def unite(self, zone: Zone) -> str:
        return self.unites[zone.famille]

    def lot(self, zone: Zone) -> str:
        return self.lots[zone.famille]


def charger_corpus(octets: bytes, role: str, regle: Regle | None = None) -> Corpus:
    """Valide les annotations arbitrées, regroupe les familles liées et les répartit si une règle est fournie."""
    entete, *lignes = _lignes(octets, role, FORMAT_ANNOTATIONS)
    entete.fin()
    zones: dict[str, Zone] = {}
    personnes: dict[str, str] = {}
    captures: dict[str, str] = {}
    photos: dict[str, list[str]] = defaultdict(list)
    roles: dict[str, set[str]] = defaultdict(set)
    familles_par_capture: dict[str, set[str]] = defaultdict(set)
    declarees: list[tuple[_Ligne, str, str, str]] = []
    datees: list[tuple[_Ligne, str, tuple]] = []
    for ligne in lignes:
        genre = ligne.objet["type"]
        if genre == "zone":
            identifiant = ligne.identifiant("zone")
            cadre = ligne.objet.get("cadre")
            ligne.lus.add("cadre")
            zone = Zone(
                photo=ligne.identifiant("photo"), capture=ligne.identifiant("capture"),
                famille=ligne.identifiant("famille"), personne=ligne.identifiant("personne", facultatif=True),
                age=ligne.nombre("age", 0, 120, facultatif=True, entier=True),
                age_incertain=ligne.booleen("age_incertain"), incertain=ligne.booleen("incertain"),
                role=ligne.choix("role", ROLES), cadre=None if cadre is None else ligne.cadre(cadre),
                prise_de_vue=ligne.intervalle("prise_de_vue"),
                **{axe: ligne.choix(axe, valeurs) for axe, valeurs in AXES.items()})
            if identifiant in zones:
                raise ligne.erreur("zone déjà annotée")
            if zone.personne is not None and personnes.setdefault(zone.personne, zone.famille) != zone.famille:
                raise ligne.erreur("personne rattachée à deux familles")
            if captures.setdefault(zone.photo, zone.capture) != zone.capture:
                raise ligne.erreur("photographie rattachée à deux prises de vue")
            if zone.role:
                roles[zone.capture].add(zone.role)
                if len(roles[zone.capture]) > 1:
                    raise ligne.erreur("prise de vue partagée entre références et requêtes")
            zones[identifiant] = zone
            photos[zone.photo].append(identifiant)
            familles_par_capture[zone.capture].add(zone.famille)
        elif genre == "relation":
            declarees.append((ligne, ligne.identifiant("a"), ligne.identifiant("b"),
                              ligne.choix("relation", tuple(sorted(RELATIONS - {"meme"})), facultatif=False)))
        elif genre == "personne":
            datees.append((ligne, ligne.identifiant("personne"),
                           (ligne.intervalle("naissance"), ligne.intervalle("deces"))))
        else:
            raise ligne.erreur("type de ligne inconnu")
        ligne.fin()
    chronologie: dict[str, tuple] = {}
    for ligne, personne, dates in datees:
        if personne not in personnes or personne in chronologie:
            raise ligne.erreur("personne sans zone ou décrite deux fois")
        chronologie[personne] = dates
    relations: dict[frozenset[str], str] = {}
    liens: list[tuple[str, str]] = []
    for ligne, a, b, relation in declarees:
        cle = frozenset((a, b))
        if a == b or a not in personnes or b not in personnes or cle in relations:
            raise ligne.erreur("relation invalide, en double ou vers une personne sans zone")
        relations[cle] = relation
        if relation != "sans_lien":
            liens.append((personnes[a], personnes[b]))
    for familles in familles_par_capture.values():
        premiere, *autres = sorted(familles)
        liens.extend((premiere, autre) for autre in autres)
    unites = unites_familiales({zone.famille for zone in zones.values()}, liens)
    lots: dict[str, str] = {}
    if regle is not None:
        try:
            lots = repartir_familles(unites, graine=regle.graine_repartition, proportions=regle.proportions)
        except ValueError as erreur:
            raise ErreurEntree(f"{role} : {erreur}") from None
    return Corpus(zones, personnes, dict(photos), relations, unites, lots, chronologie)


@dataclass
class Scores:
    description: dict
    paires: dict[tuple[str, str], tuple[_Ligne, float | None]]
    requetes: dict[tuple[str, int], tuple[_Ligne, bool, list[tuple[str, float]]]]
    detections: dict[str, tuple[_Ligne, list[tuple]]]
    groupes: dict[str, tuple[_Ligne, list[list[str]]]]
    cout: dict | None


def charger_scores(octets: bytes, role: str) -> Scores:
    """Valide les scores d'un moteur ou d'un témoin, sans les rapprocher des annotations."""
    entete, *lignes = _lignes(octets, role, FORMAT_SCORES)
    nom = entete.identifiant("moteur")
    if not NOM_MOTEUR.fullmatch(nom):
        raise entete.erreur("nom de moteur invalide")
    description = {"moteur": nom, "temoin": entete.booleen("temoin", defaut=None),
                   **{cle: entete.texte(cle) for cle in ("version", "empreinte_modele", "pretraitement",
                                                         "configuration")},
                   "dimension": entete.nombre("dimension", 1, 10**6, facultatif=True, entier=True)}
    entete.fin()
    scores = Scores(description, {}, {}, {}, {}, None)
    for ligne in lignes:
        genre = ligne.objet["type"]
        if genre == "paire":
            a, b = ligne.identifiant("a"), ligne.identifiant("b")
            cle = tuple(sorted((a, b)))
            if a == b or cle in scores.paires or "score" not in ligne.objet:
                raise ligne.erreur("paire invalide, en double ou sans champ « score »")
            scores.paires[cle] = (ligne, ligne.nombre("score", -1, 1, facultatif=True))
        elif genre == "requete":
            cle = (ligne.identifiant("zone"), ligne.nombre("taille_galerie", 1, 10**9, entier=True))
            candidats = []
            for candidat in ligne.liste("candidats"):
                if not isinstance(candidat, dict) or candidat.keys() != {"personne", "score"}:
                    raise ligne.erreur("candidat invalide")
                interne = _Ligne(role, ligne.numero, candidat)
                candidats.append((interne.identifiant("personne"), interne.nombre("score", -1, 1)))
            if (cle in scores.requetes or len(candidats) > cle[1] or len({p for p, _ in candidats}) != len(candidats)
                    or any(x[1] < y[1] for x, y in zip(candidats, candidats[1:], strict=False))):
                raise ligne.erreur("requête en double ou candidats non classés, répétés ou trop nombreux")
            scores.requetes[cle] = (ligne, ligne.booleen("presente", defaut=None), candidats)
        elif genre == "detection":
            photo = ligne.identifiant("photo")
            if photo in scores.detections:
                raise ligne.erreur("photographie en double")
            scores.detections[photo] = (ligne, [ligne.cadre(cadre) for cadre in ligne.liste("cadres")])
        elif genre == "groupes":
            ordre = ligne.identifiant("ordre")
            groupes = ligne.liste("groupes")
            if ordre in scores.groupes or any(
                    not isinstance(g, list) or any(not isinstance(z, str) for z in g) for g in groupes):
                raise ligne.erreur("groupes invalides ou ordre en double")
            scores.groupes[ordre] = (ligne, groupes)
        elif genre == "cout":
            if scores.cout is not None:
                raise ligne.erreur("coût en double")
            scores.cout = {"cpu": ligne.texte("cpu"), "resolution": ligne.texte("resolution"),
                           "gpu": ligne.booleen("gpu"),
                           **{cle: ligne.nombre(cle, 0, 10**15, facultatif=True) for cle in COUTS}}
        else:
            raise ligne.erreur("type de ligne inconnu")
        ligne.fin()
    return scores


def _tranches(a: Zone, b: Zone) -> list[str]:
    if a.age_incertain or b.age_incertain:
        return ["date_incertaine"]
    if a.age is None or b.age is None:
        return ["inconnu"]
    noms = [tranche_age(abs(a.age - b.age))]
    if min(a.age, b.age) <= AGE_ENFANCE_MAX and max(a.age, b.age) >= AGE_ADULTE_MIN:
        noms.append("enfance_adulte")
    return noms


def _paires_par_lot(corpus: Corpus, scores: Scores) -> tuple[dict[str, list], int]:
    """Classe les paires par lot après contrôle des fuites entre lots et prises de vue."""
    lots: dict[str, list[tuple[Zone, Zone, float | None]]] = {lot: [] for lot in LOTS}
    ecartees = 0
    for (a, b), (ligne, score) in sorted(scores.paires.items()):
        za, zb = corpus.zones.get(a), corpus.zones.get(b)
        if za is None or zb is None:
            raise ligne.erreur("zone absente des annotations")
        if za.capture == zb.capture:
            raise ligne.erreur("paire au sein d'une même prise de vue, séance ou copie")
        if corpus.lot(za) != corpus.lot(zb):
            raise ligne.erreur("paire à cheval sur deux lots")
        if za.incertain or zb.incertain:
            ecartees += 1
        elif za.personne is None or zb.personne is None:
            raise ligne.erreur("paire sur une zone sans identité annotée")
        else:
            lots[corpus.lot(za)].append((za, zb, score))
    return lots, ecartees


def _requetes_par_lot(corpus: Corpus, scores: Scores) -> dict[str, dict[int, list[tuple[Requete, bool]]]]:
    """Convertit les requêtes en rangs anonymes après contrôle des rôles et des lots."""
    lots: dict[str, dict[int, list[tuple[Requete, bool]]]] = {lot: defaultdict(list) for lot in LOTS}
    for (identifiant, taille), (ligne, presente, candidats) in sorted(scores.requetes.items()):
        zone = corpus.zones.get(identifiant)
        if zone is None or zone.role != "requete":
            raise ligne.erreur("zone absente des annotations ou sans rôle de requête")
        lot = corpus.lot(zone)
        noms = [personne for personne, _ in candidats]
        if any(corpus.lots.get(corpus.personnes.get(nom, "")) != lot for nom in noms):
            raise ligne.erreur("candidat inconnu ou issu d'un autre lot")
        rang = None
        if zone.incertain:
            presente = False
        elif zone.personne is None:
            raise ligne.erreur("requête sur une zone sans identité annotée")
        elif zone.personne in noms:
            rang = noms.index(zone.personne) + 1
            if not presente:
                raise ligne.erreur("identité déclarée absente mais présente parmi les candidats")
        requete = Requete(tuple(score for _, score in candidats), presente, rang, corpus.unite(zone))
        lots[lot][taille].append((requete, zone.incertain))
    return lots


def _mesures_paires(corpus: Corpus, paires: list, seuil: float, mesure: Callable) -> tuple[dict, dict, dict]:
    fmr: dict[str, list[Observation]] = {cle: [] for cle in CELLULES_FMR}
    fnmr: dict[str, list[Observation]] = {cle: [] for cle in TRANCHES_ECART}
    echecs: list[Observation] = []
    for a, b, score in paires:
        unites = (corpus.unite(a), corpus.unite(b))
        accepte = score is not None and score >= seuil
        echecs.append((unites, score is None))
        relation = corpus.relation(a, b)
        tranches = _tranches(a, b)
        if relation == "meme":
            for cle in ("toutes", *tranches):
                fnmr[cle].append((unites, not accepte))
        else:
            fmr["imposteurs"].append((unites, accepte))
            fmr[relation].append((unites, accepte))
            if relation == "parent_enfant" and tranches[0] == "0-9":
                fmr["parent_enfant_age_comparable"].append((unites, accepte))
    cellules = {"fmr": {cle: mesure(obs) for cle, obs in fmr.items()},
                "fnmr": {cle: mesure(obs) for cle, obs in fnmr.items()},
                "echecs_de_bout_en_bout_paires": mesure(echecs)}
    return cellules, fmr, fnmr


def _mesures_recherche(requetes: list[tuple[Requete, bool]], seuil: float | None, marge: float | None,
                       mesure: Callable) -> tuple[dict, list[Observation]]:
    certaines = [requete for requete, incertaine in requetes if not incertaine]
    incertaines = [requete for requete, incertaine in requetes if incertaine]
    presentes = [requete for requete in certaines if requete.presente]
    absentes = [requete for requete in certaines if not requete.presente]

    def observer(population: list[Requete], evenement: Callable[[Requete], bool]) -> list[Observation]:
        return [((requete.unite,), evenement(requete)) for requete in population]

    rang_1 = observer(presentes, lambda r: r.rang == 1)
    cellules = {"rang_1": mesure(rang_1),
                "rang_5": mesure(observer(presentes, lambda r: r.rang is not None and r.rang <= 5)),
                "echecs_de_bout_en_bout": mesure(observer(certaines, lambda r: not r.scores))}
    if seuil is not None and marge is not None:
        def proposee(requete: Requete) -> bool:
            return suggestion(requete, seuil, marge)

        cellules |= {
            "suggestion_correcte": mesure(observer(presentes, lambda r: proposee(r) and r.rang == 1)),
            "suggestions_erronees_presentes": mesure(observer(presentes, lambda r: proposee(r) and r.rang != 1)),
            "suggestions_erronees_absentes": mesure(observer(absentes, proposee)),
            "abstentions": mesure(observer(certaines, lambda r: not proposee(r))),
            "suggestions_sur_incertaines": mesure(observer(incertaines, proposee))}
    return cellules, rang_1


def _mesures_detection(corpus: Corpus, scores: Scores, mesure: Callable) -> dict | None:
    rappel: dict[str, list[Observation]] = defaultdict(list)
    precision: list[Observation] = []
    for photo, (ligne, cadres) in sorted(scores.detections.items()):
        zones = [corpus.zones[z] for z in corpus.photos.get(photo, [])]
        if not zones:
            raise ligne.erreur("photographie absente des annotations")
        if corpus.lot(zones[0]) != "test":
            continue
        if any(zone.cadre is None for zone in zones):
            raise ligne.erreur("cadre de vérité absent pour une zone de cette photographie")
        unites = (corpus.unite(zones[0]),)
        associations = associer_zones([zone.cadre for zone in zones], cadres)
        for zone, association in zip(zones, associations, strict=True):
            rappel["toutes"].append((unites, association is not None))
            for axe in AXES:
                if getattr(zone, axe):
                    rappel[f"{axe}.{getattr(zone, axe)}"].append((unites, association is not None))
        trouvees = {association for association in associations if association is not None}
        precision.extend((unites, indice in trouvees) for indice in range(len(cadres)))
    if not rappel:
        return None
    return {"seuil_iou": 0.5, "precision": mesure(precision),
            "rappel": {cle: mesure(obs) for cle, obs in sorted(rappel.items())}}


def _mesures_regroupement(corpus: Corpus, scores: Scores) -> dict | None:
    if not scores.groupes:
        return None
    verite = {identifiant: zone.personne for identifiant, zone in corpus.zones.items()
              if corpus.lot(zone) == "test" and not zone.incertain and zone.personne is not None}
    resultats = []
    for _, (ligne, groupes) in sorted(scores.groupes.items()):
        try:
            resultats.append(regroupement(verite, groupes))
        except ValueError:
            raise ligne.erreur("groupes invalides, ou zone incertaine, non identifiée ou hors du lot de test") from None
    premier = resultats[0]
    stabilite = stabilite_regroupement([groupes for _, (_, groupes) in sorted(scores.groupes.items())])
    return {"precision": {"numerateur": premier["paires_correctes"], "denominateur": premier["paires_predites"],
                          "taux": premier["precision"]},
            "rappel": {"numerateur": premier["paires_correctes"], "denominateur": premier["paires_attendues"],
                       "taux": premier["rappel"]},
            "groupes_mixtes": premier["groupes_mixtes"], "isoles": premier["isoles"],
            "fragmentation": premier["fragmentation"], "ordres": stabilite["ordres"],
            "stabilite_jaccard_minimale": stabilite["jaccard_minimal"]}


def _criteres(regle: Regle, test: dict) -> dict:
    criteres = {}
    for cle, plafond in regle.plafonds_fmr.items():
        critere = verdict((test.get("fmr") or {}).get(cle), regle, plafond=plafond)
        if (cle in regle.relations_facultatives and critere["verdict"] == NON_CONCLUANT
                and critere["motifs"] != ["intervalle_chevauche_la_limite"]):
            critere["verdict"] = NON_EVALUE
        criteres[f"fmr.{cle}"] = critere
    for cle, plafond in regle.plafonds_fnmr.items():
        criteres[f"fnmr.{cle}"] = verdict((test.get("fnmr") or {}).get(cle), regle, plafond=plafond)
    reference = test["recherche"].get(str(regle.taille_galerie_reference), {})
    criteres["recherche.suggestions_erronees_absentes"] = verdict(
        reference.get("suggestions_erronees_absentes"), regle, plafond=regle.plafond_suggestions_erronees)
    for cle, plancher in regle.rappels_minimaux.items():
        criteres[f"recherche.{cle}"] = verdict(reference.get(cle), regle, plancher=plancher)
    cout = test.get("cout") or {}
    for cle, limite in regle.budget.items():
        if cle == BUDGETS[2]:
            critere = verdict_budget(cout.get("debit_photos_par_seconde"), minimum=limite)
        else:
            critere = verdict_budget(cout.get(cle), maximum=limite)
        if cout.get("gpu"):
            critere |= {"verdict": NON_CONCLUANT, "motifs": ["mesure_avec_gpu"]}
        criteres[f"budget.{cle}"] = critere
    return criteres


def evaluer_moteur(corpus: Corpus, regle: Regle, scores: Scores) -> tuple[dict, dict[str, list[Observation]]]:
    """Étalonne sur le lot de calibration, mesure sur le lot de test et applique la règle."""
    def mesure(observations: list[Observation]) -> dict:
        return mesurer(observations, repetitions=regle.repetitions, graine=regle.graine_bootstrap)

    paires, ecartees = _paires_par_lot(corpus, scores)
    requetes = _requetes_par_lot(corpus, scores)
    imposteurs = [(a, b, score) for a, b, score in paires["etalonnage"] if corpus.relation(a, b) != "meme" and (
        regle.population_etalonnage == "imposteurs" or corpus.relation(a, b) == "sans_lien")]
    etalonnage: dict = {"population": regle.population_etalonnage,
                        "familles": len({corpus.unite(z) for a, b, _ in imposteurs for z in (a, b)})}
    seuil = marge = None
    try:
        etalonnage["seuil"] = etalonner_seuil([score for _, _, score in imposteurs], regle.fmr_cible)
        seuil = etalonnage["seuil"]["seuil"]
    except ValueError as erreur:
        etalonnage["seuil"] = {"erreur": str(erreur)}
    if seuil is not None and regle.marge_fixe is not None:
        marge = regle.marge_fixe
        etalonnage["marge"] = {"marge": marge, "mode": "fixe"}
    elif seuil is not None:
        calibration = [r for r, incertaine in requetes["etalonnage"].get(regle.taille_galerie_reference, [])
                       if not incertaine]
        try:
            etalonnage["marge"] = {**etalonner_marge(calibration, seuil, regle.suggestions_erronees_cible),
                                   "mode": "etalonnee"}
            marge = etalonnage["marge"]["marge"]
        except ValueError as erreur:
            etalonnage["marge"] = {"erreur": str(erreur)}
    test: dict = {"paires_incertaines_ecartees": ecartees, "recherche": {}}
    observations: dict[str, list[Observation]] = {}
    if seuil is not None and paires["test"]:
        cellules, fmr, fnmr = _mesures_paires(corpus, paires["test"], seuil, mesure)
        test |= cellules
        observations |= {"fmr.imposteurs": fmr["imposteurs"], "fnmr.toutes": fnmr["toutes"]}
    for taille, lot in sorted(requetes["test"].items()):
        test["recherche"][str(taille)], rang_1 = _mesures_recherche(lot, seuil, marge, mesure)
        if taille == regle.taille_galerie_reference:
            observations["recherche.rang_1"] = rang_1
    test["detection"] = _mesures_detection(corpus, scores, mesure)
    test["regroupement"] = _mesures_regroupement(corpus, scores)
    test["cout"] = scores.cout
    criteres = _criteres(regle, test)
    etat = verdict_global(c["verdict"] for c in criteres.values() if c["verdict"] != NON_EVALUE)
    section = {"description": scores.description, "etalonnage": etalonnage, "test": test, "criteres": criteres,
               "verdict": etat,
               "decision": ("limites_respectees_decision_humaine_requise" if etat == RESPECTE
                            else "conserver_mode_experimental_ou_marquage_manuel")}
    return section, observations


def _protocole_constant(moteurs: dict[str, Scores]) -> None:
    for attribut in ("paires", "requetes", "detections"):
        cles = [set(getattr(scores, attribut)) for scores in moteurs.values() if getattr(scores, attribut)]
        if any(ensemble != cles[0] for ensemble in cles[1:]):
            raise ErreurEntree(f"scores : protocole non constant, les moteurs ne couvrent pas les mêmes {attribut}")


def _comparaisons(regle: Regle, sections: dict[str, dict], observations: dict[str, dict]) -> list[dict]:
    comparaisons = []
    for nom, section in sorted(sections.items()):
        if section["description"]["temoin"]:
            continue
        for autre, reference in sorted(sections.items()):
            if autre == nom or (not reference["description"]["temoin"] and autre < nom):
                continue
            ecarts = {}
            for cle in sorted(observations[nom].keys() & observations[autre].keys()):
                try:
                    ecarts[cle] = difference_appariee(observations[nom][cle], observations[autre][cle],
                                                      repetitions=regle.repetitions, graine=regle.graine_bootstrap)
                except ValueError:
                    raise ErreurEntree("scores : protocole non constant entre deux moteurs") from None
            comparaisons.append({"moteur": nom, "reference": autre, "ecarts_de_taux": ecarts})
    return comparaisons


def _classe_age(zone: Zone) -> str:
    if zone.age is None:
        return "inconnu"
    for borne, nom in ((12, "0-12"), (17, "13-17"), (39, "18-39"), (59, "40-59")):
        if zone.age <= borne:
            return nom
    return "60+"


def decrire_corpus(corpus: Corpus, regle: Regle) -> dict:
    """Effectifs par lot, sans identifiant ; les petits effectifs sont remplacés par une borne."""
    def compte(valeur: int) -> int | str:
        return masquer_effectif(valeur, regle.cellule_minimale)

    description = {}
    for lot in LOTS:
        zones = [zone for zone in corpus.zones.values() if corpus.lot(zone) == lot]
        par_famille = Counter(zone.famille for zone in zones)
        description[lot] = {
            "familles": len(par_famille), "unites_familiales": len({corpus.unite(z) for z in zones}),
            "personnes": compte(len({zone.personne for zone in zones if zone.personne})),
            "zones": compte(len(zones)), "photographies": compte(len({zone.photo for zone in zones})),
            "prises_de_vue": compte(len({zone.capture for zone in zones})),
            "zones_incertaines": compte(sum(zone.incertain for zone in zones)),
            "zones_sans_identite": compte(sum(zone.personne is None for zone in zones)),
            "mediane_zones_par_famille": statistics.median(par_famille.values()) if par_famille else None,
            "zones_par_classe_age": {cle: compte(n) for cle, n in sorted(Counter(map(_classe_age, zones)).items())},
            **{f"zones_par_{axe}": {cle: compte(n) for cle, n in sorted(
                Counter(getattr(zone, axe) or "non_renseigne" for zone in zones).items())} for axe in AXES}}
    return description


def _lacunes(valeur: object, minimum: int, chemin: str = "") -> list[str]:
    if not isinstance(valeur, dict):
        return []
    if type(valeur.get("denominateur")) is int:
        return [chemin] if valeur["denominateur"] < minimum else []
    return [lacune for cle, element in valeur.items()
            for lacune in _lacunes(element, minimum, f"{chemin}.{cle}" if chemin else cle)]


def _versions() -> dict:
    try:
        paquet = metadata.version("genealogiste-mcp")
    except metadata.PackageNotFoundError:
        paquet = None
    return {"python": platform.python_version(), "genealogiste_mcp": paquet}


def evaluer(regle: Regle, annotations: bytes, scores: list[bytes]) -> dict:
    """Construit le rapport agrégé, cellules de petit effectif masquées."""
    corpus = charger_corpus(annotations, "annotations", regle)
    moteurs: dict[str, Scores] = {}
    empreintes = {}
    for indice, octets in enumerate(scores, 1):
        charge = charger_scores(octets, f"scores n° {indice}")
        nom = charge.description["moteur"]
        if nom in moteurs:
            raise ErreurEntree(f"scores n° {indice} : nom de moteur déjà utilisé")
        moteurs[nom] = charge
        empreintes[nom] = empreinte_sha256(octets)
    _protocole_constant(moteurs)
    sections, observations = {}, {}
    for nom, charge in sorted(moteurs.items()):
        sections[nom], observations[nom] = evaluer_moteur(corpus, regle, charge)
    lacunes = sorted({lacune for section in sections.values()
                      for lacune in _lacunes(section["test"], regle.denominateur_minimum)})
    rapport = {
        "format": FORMAT_RAPPORT, "avertissement": AVERTISSEMENT,
        "reproductibilite": {
            "graine_bootstrap": regle.graine_bootstrap, "repetitions": regle.repetitions,
            "graine_repartition": regle.graine_repartition, "intervalles": INTERVALLES, "versions": _versions(),
            "empreintes_sha256": {"regle": regle.empreinte, "annotations": empreinte_sha256(annotations),
                                  "scores": empreintes}},
        "regle": regle.contenu, "corpus": decrire_corpus(corpus, regle), "moteurs": sections,
        "comparaisons": _comparaisons(regle, sections, observations),
        "lacunes_effectif_inferieur_au_denominateur_minimum": lacunes}
    return masquer_petites_cellules(rapport, regle.cellule_minimale)


def mesurer_accord(regle: Regle, premier: bytes, second: bytes) -> dict:
    """Accord de deux lecteurs indépendants sur les zones (IoU ≥ 0,5) puis sur les identités."""
    a = charger_corpus(premier, "annotations du premier lecteur")
    b = charger_corpus(second, "annotations du second lecteur")
    zonage: list[Observation] = []
    identites: list[Observation] = []
    etiquettes_a, etiquettes_b = [], []

    def etiquette(zone: Zone) -> tuple:
        return ("incertain",) if zone.incertain else ("personne", zone.personne)

    for photo in sorted(a.photos.keys() | b.photos.keys()):
        zones_a = [a.zones[z] for z in a.photos.get(photo, [])]
        zones_b = [b.zones[z] for z in b.photos.get(photo, [])]
        if any(zone.cadre is None for zone in (*zones_a, *zones_b)):
            raise ErreurEntree("annotations des lecteurs : chaque zone doit porter un cadre")
        associations = associer_zones([z.cadre for z in zones_a], [z.cadre for z in zones_b])
        for zone, association in zip(zones_a, associations, strict=True):
            zonage.append(((a.unite(zone),), association is not None))
            if association is not None:
                autre = zones_b[association]
                etiquettes_a.append(etiquette(zone))
                etiquettes_b.append(etiquette(autre))
                identites.append(((a.unite(zone),), etiquette(zone) == etiquette(autre)))
        communes = {association for association in associations if association is not None}
        zonage.extend(((b.unite(zone),), False) for indice, zone in enumerate(zones_b) if indice not in communes)
    mesures = {"zones": mesurer(zonage, repetitions=regle.repetitions, graine=regle.graine_bootstrap),
               "identites": mesurer(identites, repetitions=regle.repetitions, graine=regle.graine_bootstrap)}
    criteres = {"zones": verdict(mesures["zones"], regle, plancher=regle.accord_zones_minimal),
                "identites": verdict(mesures["identites"], regle, plancher=regle.accord_identites_minimal)}
    rapport = {
        "format": FORMAT_ACCORD, "avertissement": AVERTISSEMENT, "seuil_iou": 0.5, "accord": mesures,
        "kappa_identites": accord_annotateurs(etiquettes_a, etiquettes_b), "criteres": criteres,
        "verdict": verdict_global(c["verdict"] for c in criteres.values()),
        "reproductibilite": {
            "graine_bootstrap": regle.graine_bootstrap, "repetitions": regle.repetitions,
            "intervalles": INTERVALLES, "versions": _versions(),
            "empreintes_sha256": {"regle": regle.empreinte, "premier_lecteur": empreinte_sha256(premier),
                                  "second_lecteur": empreinte_sha256(second)}}}
    return masquer_petites_cellules(rapport, regle.cellule_minimale)


def _regle(arguments: argparse.Namespace) -> Regle:
    try:
        regle = lire_regle(_lire(arguments.regle, "règle", prive=False))
    except ErreurEntree:
        raise
    except ValueError as erreur:
        raise ErreurEntree(str(erreur)) from None
    attendue = getattr(arguments, "empreinte_regle", None)
    if attendue is not None and attendue.lower() != regle.empreinte:
        raise ErreurEntree("règle : empreinte différente de celle relevée au pré-enregistrement")
    return regle


def _empreinte(arguments: argparse.Namespace, config: Config) -> None:
    print(_regle(arguments).empreinte)


def _repartir(arguments: argparse.Namespace, config: Config) -> None:
    regle = _regle(arguments)
    controler_sortie(config, arguments.sortie)
    annotations = lire_prive(config, arguments.annotations, "annotations")
    corpus = charger_corpus(annotations, "annotations", regle)
    ecrire_prive(arguments.sortie, {
        "format": FORMAT_REPARTITION, "lots": corpus.lots, "unites_familiales": corpus.unites,
        "empreintes_sha256": {"regle": regle.empreinte, "annotations": empreinte_sha256(annotations)}})
    for lot, effectif in sorted(Counter(corpus.lots.values()).items()):
        print(f"{lot} : {masquer_effectif(effectif, regle.cellule_minimale)} famille(s)")
    print("Répartition privée écrite ; elle contient des identifiants de familles et ne doit pas être diffusée.")


def _accord(arguments: argparse.Namespace, config: Config) -> None:
    regle = _regle(arguments)
    controler_sortie(config, arguments.sortie)
    rapport = mesurer_accord(regle, lire_prive(config, arguments.premier, "annotations du premier lecteur"),
                             lire_prive(config, arguments.second, "annotations du second lecteur"))
    ecrire_prive(arguments.sortie, rapport)
    print(f"Accord entre lecteurs : {rapport['verdict']}. Rapport agrégé écrit.")


def _evaluer(arguments: argparse.Namespace, config: Config) -> None:
    regle = _regle(arguments)
    controler_sortie(config, arguments.sortie)
    annotations = lire_prive(config, arguments.annotations, "annotations")
    scores = [lire_prive(config, chemin, f"scores n° {indice}")
              for indice, chemin in enumerate(arguments.scores, 1)]
    rapport = evaluer(regle, annotations, scores)
    ecrire_prive(arguments.sortie, rapport)
    for nom, section in rapport["moteurs"].items():
        etats = Counter(critere["verdict"] for critere in section["criteres"].values())
        detail = ", ".join(f"{effectif} {etat}" for etat, effectif in sorted(etats.items()))
        print(f"{nom} : {section['verdict']} ({detail})")
    print("Rapport agrégé écrit. Aucune mesure ne vaut preuve d'identité.")


def main(argv: list[str] | None = None) -> None:
    """Point d'entrée : `empreinte`, `repartir`, `accord` ou `evaluer`."""
    analyseur = argparse.ArgumentParser(
        prog="genealogiste-visages-evaluer",
        description="Évaluation locale, hors ligne, des rapprochements de visages sur un corpus privé autorisé.")
    commandes = analyseur.add_subparsers(dest="commande", required=True)

    def commande(nom: str, aide: str, action: Callable) -> argparse.ArgumentParser:
        sous = commandes.add_parser(nom, help=aide, description=aide)
        sous.set_defaults(action=action)
        sous.add_argument("--regle", type=Path, required=True, help="règle de décision pré-enregistrée (JSON)")
        return sous

    commande("empreinte", "Valide la règle et affiche son empreinte SHA-256 à consigner avant le test.", _empreinte)
    sous = commande("repartir", "Répartit les familles entières en développement, étalonnage et test.", _repartir)
    sous.add_argument("--annotations", type=Path, required=True, help="annotations arbitrées (JSONL privé)")
    sous.add_argument("--sortie", type=Path, required=True, help="fichier privé à créer, hors dépôt")
    sous = commande("accord", "Mesure l'accord de deux lecteurs indépendants.", _accord)
    sous.add_argument("--premier", type=Path, required=True, help="annotations du premier lecteur (JSONL privé)")
    sous.add_argument("--second", type=Path, required=True, help="annotations du second lecteur (JSONL privé)")
    sous.add_argument("--sortie", type=Path, required=True, help="rapport agrégé à créer, hors dépôt")
    sous = commande("evaluer", "Applique la règle au lot de test et écrit le rapport agrégé.", _evaluer)
    sous.add_argument("--empreinte-regle", required=True, help="empreinte consignée au pré-enregistrement")
    sous.add_argument("--annotations", type=Path, required=True, help="annotations arbitrées (JSONL privé)")
    sous.add_argument("--scores", type=Path, required=True, action="append",
                      help="scores d'un moteur ou d'un témoin (JSONL privé), option répétable")
    sous.add_argument("--sortie", type=Path, required=True, help="rapport agrégé à créer, hors dépôt")
    arguments = analyseur.parse_args(argv)
    try:
        arguments.action(arguments, load_config())
    except ErreurEntree as erreur:
        raise SystemExit(f"Erreur : {erreur}") from None


if __name__ == "__main__":
    main()
