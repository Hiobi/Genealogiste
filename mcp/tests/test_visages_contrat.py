"""Contrat commun des adaptateurs et comportement sans dépendances facultatives (#453, critère 1)."""

import hashlib
import io
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from PIL import Image

import genealogiste_mcp.visages as visages
import genealogiste_mcp.visages_dlib as visages_dlib
import genealogiste_mcp.visages_processus as visages_processus
from genealogiste_mcp.visages import Espace, Extracteur, Region, Vecteur, charger_photo, similarite_cosinus
from genealogiste_mcp.visages_index import IndexVisages

FACULTATIFS = ("cv2", "numpy", "dlib", "tkinter", "_tkinter")


def sha(contenu: bytes) -> str:
    return hashlib.sha256(contenu).hexdigest()


def faux_opencv(monkeypatch):
    class Detecteur:
        def setInputSize(self, dimensions):
            pass

        def detect(self, image):
            return 1, [[1, 2, 8, 9, *([3, 4] * 5), 0.95]]

    class Reconnaisseur:
        def alignCrop(self, image, face):
            return image

        def feature(self, image):
            return SimpleNamespace(reshape=lambda _n: [0.5] * 128)

    cv2 = SimpleNamespace(__version__="test", COLOR_RGB2BGR=1, cvtColor=lambda image, conversion: image,
                          FaceDetectorYN=SimpleNamespace(create=lambda *args: Detecteur()),
                          FaceRecognizerSF=SimpleNamespace(create=lambda *args: Reconnaisseur()))
    monkeypatch.setitem(sys.modules, "cv2", cv2)
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace(asarray=lambda valeur, **kwargs: valeur, float32=float))


def faux_dlib(monkeypatch):
    rectangle = SimpleNamespace(left=lambda: 1, top=lambda: 2, right=lambda: 8, bottom=lambda: 10)
    dlib = SimpleNamespace(
        __version__="test", rectangle=lambda *coins: coins,
        get_frontal_face_detector=lambda: lambda image, niveaux: [rectangle],
        shape_predictor=lambda chemin: lambda image, zone: SimpleNamespace(part=lambda i: SimpleNamespace(x=3, y=4)),
        face_recognition_model_v1=lambda chemin: SimpleNamespace(
            compute_face_descriptor=lambda image, repere, repetitions: [0.25] * 128))
    monkeypatch.setitem(sys.modules, "dlib", dlib)
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace(asarray=lambda valeur, **kwargs: valeur))


@pytest.fixture(params=["opencv", "dlib"])
def adaptateur(request, tmp_path, monkeypatch):
    """Fabrique d'un adaptateur à moteur simulé, avec ses deux fichiers autorisés par le manifeste."""
    detection, reconnaissance = tmp_path / "detection.bin", tmp_path / "reconnaissance.bin"
    detection.write_bytes(b"detection")
    reconnaissance.write_bytes(b"reconnaissance")
    if request.param == "opencv":
        faux_opencv(monkeypatch)
        monkeypatch.setattr(visages, "YUNET_AUTORISE", sha(b"detection"))
        monkeypatch.setattr(visages, "SFACE_AUTORISE", sha(b"reconnaissance"))
        classe, bibliotheque = visages.OpenCVSFace, "cv2"
    else:
        faux_dlib(monkeypatch)
        monkeypatch.setattr(visages_dlib, "DLIB_REPERES_AUTORISE", sha(b"detection"))
        monkeypatch.setattr(visages_dlib, "DLIB_RESEAU_AUTORISE", sha(b"reconnaissance"))
        classe, bibliotheque = visages_dlib.DlibResnet, "dlib"
    return SimpleNamespace(nom=request.param, classe=classe, bibliotheque=bibliotheque, detection=detection,
                           reconnaissance=reconnaissance,
                           creer=lambda: classe(detection, sha(b"detection"), reconnaissance, sha(b"reconnaissance")))


@pytest.fixture
def photo(tmp_path):
    Image.new("L", (20, 20), 128).save(tmp_path / "photo.png")
    return charger_photo([tmp_path], "photo.png")


def test_meme_contrat_pour_les_deux_adaptateurs(adaptateur, photo, tmp_path):
    original = (tmp_path / "photo.png").read_bytes()
    pixels = photo.image.tobytes()
    moteur = adaptateur.creer()
    assert isinstance(moteur, Extracteur)
    espace = moteur.espace
    assert isinstance(espace, Espace) and espace.dimension == 128
    assert espace.empreinte_modele == sha(b"reconnaissance")
    assert sha(b"detection") in espace.pretraitement
    regions = moteur.detecter(photo)
    assert regions and all(isinstance(region, Region) for region in regions)
    for region in regions:
        assert region.x >= 0 and region.y >= 0
        assert region.x + region.largeur <= photo.image.width and region.y + region.hauteur <= photo.image.height
    vecteur = moteur.extraire_region(photo, regions[0])
    assert isinstance(vecteur, Vecteur) and vecteur.espace == espace and len(vecteur.valeurs) == espace.dimension
    assert abs(similarite_cosinus(vecteur, moteur.extraire_region(photo, regions[0])) - 1) < 1e-9
    with pytest.raises(ValueError, match="hors"):
        moteur.extraire_region(photo, Region(18, 18, 8, 9, (3, 4) * 5, regions[0].confiance))
    assert photo.image.tobytes() == pixels
    assert (tmp_path / "photo.png").read_bytes() == original


