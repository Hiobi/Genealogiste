"""Calculs locaux pour l'étude expérimentale des rapprochements de visages.

Ce module ne prend aucune décision d'identité.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from PIL import Image, ImageDraw, ImageOps

from .chemins import localiser

YUNET_AUTORISE = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
SFACE_AUTORISE = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
DLIB_REPERES_AUTORISE = "c4b1e9804792707d3a405c2c16a80a20269e6675021f64a41d30fffafbc41888"
DLIB_RESEAU_AUTORISE = "55533b28a95800a551ba546ba62fe69625c7e95a7061c338adffead08719da30"
# InsightFace « buffalo_l », fichier w600k_r50.onnx (ArcFace ResNet-50, WebFace600K) : poids réservés à la
# recherche non commerciale.
ARCFACE_AUTORISE = "4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43"


@dataclass(frozen=True)
class Espace:
    """Identité complète d'un espace de représentation et de son prétraitement."""

    moteur: str
    version: str
    empreinte_modele: str
    pretraitement: str
    dimension: int

    def __post_init__(self) -> None:
        if not all((self.moteur, self.version, self.empreinte_modele, self.pretraitement)) or self.dimension < 1:
            raise ValueError("Description incomplète de l'espace de représentation")


@dataclass(frozen=True)
class Vecteur:
    """Les valeurs sont exclues de la représentation pour ne jamais paraître dans un journal ou une erreur."""

    espace: Espace
    valeurs: tuple[float, ...] = field(repr=False)

    def __post_init__(self) -> None:
        if len(self.valeurs) != self.espace.dimension or not all(math.isfinite(x) for x in self.valeurs):
            raise ValueError("Vecteur invalide")
        if not any(self.valeurs):
            raise ValueError("Vecteur nul")


@runtime_checkable
class Extracteur(Protocol):
    """Contrat minimal d'un moteur local, à implémenter par chaque adaptateur."""

    @property
    def espace(self) -> Espace: ...

    def detecter(self, photo: Photo) -> list[Region]: ...

    def extraire_region(self, photo: Photo, region: Region) -> Vecteur: ...

    def extraire_cadre(self, photo: Photo, cadre: tuple[int, int, int, int]) -> Vecteur | None:
        """Vecteur d'un cadre tracé à la main, dans le même espace ; None si le moteur ne peut pas l'aligner."""
        ...


def similarite_cosinus(premier: Vecteur, second: Vecteur) -> float:
    """Retourne un score brut, jamais une probabilité d'identité."""
    if premier.espace != second.espace:
        raise ValueError("Espaces de représentation incompatibles, réindexation nécessaire")
    # La normalisation préalable évite les débordements pour les grandes valeurs.
    a = max(abs(x) for x in premier.valeurs)
    b = max(abs(x) for x in second.valeurs)
    u = [x / a for x in premier.valeurs]
    v = [x / b for x in second.valeurs]
    score = math.fsum(x * y for x, y in zip(u, v, strict=True)) / (math.hypot(*u) * math.hypot(*v))
    return max(-1.0, min(1.0, score))


@dataclass(frozen=True)
class Candidat:
    personne: str
    score: float


def comparer_galerie(requete: Vecteur, galerie: dict[str, list[Vecteur]]) -> list[Candidat]:
    """Classe les personnes selon le score moyen de leurs portraits validés.

    Chaque personne occupe une seule place, quel que soit le nombre de portraits.
    L'appelant est responsable de ne fournir que des références validées.
    """
    candidats = []
    for personne, portraits in galerie.items():
        if not personne or not portraits:
            raise ValueError("Personne ou galerie de référence vide")
        scores = [similarite_cosinus(requete, portrait) for portrait in portraits]
        candidats.append(Candidat(personne, math.fsum(scores) / len(scores)))
    return sorted(candidats, key=lambda candidat: (-candidat.score, candidat.personne))


def retenir_candidat(candidats: list[Candidat], seuil: float, marge: float) -> Candidat | None:
    """Propose le premier candidat si le seuil et la marge étalonnés sont atteints."""
    if not math.isfinite(seuil) or not -1 <= seuil <= 1 or not math.isfinite(marge) or not 0 <= marge <= 2:
        raise ValueError("Seuil ou marge invalide")
    if any(not math.isfinite(c.score) or not -1 <= c.score <= 1 for c in candidats):
        raise ValueError("Score invalide")
    if any(a.score < b.score for a, b in zip(candidats, candidats[1:], strict=False)):
        raise ValueError("Candidats non triés")
    if not candidats or candidats[0].score < seuil:
        return None
    if len(candidats) > 1 and candidats[0].score - candidats[1].score < marge:
        return None
    return candidats[0]


