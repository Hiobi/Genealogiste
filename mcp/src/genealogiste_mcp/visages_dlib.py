"""Adaptateur local dlib HOG, cinq repères et ResNet 128 dimensions."""

from __future__ import annotations

from pathlib import Path

from .visages import (
    DLIB_REPERES_AUTORISE,
    DLIB_RESEAU_AUTORISE,
    Espace,
    Photo,
    Region,
    Vecteur,
    verifier_cadre,
    verifier_modele,
)


class DlibResnet:
    """Les scores de comparaison sont des cosinus expérimentaux à étalonner."""

    def __init__(self, reperes: Path, sha_reperes: str, reseau: Path, sha_reseau: str):
        if (sha_reperes, sha_reseau) != (DLIB_REPERES_AUTORISE, DLIB_RESEAU_AUTORISE):
            raise ValueError("Modèle non autorisé par le manifeste local")
        verifier_modele(reperes, sha_reperes)
        verifier_modele(reseau, sha_reseau)
        try:
            import dlib
            import numpy as np
        except ImportError as exc:
            raise RuntimeError("dlib et NumPy sont nécessaires à cet adaptateur facultatif") from exc
        self._dlib = dlib
        self._np = np
        self._detecteur = dlib.get_frontal_face_detector()
        self._repere = dlib.shape_predictor(str(reperes))
        self._reseau = dlib.face_recognition_model_v1(str(reseau))
        self._espace = Espace("dlib-resnet", dlib.__version__, sha_reseau,
                              f"exif-rgb-hog-5points:{sha_reperes}", 128)

    @property
    def espace(self) -> Espace:
        return self._espace

    def _image(self, photo: Photo):
        return self._np.asarray(photo.image)

    def detecter(self, photo: Photo) -> list[Region]:
        image = self._image(photo)
        resultat = []
        for rectangle in self._detecteur(image, 0):
            gauche, haut = max(0, rectangle.left()), max(0, rectangle.top())
            droite, bas = min(photo.image.width, rectangle.right() + 1), min(photo.image.height, rectangle.bottom() + 1)
            if droite <= gauche or bas <= haut:
                continue
            repere = self._repere(image, rectangle)
            points = tuple(float(v) for i in range(5) for v in (repere.part(i).x, repere.part(i).y))
            resultat.append(Region(float(gauche), float(haut), float(droite - gauche), float(bas - haut), points, None))
        return resultat

    def extraire_cadre(self, photo: Photo, cadre: tuple[int, int, int, int]) -> Vecteur | None:
        """Le prédicteur de repères s'applique à tout rectangle : un cadre tracé à la main suffit."""
        x, y, largeur, hauteur = verifier_cadre(photo, cadre)
        return self.extraire_region(photo, Region(float(x), float(y), float(largeur), float(hauteur), (0.0,) * 10, None))

    def extraire_region(self, photo: Photo, region: Region) -> Vecteur:
        largeur, hauteur = photo.image.size
        if (region.x < 0 or region.y < 0 or region.x + region.largeur > largeur
                or region.y + region.hauteur > hauteur):
            raise ValueError("Région hors de la photographie")
        rectangle = self._dlib.rectangle(int(region.x), int(region.y), int(region.x + region.largeur - 1),
                                         int(region.y + region.hauteur - 1))
        image = self._image(photo)
        repere = self._repere(image, rectangle)
        valeurs = self._reseau.compute_face_descriptor(image, repere, 0)
        return Vecteur(self.espace, tuple(map(float, valeurs)))
