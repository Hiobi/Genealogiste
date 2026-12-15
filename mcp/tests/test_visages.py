import hashlib
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

from genealogiste_mcp.chemins import CheminAmbigu, CheminRefuse
from genealogiste_mcp.visages import (
    Candidat,
    Espace,
    OpenCVSFace,
    Region,
    Vecteur,
    charger_photo,
    comparer_galerie,
    contexte_chronologique,
    identifiant_zone,
    masquer_photo,
    region_masquee,
    regrouper,
    retenir_candidat,
    similarite_cosinus,
    verifier_modele,
)


@pytest.fixture
def espace():
    return Espace("test", "1", "sha256:test", "orientation", 2)


def test_comparaison_et_incompatibilite(espace):
    portrait = Vecteur(espace, (1.0, 0.0))
    assert similarite_cosinus(portrait, Vecteur(espace, (2.0, 0.0))) == pytest.approx(1)
    assert similarite_cosinus(portrait, Vecteur(espace, (0.0, 1.0))) == pytest.approx(0)
    autre = Espace("test", "1", "sha256:autre", "orientation", 2)
    with pytest.raises(ValueError, match="réindexation"):
        similarite_cosinus(portrait, Vecteur(autre, (1.0, 0.0)))


@pytest.mark.parametrize("valeurs", [(0.0, 0.0), (float('nan'), 1.0), (1.0,)])
def test_vecteur_invalide(espace, valeurs):
    with pytest.raises(ValueError):
        Vecteur(espace, valeurs)


def test_classement_par_personne_et_abstention(espace):
    def v(a, b):
        return Vecteur(espace, (a, b))

    candidats = comparer_galerie(v(1, 0), {"I1": [v(1, 0), v(0, 1)], "I2": [v(1, 1)]})
    assert [c.personne for c in candidats] == ["I2", "I1"]
    assert retenir_candidat(candidats, seuil=0.8, marge=0.1) is None
    assert retenir_candidat(candidats, seuil=0.6, marge=0.3) is None
    assert retenir_candidat(candidats, seuil=0.6, marge=0.1) == candidats[0]
    assert retenir_candidat([], seuil=0.5, marge=0.1) is None


def test_refuse_classement_invalide():
    with pytest.raises(ValueError, match="triés"):
        retenir_candidat([Candidat("I1", 0.2), Candidat("I2", 0.9)], 0.5, 0.1)


def test_contexte_dates_incertaines_et_absentes():
    assert contexte_chronologique(None, naissance=(1900, 1905)) == []
    assert contexte_chronologique((1903, 1910), naissance=(1900, 1905)) == []
    assert contexte_chronologique((1880, 1890), naissance=(1900, 1905)) == [
        "prise de vue antérieure à la naissance"]
    assert contexte_chronologique((1950, 1955), deces=(1940, 1949)) == [
        "prise de vue postérieure au décès, portrait post mortem possible"]
    with pytest.raises(ValueError, match="Intervalle"):
        contexte_chronologique((1955, 1950))


def test_identifiant_zone_stable_et_lie_au_contenu():
    assert identifiant_zone("a" * 64, (1, 2, 20, 30)) == identifiant_zone("a" * 64, (1, 2, 20, 30))
    assert identifiant_zone("a" * 64, (1, 2, 20, 30)) != identifiant_zone("b" * 64, (1, 2, 20, 30))
    assert identifiant_zone("a" * 64, (1, 2, 20, 30)) != identifiant_zone("a" * 64, (1, 2, 21, 30))
    with pytest.raises(ValueError):
        identifiant_zone("a" * 64, (1, 2, -1, 30))


def test_regroupement_et_isoles(espace):
    vecteurs = {"a": Vecteur(espace, (1, 0)), "b": Vecteur(espace, (1, 0.1)),
                "c": Vecteur(espace, (0, 1))}
    assert regrouper(vecteurs, seuil=0.9, minimum=2) == ([["a", "b"]], ["c"])
    assert regrouper(vecteurs, seuil=0.9, minimum=3) == ([], ["a", "b", "c"])
    with pytest.raises(ValueError, match="Paramètres"):
        regrouper(vecteurs, seuil=2, minimum=2)


def test_exclusion_persistante_empeche_un_rapprochement_indirect(espace):
    vecteurs = {nom: Vecteur(espace, (1, 0)) for nom in ("a", "b", "c")}
    groupes, isoles = regrouper(vecteurs, seuil=0.9, minimum=2, exclusions={frozenset({"a", "c"})})
    assert not any("a" in groupe and "c" in groupe for groupe in groupes)
    assert sorted([identifiant for groupe in groupes for identifiant in groupe] + isoles) == ["a", "b", "c"]
    groupes, _ = regrouper(vecteurs, seuil=0.9, minimum=2, photos={"a": "photo", "b": "autre", "c": "photo"})
    assert not any("a" in groupe and "c" in groupe for groupe in groupes)