def contexte_chronologique(prise_de_vue: tuple[int, int] | None,
                          naissance: tuple[int, int] | None = None,
                          deces: tuple[int, int] | None = None) -> list[str]:
    """Signale des écarts entre intervalles, sans modifier les scores.

    Les années des intervalles sont inclusives. Une date inconnue ne pénalise pas
    le candidat. Une date de numérisation ne doit pas servir de date de prise de vue.
    """
    for intervalle in (prise_de_vue, naissance, deces):
        if intervalle is not None and (len(intervalle) != 2 or intervalle[0] > intervalle[1]):
            raise ValueError("Intervalle chronologique invalide")
    if prise_de_vue is None:
        return []
    alertes = []
    if naissance is not None and prise_de_vue[1] < naissance[0]:
        alertes.append("prise de vue antérieure à la naissance")
    if deces is not None and prise_de_vue[0] > deces[1]:
        alertes.append("prise de vue postérieure au décès, portrait post mortem possible")
    return alertes


def regrouper(vecteurs: dict[str, Vecteur], *, seuil: float, minimum: int,
              exclusions: set[frozenset[str]] | None = None,
              photos: dict[str, str] | None = None) -> tuple[list[list[str]], list[str]]:
    """Regroupement par densité sur similarités, avec conservation des isolés.

    Le seuil et le nombre minimal de voisins, visage lui-même compris, doivent
    provenir d'un étalonnage. Un groupe est une hypothèse à examiner.
    """
    if not math.isfinite(seuil) or not -1 <= seuil <= 1 or minimum < 2:
        raise ValueError("Paramètres de regroupement invalides")
    ids = sorted(vecteurs)
    if len(ids) > 2000:
        raise ValueError("Lot de regroupement trop volumineux")
    if any(not identifiant for identifiant in ids):
        raise ValueError("Identifiant vide")
    exclusions = set(exclusions or ())
    if any(len(paire) != 2 or not paire <= vecteurs.keys() for paire in exclusions):
        raise ValueError("Exclusion invalide")
    if photos is not None:
        if set(photos) != set(ids) or any(not photo for photo in photos.values()):
            raise ValueError("Photographies incomplètes")
        exclusions.update(frozenset((a, b)) for i, a in enumerate(ids) for b in ids[i + 1:]
                          if photos[a] == photos[b])
    voisins = {identifiant: {identifiant} for identifiant in ids}
    for i, gauche in enumerate(ids):
        for droite in ids[i + 1:]:
            if (frozenset((gauche, droite)) not in exclusions
                    and similarite_cosinus(vecteurs[gauche], vecteurs[droite]) >= seuil):
                voisins[gauche].add(droite)
                voisins[droite].add(gauche)
    noyaux = {identifiant for identifiant in ids if len(voisins[identifiant]) >= minimum}
    groupes: list[list[str]] = []
    affectes: set[str] = set()
    for identifiant in ids:
        if identifiant not in noyaux or identifiant in affectes:
            continue
        groupe: set[str] = set()
        a_visiter = [identifiant]
        while a_visiter:
            courant = a_visiter.pop()
            if courant in groupe:
                continue
            if any(frozenset((courant, membre)) in exclusions for membre in groupe):
                continue
            groupe.add(courant)
            if courant in noyaux:
                a_visiter.extend(sorted(voisins[courant] - groupe - affectes, reverse=True))
        if len(groupe) >= minimum:
            affectes.update(groupe)
            groupes.append(sorted(groupe))
    return groupes, sorted(set(ids) - affectes)


@dataclass(frozen=True)
class Photo:
    """Image décodée et orientée, sans modifier l'original."""

    image: Image.Image
    empreinte: str
    dimensions_originales: tuple[int, int]
    orientation_exif: int


def charger_photo(racines: list[Path], chemin: str, *, octets_max: int = 30_000_000,
                  pixels_max: int = 40_000_000) -> Photo:
    """Lit une image explicitement choisie dans les racines locales autorisées."""
    if not chemin or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", chemin):
        raise ValueError("Un fichier local est requis")
    if octets_max < 1 or pixels_max < 1:
        raise ValueError("Limites invalides")
    path = localiser(racines, chemin)
    try:
        with path.open("rb") as fichier:
            donnees = fichier.read(octets_max + 1)
    except OSError as exc:
        raise ValueError("Photographie absente ou illisible") from exc
    if len(donnees) > octets_max:
        raise ValueError("Photographie trop volumineuse")
    try:
        with Image.open(io.BytesIO(donnees)) as image:
            largeur, hauteur = image.size
            if largeur * hauteur > pixels_max:
                raise ValueError("Photographie trop grande")
            orientation = image.getexif().get(274, 1)
            corrigee = ImageOps.exif_transpose(image).convert("RGB")
            corrigee.load()
    except Image.DecompressionBombError as exc:
        raise ValueError("Photographie trop grande") from exc
    except (OSError, SyntaxError) as exc:
        raise ValueError("Photographie altérée ou de format non pris en charge") from exc
    return Photo(corrigee, hashlib.sha256(donnees).hexdigest(), (largeur, hauteur), orientation)