def test_fichier_absent_altere_ou_non_autorise(adaptateur):
    autre = sha(b"autre")
    with pytest.raises(ValueError, match="non autorisé"):
        adaptateur.classe(adaptateur.detection, autre, adaptateur.reconnaissance, sha(b"reconnaissance"))
    with pytest.raises(ValueError, match="non autorisé"):
        adaptateur.classe(adaptateur.detection, sha(b"detection"), adaptateur.reconnaissance, autre)
    adaptateur.reconnaissance.write_bytes(b"reconnaissance modifiee")
    with pytest.raises(ValueError, match="Empreinte du modèle incorrecte"):
        adaptateur.creer()
    adaptateur.reconnaissance.unlink()
    with pytest.raises(FileNotFoundError):
        adaptateur.creer()


def test_bibliotheque_facultative_absente(adaptateur, monkeypatch):
    monkeypatch.setitem(sys.modules, adaptateur.bibliotheque, None)
    with pytest.raises(RuntimeError, match="adaptateur facultatif"):
        adaptateur.creer()


def test_espaces_des_deux_adaptateurs_incomparables(tmp_path, monkeypatch, photo):
    detection, reconnaissance = tmp_path / "d", tmp_path / "r"
    detection.write_bytes(b"d")
    reconnaissance.write_bytes(b"r")
    faux_opencv(monkeypatch)
    for module, noms in ((visages, ("YUNET_AUTORISE", "SFACE_AUTORISE")),
                         (visages_dlib, ("DLIB_REPERES_AUTORISE", "DLIB_RESEAU_AUTORISE"))):
        monkeypatch.setattr(module, noms[0], sha(b"d"))
        monkeypatch.setattr(module, noms[1], sha(b"r"))
    opencv = visages.OpenCVSFace(detection, sha(b"d"), reconnaissance, sha(b"r"))
    faux_dlib(monkeypatch)
    dlib = visages_dlib.DlibResnet(detection, sha(b"d"), reconnaissance, sha(b"r"))
    assert opencv.espace != dlib.espace
    premier = opencv.extraire_region(photo, Region(1, 2, 8, 9, (3, 4) * 5, 0.9))
    second = dlib.extraire_region(photo, Region(1, 2, 8, 9, (3, 4) * 5, None))
    with pytest.raises(ValueError, match="incompatibles"):
        similarite_cosinus(premier, second)


def test_changement_de_poids_invalide_l_index(tmp_path, monkeypatch, photo):
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    index = IndexVisages(prive, "a" * 64, Fernet.generate_key())
    detection, reconnaissance = tmp_path / "d", tmp_path / "r"
    detection.write_bytes(b"d")
    faux_opencv(monkeypatch)
    monkeypatch.setattr(visages, "YUNET_AUTORISE", sha(b"d"))
    moteurs = []
    for poids in (b"poids v1", b"poids v2"):
        reconnaissance.write_bytes(poids)
        monkeypatch.setattr(visages, "SFACE_AUTORISE", sha(poids))
        moteurs.append(visages.OpenCVSFace(detection, sha(b"d"), reconnaissance, sha(poids)))
    ancien, nouveau = moteurs
    region = Region(1, 2, 8, 9, (3, 4) * 5, 0.9)
    zone = "b" * 64
    index.enregistrer(zone, ancien.extraire_region(photo, region))
    assert index.lire(zone, ancien.espace) is not None
    assert index.lire(zone, nouveau.espace) is None
    assert index.lister(nouveau.espace) == []
    with pytest.raises(ValueError, match="réindexation"):
        similarite_cosinus(index.lire(zone, ancien.espace), nouveau.extraire_region(photo, region))
    index.enregistrer(zone, nouveau.extraire_region(photo, region))
    assert index.lire(zone, ancien.espace) is None
    assert [z for z, _, _ in index.lister(nouveau.espace)] == [zone]


@pytest.mark.parametrize("champ", ["moteur", "version", "empreinte_modele", "pretraitement"])
def test_tout_changement_d_espace_invalide_l_index(tmp_path, champ):
    from dataclasses import replace

    tmp_path.chmod(0o700)
    index = IndexVisages(tmp_path, "a" * 64, Fernet.generate_key())
    espace = Espace("moteur", "1", "poids", "pretraitement", 2)
    index.enregistrer("b" * 64, Vecteur(espace, (1.0, 0.0)))
    modifie = replace(espace, **{champ: "modifie"})
    assert index.lire("b" * 64, modifie) is None and index.lister(modifie) == []


