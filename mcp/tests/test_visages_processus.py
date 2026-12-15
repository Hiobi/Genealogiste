import ctypes.util
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from genealogiste_mcp.visages_processus import executer


@pytest.mark.skipif(sys.platform != "linux" or not ctypes.util.find_library("seccomp"),
                    reason="libseccomp disponible sous Linux")
def test_isolation_reseau_reelle():
    unshare = shutil.which("unshare")
    if not unshare or subprocess.run([unshare, "--user", "--map-root-user", "--net", "true"],
                                     capture_output=True, check=False).returncode:
        with pytest.raises(RuntimeError):
            executer({"operation": "verifier_isolation"})
        pytest.skip("espaces réseau non disponibles")
    assert executer({"operation": "verifier_isolation"}) == {"reseau_bloque": True}


def test_operation_non_autorisee():
    with pytest.raises(RuntimeError, match="échoué"):
        executer({"operation": "inconnue"})


def test_refuse_sans_espace_reseau(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda nom: None)
    with pytest.raises(RuntimeError, match="réseau isolé"):
        executer({"operation": "verifier_isolation"})


def test_modele_absent_avant_execution(tmp_path):
    with pytest.raises(ValueError, match="absent ou illisible"):
        executer({"operation": "analyser", "detection": str(tmp_path / "absent"), "sha_detection": "a" * 64})
    modele = tmp_path / "alteration.onnx"
    modele.write_bytes(b"modifie")
    with pytest.raises(ValueError, match="incorrecte"):
        executer({"operation": "analyser", "detection": str(modele), "sha_detection": "a" * 64})
    with pytest.raises(ValueError, match="non autorisé"):
        executer({"operation": "analyser", "detection": str(modele),
                  "sha_detection": hashlib.sha256(b"modifie").hexdigest(), "reconnaissance": str(modele),
                  "sha_reconnaissance": hashlib.sha256(b"modifie").hexdigest()})


def test_modeles_opencv_locaux_sur_image_synthetique(tmp_path):
    detection = os.environ.get("GENEALOGISTE_TEST_YUNET")
    reconnaissance = os.environ.get("GENEALOGISTE_TEST_SFACE")
    if not detection or not reconnaissance:
        pytest.skip("modèles OpenCV locaux non fournis")
    photo = tmp_path / "synthetique.png"
    Image.new("RGB", (320, 320), "white").save(photo)
    def empreinte(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    resultat = executer({"operation": "analyser", "racines": [str(tmp_path)], "photo": photo.name,
                         "detection": detection, "sha_detection": empreinte(detection),
                         "reconnaissance": reconnaissance, "sha_reconnaissance": empreinte(reconnaissance)})
    assert resultat["visages"] == []
    assert resultat["espace"]["dimension"] == 128


def test_extraction_sface_sur_zone_synthetique(tmp_path):
    detection = os.environ.get("GENEALOGISTE_TEST_YUNET")
    reconnaissance = os.environ.get("GENEALOGISTE_TEST_SFACE")
    if not detection or not reconnaissance:
        pytest.skip("modèles OpenCV locaux non fournis")
    pytest.importorskip("cv2")
    from genealogiste_mcp.visages import OpenCVSFace, Region, charger_photo

    def empreinte(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    Image.new("RGB", (320, 320), "white").save(tmp_path / "synthetique.png")
    photo = charger_photo([tmp_path], "synthetique.png")
    moteur = OpenCVSFace(Path(detection), empreinte(detection), Path(reconnaissance), empreinte(reconnaissance))
    region = Region(40, 40, 200, 200, (90, 100, 180, 100, 135, 140, 100, 180, 170, 180), 1.0)
    assert len(moteur.extraire_region(photo, region).valeurs) == 128