SIGNATURE_COTE = 16
# Écart maximal, sur 256 bits, entre deux signatures tenues pour la même image. Valeur usuelle des empreintes par
# gradients (10 % des bits), non étalonnée sur des photographies réelles.
ECART_QUASI_DOUBLON = 26


def signature_visuelle(image: Image.Image) -> int:
    """Signature grossière du contenu d'une image, stable d'un format ou d'une taille de fichier à l'autre.

    Niveaux de gris réduits à 17 × 16 points, un bit par comparaison de deux points voisins. Elle rapproche les
    copies réenregistrées ou redimensionnées, pas les recadrages ni les retouches marquées ; elle ne décrit aucun
    visage et ne sert qu'au contrôle des quasi-doublons."""
    reduite = image.convert("L").resize((SIGNATURE_COTE + 1, SIGNATURE_COTE), Image.Resampling.BOX)
    points = reduite.tobytes()
    signature = 0
    for ligne in range(SIGNATURE_COTE):
        debut = ligne * (SIGNATURE_COTE + 1)
        for colonne in range(SIGNATURE_COTE):
            signature = signature << 1 | (points[debut + colonne] > points[debut + colonne + 1])
    return signature


def quasi_doublon(premiere: int, seconde: int) -> bool:
    return (premiere ^ seconde).bit_count() <= ECART_QUASI_DOUBLON


def masquer_photo(photo: Photo, masques: list[tuple[int, int, int, int]]) -> Photo:
    """Masque les zones choisies sur une copie orientée, sans toucher à l'original."""
    image = photo.image.copy()
    dessin = ImageDraw.Draw(image)
    for masque in masques:
        if (len(masque) != 4 or any(type(v) is not int for v in masque)
                or masque[0] < 0 or masque[1] < 0 or masque[2] <= 0 or masque[3] <= 0
                or masque[0] + masque[2] > image.width or masque[1] + masque[3] > image.height):
            raise ValueError("Masque hors de la photographie")
        x, y, largeur, hauteur = masque
        dessin.rectangle((x, y, x + largeur - 1, y + hauteur - 1), fill="black")
    return Photo(image, photo.empreinte, photo.dimensions_originales, photo.orientation_exif)


def region_masquee(region: Region, masques: list[tuple[int, int, int, int]]) -> bool:
    return any(region.x < x + w and region.x + region.largeur > x and region.y < y + h and region.y + region.hauteur > y
               for x, y, w, h in masques)


def verifier_modele(chemin: Path, sha256: str) -> Path:
    """Exige un modèle fourni localement et son empreinte connue."""
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("Empreinte SHA-256 invalide")
    with chemin.open("rb") as fichier:
        digest = hashlib.file_digest(fichier, "sha256").hexdigest()
    if digest != sha256:
        raise ValueError("Empreinte du modèle incorrecte")
    return chemin


@dataclass(frozen=True)
class Region:
    """Rectangle et repères dans l'image après correction de l'orientation."""

    x: float
    y: float
    largeur: float
    hauteur: float
    reperes: tuple[float, ...]
    confiance: float | None

    def __post_init__(self) -> None:
        valeurs = (self.x, self.y, self.largeur, self.hauteur, *self.reperes)
        if (len(self.reperes) != 10 or not all(math.isfinite(x) for x in valeurs)
                or self.largeur <= 0 or self.hauteur <= 0
                or (self.confiance is not None and (not math.isfinite(self.confiance) or not 0 <= self.confiance <= 1))):
            raise ValueError("Région de visage invalide")


def identifiant_zone(empreinte_photo: str, cadre: tuple[int, int, int, int]) -> str:
    """Identifiant stable d'une région validée sur une photographie précise."""
    if not re.fullmatch(r"[a-f0-9]{64}", empreinte_photo):
        raise ValueError("Empreinte de photographie invalide")
    if (len(cadre) != 4 or any(type(v) is not int for v in cadre)
            or cadre[0] < 0 or cadre[1] < 0 or cadre[2] <= 0 or cadre[3] <= 0):
        raise ValueError("Cadre invalide")
    contenu = json.dumps([empreinte_photo, list(cadre)], separators=(",", ":")).encode()
    return hashlib.sha256(contenu).hexdigest()