def test_chargement_photo_orientee_sans_modifier_original(tmp_path):
    fichier = tmp_path / "photo.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("L", (10, 20), 128).save(fichier, exif=exif)
    original = fichier.read_bytes()
    photo = charger_photo([tmp_path], "photo.jpg")
    assert photo.dimensions_originales == (10, 20)
    assert photo.image.size == (20, 10)
    assert photo.image.mode == "RGB"
    assert photo.orientation_exif == 6
    assert photo.empreinte == hashlib.sha256(original).hexdigest()
    assert fichier.read_bytes() == original
    with pytest.raises(ValueError, match="trop grande"):
        charger_photo([tmp_path], "photo.jpg", pixels_max=199)
    with pytest.raises(ValueError, match="volumineuse"):
        charger_photo([tmp_path], "photo.jpg", octets_max=10)


def test_masquage_sur_copie_preserve_original(tmp_path):
    Image.new("RGB", (20, 20), "white").save(tmp_path / "photo.png")
    photo = charger_photo([tmp_path], "photo.png")
    masquee = masquer_photo(photo, [(1, 2, 5, 6)])
    assert masquee.image.getpixel((1, 2)) == (0, 0, 0)
    assert photo.image.getpixel((1, 2)) == (255, 255, 255)
    assert masquee.empreinte == photo.empreinte
    with pytest.raises(ValueError, match="Masque"):
        masquer_photo(photo, [(18, 18, 5, 5)])
    region = Region(2, 2, 5, 5, (1, 1) * 5, 0.9)
    assert region_masquee(region, [(6, 6, 5, 5)])
    assert not region_masquee(region, [(7, 7, 5, 5)])


def test_chargement_refuse_chemins_dangereux_et_ambigus(tmp_path):
    premier = tmp_path / "a"
    second = tmp_path / "b"
    premier.mkdir()
    second.mkdir()
    (premier / "photo.jpg").write_bytes(b"premier")
    (second / "photo.jpg").write_bytes(b"second")
    (premier / "sortie.jpg").symlink_to(second / "photo.jpg")
    with pytest.raises(CheminAmbigu):
        charger_photo([premier, second], "photo.jpg")
    with pytest.raises(CheminRefuse):
        charger_photo([premier], "sortie.jpg")
    with pytest.raises(ValueError, match="local"):
        charger_photo([premier], "https://example.org/photo.jpg")


def test_integrite_modele(tmp_path):
    modele = tmp_path / "modele.onnx"
    modele.write_bytes(b"modele")
    empreinte = hashlib.sha256(b"modele").hexdigest()
    assert verifier_modele(modele, empreinte) == modele
    modele.write_bytes(b"modifie")
    with pytest.raises(ValueError, match="incorrecte"):
        verifier_modele(modele, empreinte)
    with pytest.raises(ValueError, match="invalide"):
        verifier_modele(modele, "sha256")


def test_adaptateur_opencv_avec_moteur_simule(tmp_path, monkeypatch):
    import genealogiste_mcp.visages as visages

    class Detecteur:
        def setInputSize(self, dimensions):
            assert dimensions == (20, 20)

        def detect(self, image):
            return 1, [[1, 2, 8, 9, *([3, 4] * 5), 0.95]]

    class Reconnaisseur:
        def alignCrop(self, image, face):
            return image

        def feature(self, image):
            return SimpleNamespace(reshape=lambda _n: [1.0] * 128)

    cv2 = SimpleNamespace(
        __version__="test", COLOR_RGB2BGR=1, cvtColor=lambda image, conversion: image,
        FaceDetectorYN=SimpleNamespace(create=lambda *args: Detecteur()),
        FaceRecognizerSF=SimpleNamespace(create=lambda *args: Reconnaisseur()),
    )
    numpy = SimpleNamespace(asarray=lambda valeur, **kwargs: valeur, float32=float)
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setitem(sys.modules, "numpy", numpy)
    detection = tmp_path / "d.onnx"
    reconnaissance = tmp_path / "r.onnx"
    detection.write_bytes(b"d")
    reconnaissance.write_bytes(b"r")
    monkeypatch.setattr(visages, "YUNET_AUTORISE", hashlib.sha256(b"d").hexdigest())
    monkeypatch.setattr(visages, "SFACE_AUTORISE", hashlib.sha256(b"r").hexdigest())
    moteur = OpenCVSFace(detection, hashlib.sha256(b"d").hexdigest(),
                         reconnaissance, hashlib.sha256(b"r").hexdigest())
    fichier = tmp_path / "photo.png"
    Image.new("RGB", (20, 20)).save(fichier)
    photo = charger_photo([tmp_path], "photo.png")
    regions = moteur.detecter(photo)
    assert len(regions) == 1
    assert moteur.extraire_region(photo, regions[0]).espace == moteur.espace
    moteur._detecteur.detect = lambda image: (1, [[-2, -3, 10, 12, *([3, 4] * 5), 0.9]])
    assert moteur.detecter(photo)[0].x == 0
    assert moteur.detecter(photo)[0].largeur == 8
    with pytest.raises(ValueError, match="hors"):
        moteur.extraire_region(photo, Region(18, 18, 8, 9, (3, 4) * 5, 0.95))
