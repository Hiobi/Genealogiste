import hashlib
import os
from pathlib import Path

import pytest
from PIL import Image

from genealogiste_mcp.visages import Extracteur, OpenCVSFace, Region, charger_photo
from genealogiste_mcp.visages_dlib import DlibResnet
from genealogiste_mcp.visages_processus import executer


def modeles():
    reperes = os.environ.get("GENEALOGISTE_TEST_DLIB_REPERES")
    reseau = os.environ.get("GENEALOGISTE_TEST_DLIB_RESEAU")
    if not reperes or not reseau:
        pytest.skip("modèles dlib locaux non fournis")
    pytest.importorskip("dlib")
    return Path(reperes), Path(reseau)


def empreinte(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_contrat_dlib_et_extraction_synthetique(tmp_path):
    reperes, reseau = modeles()
    Image.new("RGB", (320, 320), "white").save(tmp_path / "photo.png")
    photo = charger_photo([tmp_path], "photo.png")
    moteur = DlibResnet(reperes, empreinte(reperes), reseau, empreinte(reseau))
    assert moteur.detecter(photo) == []
    region = Region(40, 40, 200, 200, (90, 100, 180, 100, 135, 140, 100, 180, 170, 180), None)
    vecteur = moteur.extraire_region(photo, region)
    assert vecteur.espace == moteur.espace and len(vecteur.valeurs) == 128


def test_dlib_dans_processus_sans_reseau(tmp_path):
    reperes, reseau = modeles()
    Image.new("RGB", (320, 320), "white").save(tmp_path / "photo.png")
    resultat = executer({"operation": "analyser", "moteur": "dlib", "racines": [str(tmp_path)],
                         "photo": "photo.png", "detection": str(reperes), "sha_detection": empreinte(reperes),
                         "reconnaissance": str(reseau), "sha_reconnaissance": empreinte(reseau)})
    assert resultat["espace"]["moteur"] == "dlib-resnet"
    assert resultat["visages"] == []


def test_deux_adaptateurs_partagent_le_contrat():
    reperes, reseau = modeles()
    yunet = os.environ.get("GENEALOGISTE_TEST_YUNET")
    sface = os.environ.get("GENEALOGISTE_TEST_SFACE")
    if not yunet or not sface:
        pytest.skip("modèles OpenCV locaux non fournis")
    pytest.importorskip("cv2")
    opencv = OpenCVSFace(Path(yunet), empreinte(Path(yunet)), Path(sface), empreinte(Path(sface)))
    dlib = DlibResnet(reperes, empreinte(reperes), reseau, empreinte(reseau))
    assert isinstance(opencv, Extracteur) and isinstance(dlib, Extracteur)
    assert opencv.espace != dlib.espace