def verifier_cadre(photo: Photo, cadre: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    """Cadre entier, en pixels de l'image orientée, entièrement dans la photographie."""
    if (len(cadre) != 4 or any(type(v) is not int for v in cadre) or cadre[0] < 0 or cadre[1] < 0
            or cadre[2] <= 0 or cadre[3] <= 0 or cadre[0] + cadre[2] > photo.image.width
            or cadre[1] + cadre[3] > photo.image.height):
        raise ValueError("Cadre hors de la photographie")
    return tuple(cadre)


def recouvrement(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    """Intersection sur union de deux rectangles (x, y, largeur, hauteur)."""
    largeur = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    hauteur = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if largeur <= 0 or hauteur <= 0:
        return 0.0
    commun = largeur * hauteur
    return commun / (a[2] * a[3] + b[2] * b[3] - commun)


RECOUVREMENT_CADRE = 0.3  # en deçà, le visage trouvé n'est pas celui que le relecteur a encadré


# YuNet ne voit plus un visage qui dépasse quelques centaines de points : un portrait serré numérisé en haute
# définition lui échappe. La détection est donc refaite sur des copies réduites à ces grands côtés.
COTES_DETECTION = (1280, 640, 320)
RECOUVREMENT_MEME_VISAGE = 0.3
INCLUSION_MEME_VISAGE = 0.6


def cotes_detection(largeur: int, hauteur: int) -> list[int]:
    """Grands côtés des copies réduites à analyser en plus de la photographie entière."""
    return [cote for cote in COTES_DETECTION if cote < max(largeur, hauteur)]


def fusionner_detections(regions: list[Region]) -> list[Region]:
    """Garde, pour chaque visage vu à plusieurs échelles, la détection la plus sûre ; ordre de confiance décroissante."""
    retenues: list[Region] = []
    for region in sorted(regions, key=lambda r: (-(r.confiance or 0.0), r.y, r.x)):
        cadre = (region.x, region.y, region.largeur, region.hauteur)
        for gardee in retenues:
            autre = (gardee.x, gardee.y, gardee.largeur, gardee.hauteur)
            commun_l = min(cadre[0] + cadre[2], autre[0] + autre[2]) - max(cadre[0], autre[0])
            commun_h = min(cadre[1] + cadre[3], autre[1] + autre[3]) - max(cadre[1], autre[1])
            inclusion = (max(0.0, commun_l) * max(0.0, commun_h)) / min(cadre[2] * cadre[3], autre[2] * autre[3])
            if recouvrement(cadre, autre) >= RECOUVREMENT_MEME_VISAGE or inclusion >= INCLUSION_MEME_VISAGE:
                break
        else:
            retenues.append(region)
    return retenues


class DetectionYuNet:
    """Détection YuNet commune aux adaptateurs qui alignent le visage sur ses cinq repères.

    La classe dérivée fournit `_cv2`, `_np`, `_detecteur` et `extraire_region`."""

    PRETRAITEMENT = "exif-rgb-yunet-echelles"

    def _image(self, photo: Photo):
        return self._cv2.cvtColor(self._np.asarray(photo.image), self._cv2.COLOR_RGB2BGR)

    def _detecter_a_l_echelle(self, image, taille: tuple[int, int], facteur: float, largeur: int,
                              hauteur: int) -> list[Region]:
        """Détections d'une copie réduite d'un facteur donné, ramenées aux coordonnées de la photographie."""
        self._detecteur.setInputSize(taille)
        _, visages = self._detecteur.detect(image)
        resultat = []
        for face in ([] if visages is None else visages):
            x, y, w, h = (float(v) / facteur for v in face[:4])
            if not all(math.isfinite(v) for v in (x, y, w, h)) or w <= 0 or h <= 0:
                raise ValueError("Détection de visage invalide")
            gauche, haut = max(0.0, x), max(0.0, y)
            droite, bas = min(float(largeur), x + w), min(float(hauteur), y + h)
            if droite <= gauche or bas <= haut:
                continue
            resultat.append(Region(gauche, haut, droite - gauche, bas - haut,
                                   tuple(float(v) / facteur for v in face[4:14]), float(face[14])))
        return resultat

    def detecter(self, photo: Photo) -> list[Region]:
        image = self._image(photo)
        largeur, hauteur = photo.image.size
        regions = self._detecter_a_l_echelle(image, (largeur, hauteur), 1.0, largeur, hauteur)
        for cote in cotes_detection(largeur, hauteur):
            facteur = cote / max(largeur, hauteur)
            taille = (max(1, round(largeur * facteur)), max(1, round(hauteur * facteur)))
            reduite = self._cv2.resize(image, taille, interpolation=self._cv2.INTER_AREA)
            regions += self._detecter_a_l_echelle(reduite, taille, facteur, largeur, hauteur)
        return fusionner_detections(regions)

    def extraire_cadre(self, photo: Photo, cadre: tuple[int, int, int, int]) -> Vecteur | None:
        """L'alignement exige les repères de YuNet : le détecteur est relancé autour du cadre tracé.

        Le voisinage agrandi (la moitié du cadre de chaque côté) donne au détecteur le contexte qui lui manquait
        sur la photographie entière. Sans visage recouvrant assez le cadre, aucun vecteur n'est produit.
        """
        x, y, largeur, hauteur = verifier_cadre(photo, cadre)
        gauche, haut = max(0, x - largeur // 2), max(0, y - hauteur // 2)
        droite = min(photo.image.width, x + largeur + largeur // 2)
        bas = min(photo.image.height, y + hauteur + hauteur // 2)
        voisinage = Photo(photo.image.crop((gauche, haut, droite, bas)), photo.empreinte,
                          photo.dimensions_originales, photo.orientation_exif)
        meilleure, meilleur = None, RECOUVREMENT_CADRE
        for region in self.detecter(voisinage):
            score = recouvrement((region.x + gauche, region.y + haut, region.largeur, region.hauteur), cadre)
            if score >= meilleur:
                meilleure, meilleur = region, score
        if meilleure is None:
            return None
        reperes = tuple(v + (gauche if i % 2 == 0 else haut) for i, v in enumerate(meilleure.reperes))
        return self.extraire_region(photo, Region(meilleure.x + gauche, meilleure.y + haut, meilleure.largeur,
                                                  meilleure.hauteur, reperes, meilleure.confiance))


class OpenCVSFace(DetectionYuNet):
    """Adaptateur optionnel YuNet/SFace, sans téléchargement de modèles.

    Seuls les deux fichiers figurant au manifeste sont acceptés. L'autorisation
    de traiter chaque photographie reste à la charge de l'appelant. Ce calcul
    en processus courant ne fournit pas à lui seul l'isolation réseau requise.
    """

    def __init__(self, detection: Path, sha_detection: str, reconnaissance: Path,
                 sha_reconnaissance: str, *, seuil_detection: float = 0.9):
        if not math.isfinite(seuil_detection) or not 0 < seuil_detection <= 1:
            raise ValueError("Seuil de détection invalide")
        if sha_detection != YUNET_AUTORISE or sha_reconnaissance != SFACE_AUTORISE:
            raise ValueError("Modèle non autorisé par le manifeste local")
        verifier_modele(detection, sha_detection)
        verifier_modele(reconnaissance, sha_reconnaissance)
        try:
            import cv2
            import numpy as np
        except ImportError as exc:
            raise RuntimeError("OpenCV et NumPy sont nécessaires à cet adaptateur facultatif") from exc
        self._cv2 = cv2
        self._np = np
        self._detecteur = cv2.FaceDetectorYN.create(str(detection), "", (320, 320), seuil_detection)
        self._reconnaisseur = cv2.FaceRecognizerSF.create(str(reconnaissance), "")
        self._espace = Espace("opencv-sface", cv2.__version__, sha_reconnaissance,
                              f"{self.PRETRAITEMENT}:{sha_detection}", 128)

    @property
    def espace(self) -> Espace:
        return self._espace

    def extraire_region(self, photo: Photo, region: Region) -> Vecteur:
        largeur, hauteur = photo.image.size
        if region.confiance is None:
            raise ValueError("La région ne possède pas de confiance YuNet")
        if (region.x < 0 or region.y < 0 or region.x + region.largeur > largeur
                or region.y + region.hauteur > hauteur):
            raise ValueError("Région hors de la photographie")
        face = self._np.asarray([region.x, region.y, region.largeur, region.hauteur,
                                 *region.reperes, region.confiance], dtype=self._np.float32)
        alignee = self._reconnaisseur.alignCrop(self._image(photo), face)
        resultat = self._reconnaisseur.feature(alignee).reshape(-1)
        return Vecteur(self.espace, tuple(map(float, resultat)))
