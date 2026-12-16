"""Détection à plusieurs échelles (#458) : YuNet manque les visages de plusieurs centaines de points.

Sans modèle ni image réelle : seuls le choix des échelles et la fusion des détections sont vérifiés ici. L'essai
du détecteur réel sur un portrait agrandi reste manuel.
"""

from genealogiste_mcp.visages import DetectionYuNet, Region, cotes_detection, fusionner_detections

REPERES = (0.0,) * 10


def region(x, y, largeur, hauteur, confiance):
    return Region(float(x), float(y), float(largeur), float(hauteur), REPERES, confiance)


def test_copies_reduites_seulement_pour_les_grandes_photographies():
    assert cotes_detection(300, 200) == []
    assert cotes_detection(800, 600) == [640, 320]
    assert cotes_detection(4000, 6000) == [1280, 640, 320]


def test_un_visage_vu_a_plusieurs_echelles_n_est_garde_qu_une_fois():
    fin, grossier = region(100, 100, 400, 500, 0.91), region(104, 96, 410, 505, 0.95)
    voisin = region(600, 110, 380, 480, 0.93)
    assert fusionner_detections([fin, voisin, grossier]) == [grossier, voisin]


def test_un_cadre_inclus_dans_un_visage_plus_sur_est_ecarte():
    visage, fragment = region(100, 100, 400, 500, 0.95), region(180, 250, 120, 140, 0.91)
    assert fusionner_detections([fragment, visage]) == [visage]
    assert fusionner_detections([region(100, 100, 50, 60, 0.92), region(160, 100, 50, 60, 0.91)]) == [
        region(100, 100, 50, 60, 0.92), region(160, 100, 50, 60, 0.91)]


class FauxYuNet(DetectionYuNet):
    """Détecteur qui ne « voit » un visage que s'il mesure moins de 300 points à l'échelle analysée."""

    def __init__(self):
        self.tailles = []
        self._detecteur = self

    def _image(self, photo):
        return photo

    def setInputSize(self, taille):  # noqa: N802 - nom imposé par OpenCV
        self.tailles.append(taille)


def test_detection_ramenee_aux_coordonnees_de_la_photographie(monkeypatch):
    """Le visage de 1 200 points n'apparaît qu'à l'échelle réduite ; son cadre et ses repères reviennent à l'original."""

    class Image:
        def __init__(self, largeur, hauteur):
            self.shape = (hauteur, largeur, 3)

    class Photo:
        image = type("Taille", (), {"size": (4000, 3000)})()

    moteur = FauxYuNet()
    moteur._image = lambda photo: Image(4000, 3000)
    moteur._cv2 = type("Cv2", (), {"INTER_AREA": 0, "resize": staticmethod(lambda image, taille, interpolation: Image(*taille))})()

    def detect(image):
        facteur = image.shape[1] / 4000
        cote = 1200 * facteur
        if cote >= 300:
            return None, None
        return None, [[1000 * facteur, 800 * facteur, cote, cote, *[1500 * facteur] * 10, 0.94]]

    moteur.detect = detect
    regions = moteur.detecter(Photo())
    assert moteur.tailles == [(4000, 3000), (1280, 960), (640, 480), (320, 240)]
    assert len(regions) == 1
    trouvee = regions[0]
    assert (round(trouvee.x), round(trouvee.y), round(trouvee.largeur), round(trouvee.hauteur)) == (1000, 800, 1200, 1200)
    assert all(round(v) == 1500 for v in trouvee.reperes)
