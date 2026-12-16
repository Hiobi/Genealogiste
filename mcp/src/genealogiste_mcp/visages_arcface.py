"""Adaptateur local YuNet (détection, cinq repères) et ArcFace ResNet-50 sous ONNX Runtime, 512 dimensions."""

from __future__ import annotations

import math
from pathlib import Path

from .visages import (
    ARCFACE_AUTORISE,
    YUNET_AUTORISE,
    DetectionYuNet,
    Espace,
    Photo,
    Region,
    Vecteur,
    verifier_modele,
)

COTE = 112
# Position des cinq repères (œil gauche et œil droit dans l'image, nez, coins de la bouche) dans le visage aligné
# de 112 × 112 points attendu par les modèles ArcFace.
GABARIT = ((38.2946, 51.6963), (73.5318, 51.5014), (56.0252, 71.7366), (41.5493, 92.3655), (70.7299, 92.2041))


def similitude(np, reperes, gabarit=GABARIT):
    """Similitude (rotation, échelle uniforme, translation) au sens des moindres carrés, matrice 2 × 3."""
    source = np.asarray(reperes, dtype=np.float64).reshape(5, 2)
    cible = np.asarray(gabarit, dtype=np.float64)
    centre_source, centre_cible = source.mean(axis=0), cible.mean(axis=0)
    source, cible = source - centre_source, cible - centre_cible
    variance = float((source ** 2).sum()) / 5
    if not math.isfinite(variance) or variance < 1e-6:
        raise ValueError("Repères du visage inexploitables pour l'alignement")
    u, valeurs, vt = np.linalg.svd(cible.T @ source / 5)
    signe = np.ones(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        signe[1] = -1
    rotation = u @ np.diag(signe) @ vt
    echelle = float((valeurs * signe).sum()) / variance
    translation = centre_cible - echelle * rotation @ centre_source
    return np.hstack([echelle * rotation, translation[:, None]])


class OnnxArcFace(DetectionYuNet):
    """Les scores de comparaison sont des cosinus expérimentaux à étalonner.

    Seuls les deux fichiers figurant au manifeste sont acceptés, sans téléchargement. Les poids ArcFace sont
    réservés à la recherche non commerciale : leur emploi relève de l'utilisateur.
    """

    def __init__(self, detection: Path, sha_detection: str, reconnaissance: Path,
                 sha_reconnaissance: str, *, seuil_detection: float = 0.9):
        if not math.isfinite(seuil_detection) or not 0 < seuil_detection <= 1:
            raise ValueError("Seuil de détection invalide")
        if (sha_detection, sha_reconnaissance) != (YUNET_AUTORISE, ARCFACE_AUTORISE):
            raise ValueError("Modèle non autorisé par le manifeste local")
        verifier_modele(detection, sha_detection)
        verifier_modele(reconnaissance, sha_reconnaissance)
        try:
            import cv2
            import numpy as np
            import onnxruntime
        except ImportError as exc:
            raise RuntimeError("OpenCV, NumPy et ONNX Runtime sont nécessaires à cet adaptateur facultatif") from exc
        self._cv2 = cv2
        self._np = np
        self._detecteur = cv2.FaceDetectorYN.create(str(detection), "", (320, 320), seuil_detection)
        self._session = onnxruntime.InferenceSession(str(reconnaissance), providers=["CPUExecutionProvider"])
        entrees, sorties = self._session.get_inputs(), self._session.get_outputs()
        if (len(entrees) != 1 or len(sorties) != 1 or list(entrees[0].shape[1:]) != [3, COTE, COTE]
                or sorties[0].shape[-1] != 512):
            raise ValueError("Modèle ArcFace de forme inattendue")
        self._entree = entrees[0].name
        self._espace = Espace("onnx-arcface", onnxruntime.__version__, sha_reconnaissance,
                              f"{self.PRETRAITEMENT}-5points-{COTE}:{sha_detection}", 512)

    @property
    def espace(self) -> Espace:
        return self._espace

    def extraire_region(self, photo: Photo, region: Region) -> Vecteur:
        largeur, hauteur = photo.image.size
        if region.confiance is None:
            raise ValueError("La région ne possède pas de repères YuNet")
        if (region.x < 0 or region.y < 0 or region.x + region.largeur > largeur
                or region.y + region.hauteur > hauteur):
            raise ValueError("Région hors de la photographie")
        np = self._np
        matrice = similitude(np, region.reperes)
        alignee = self._cv2.warpAffine(np.asarray(photo.image), matrice, (COTE, COTE), borderValue=0.0)
        entree = ((alignee.astype(np.float32) - 127.5) / 127.5).transpose(2, 0, 1)[None]
        resultat = self._session.run(None, {self._entree: entree})[0].reshape(-1)
        return Vecteur(self.espace, tuple(map(float, resultat)))