def test_photo_absente_ou_alteree_erreur_explicite(tmp_path):
    with pytest.raises(ValueError, match="Photographie absente ou illisible"):
        charger_photo([tmp_path], "absente.png")
    (tmp_path / "alteree.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"contenu tronque")
    with pytest.raises(ValueError, match="Photographie altérée ou de format non pris en charge"):
        charger_photo([tmp_path], "alteree.png")
    (tmp_path / "dossier.png").mkdir()
    with pytest.raises(ValueError, match="Photographie absente ou illisible"):
        charger_photo([tmp_path], "dossier.png")


@pytest.mark.parametrize(("moteur", "constantes", "option"), [
    ("opencv", ("YUNET_AUTORISE", "SFACE_AUTORISE"), "visages"),
    ("dlib", ("DLIB_REPERES_AUTORISE", "DLIB_RESEAU_AUTORISE"), "visages-dlib")])
def test_dependance_facultative_absente_signalee_avant_le_calcul(tmp_path, monkeypatch, moteur, constantes, option):
    detection, reconnaissance = tmp_path / "d", tmp_path / "r"
    detection.write_bytes(b"d")
    reconnaissance.write_bytes(b"r")
    monkeypatch.setattr(visages, constantes[0], sha(b"d"))
    monkeypatch.setattr(visages, constantes[1], sha(b"r"))
    monkeypatch.setattr(visages_processus, "find_spec", lambda nom: None)
    lancements = []
    monkeypatch.setattr(visages_processus.subprocess, "run", lambda *a, **k: lancements.append(a))
    with pytest.raises(RuntimeError, match=f"option « {option} »"):
        visages_processus.executer({"operation": "analyser", "moteur": moteur, "detection": str(detection),
                                    "sha_detection": sha(b"d"), "reconnaissance": str(reconnaissance),
                                    "sha_reconnaissance": sha(b"r")})
    assert lancements == []


def test_serveur_et_modules_sans_dependances_facultatives():
    """Le serveur MCP et tous les modules de visages s'importent sans OpenCV, NumPy, dlib ni Tkinter."""
    code = f"""
import importlib, pkgutil, sys

class Bloqueur:
    def find_spec(self, nom, chemin=None, cible=None):
        if nom.split(".")[0] in {FACULTATIFS!r}:
            raise ModuleNotFoundError(nom)

sys.meta_path.insert(0, Bloqueur())
import genealogiste_mcp
import genealogiste_mcp.server as server
assert not [m for m in sys.modules if m.startswith("genealogiste_mcp.visages")], "chargement implicite"
assert server.mcp is not None
modules = [m.name for m in pkgutil.iter_modules(genealogiste_mcp.__path__) if m.name.startswith("visages")]
assert len(modules) >= 10, modules
for nom in modules:
    importlib.import_module("genealogiste_mcp." + nom)
assert not set({FACULTATIFS!r}) & set(sys.modules), sorted(sys.modules)
"""
    resultat = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert resultat.returncode == 0, resultat.stderr


# --- Cadre tracé à la main (région corrigée ou visage manqué) -----------------------------------------------


def test_extraire_cadre_meme_espace_que_la_detection(adaptateur, photo, tmp_path):
    original = (tmp_path / "photo.png").read_bytes()
    moteur = adaptateur.creer()
    vecteur = moteur.extraire_cadre(photo, (2, 3, 8, 9))
    assert isinstance(vecteur, Vecteur) and vecteur.espace == moteur.espace
    for cadre in [(15, 15, 8, 9), (0, 0, 0, 4), (1.0, 2, 3, 4)]:
        with pytest.raises(ValueError, match="hors"):
            moteur.extraire_cadre(photo, cadre)
    assert (tmp_path / "photo.png").read_bytes() == original


def test_opencv_sans_visage_dans_le_cadre_aucun_vecteur(adaptateur, photo):
    if adaptateur.nom != "opencv":
        pytest.skip("dlib aligne tout rectangle")
    # Le faux détecteur ne trouve qu'un visage en haut à gauche de ce qu'on lui montre : il ne recouvre pas ce cadre.
    assert adaptateur.creer().extraire_cadre(photo, (10, 10, 2, 2)) is None


def test_processus_enfant_cadres_et_masques(adaptateur, tmp_path, photo, monkeypatch, capsys):
    requete = {"operation": "analyser", "racines": [str(tmp_path)], "photo": "photo.png", "moteur": adaptateur.nom,
               "detection": str(adaptateur.detection), "sha_detection": sha(b"detection"),
               "reconnaissance": str(adaptateur.reconnaissance), "sha_reconnaissance": sha(b"reconnaissance"),
               "masques": [[12, 12, 6, 6]], "cadres": [[2, 3, 8, 9], [11, 11, 4, 4]]}
    monkeypatch.setattr(visages_processus, "_interdire_reseau", lambda: None)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(requete)))
    visages_processus._enfant()
    resultat = json.loads(capsys.readouterr().out)
    assert [trace["cadre"] for trace in resultat["cadres"]] == [[2, 3, 8, 9], [11, 11, 4, 4]]
    assert len(resultat["cadres"][0]["vecteur"]) == 128
    assert resultat["cadres"][1]["vecteur"] is None  # cadre recouvrant une zone masquée : jamais extrait

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(requete | {"cadres": [[15, 15, 8, 9]]})))
    with pytest.raises(ValueError, match="hors"):
        visages_processus._enfant()
