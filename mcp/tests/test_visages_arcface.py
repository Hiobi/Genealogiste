"""Adaptateur ArcFace sous ONNX Runtime (#458) : image synthétique, aucune mesure sur des visages réels.

Les essais du moteur réel ne tournent que si `GENEALOGISTE_TEST_YUNET` et `GENEALOGISTE_TEST_ARCFACE` désignent
les deux fichiers du manifeste et si l'option « visages-arcface » est installée.
"""

import hashlib
import math
import os
import sys
import tomllib
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from genealogiste_mcp import visages_arcface, visages_banc, visages_cli
from genealogiste_mcp.visages import ARCFACE_AUTORISE, YUNET_AUTORISE, Extracteur, Region, charger_photo
from genealogiste_mcp.visages_arcface import GABARIT, OnnxArcFace, similitude
from genealogiste_mcp.visages_processus import executer


def modeles():
    yunet, arcface = os.environ.get("GENEALOGISTE_TEST_YUNET"), os.environ.get("GENEALOGISTE_TEST_ARCFACE")
    if not yunet or not arcface:
        pytest.skip("modèles YuNet et ArcFace locaux non fournis")
    pytest.importorskip("cv2")
    pytest.importorskip("onnxruntime")
    return Path(yunet), Path(arcface)


def photo_synthetique(tmp_path):
    image = Image.new("RGB", (320, 320), "white")
    dessin = ImageDraw.Draw(image)
    dessin.ellipse((60, 40, 260, 280), fill=(200, 170, 150))
    dessin.ellipse((105, 120, 135, 140), fill="black")
    dessin.ellipse((185, 120, 215, 140), fill="black")
    dessin.rectangle((130, 220, 190, 230), fill=(120, 40, 40))
    image.save(tmp_path / "photo.png")
    return charger_photo([tmp_path], "photo.png")


REPERES = (120.0, 130.0, 200.0, 130.0, 160.0, 180.0, 130.0, 225.0, 190.0, 225.0)


def test_similitude_ramene_un_visage_tourne_et_agrandi_sur_le_gabarit():
    np = pytest.importorskip("numpy")
    angle, echelle = math.radians(25), 3.4
    rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    reperes = (echelle * np.asarray(GABARIT) @ rotation.T + np.array([400.0, 250.0])).reshape(-1)
    matrice = similitude(np, reperes)
    ramenes = np.asarray(reperes).reshape(5, 2) @ matrice[:, :2].T + matrice[:, 2]
    assert np.allclose(ramenes, GABARIT, atol=1e-6)
    assert math.isclose(float(np.linalg.det(matrice[:, :2])), 1 / echelle ** 2, rel_tol=1e-9)  # ni miroir ni cisaillement
    with pytest.raises(ValueError, match="inexploitables"):
        similitude(np, (0.0,) * 10)


def test_modele_hors_manifeste_refuse_avant_toute_lecture(tmp_path):
    with pytest.raises(ValueError, match="non autorisé"):
        OnnxArcFace(tmp_path / "absent", YUNET_AUTORISE, tmp_path / "absent", "0" * 64)
    with pytest.raises(ValueError, match="non autorisé"):
        executer({"operation": "analyser", "moteur": "arcface", "detection": __file__,
                  "sha_detection": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  "reconnaissance": __file__,
                  "sha_reconnaissance": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})


def test_moteur_declare_partout():
    projet = tomllib.loads((Path(visages_arcface.__file__).parents[2] / "pyproject.toml").read_text())
    assert any(d.startswith("onnxruntime") for d in projet["project"]["optional-dependencies"]["visages-arcface"])
    assert not any("onnxruntime" in d for d in projet["project"]["dependencies"])
    assert visages_banc.MODELES["arcface"] == (YUNET_AUTORISE, ARCFACE_AUTORISE)


def test_cli_selectionne_arcface(app_famille, tmp_path, monkeypatch):
    """Les options sont lues et les empreintes du manifeste choisies avant toute question."""
    monkeypatch.setattr(visages_cli, "load_config", lambda: app_famille.config)
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages", "--media", "O1", "--moteur", "arcface",
                                     "--yunet", "/tmp/yunet", "--registre", str(tmp_path), "--cle",
                                     str(tmp_path / "cle"), "--seuil", "0.5", "--marge", "0.1"])
    with pytest.raises(SystemExit, match="Les deux fichiers du moteur sélectionné sont requis"):
        visages_cli.main()


def test_contrat_arcface_et_extraction_synthetique(tmp_path):
    yunet, arcface = modeles()
    photo = photo_synthetique(tmp_path)
    moteur = OnnxArcFace(yunet, YUNET_AUTORISE, arcface, ARCFACE_AUTORISE)
    assert isinstance(moteur, Extracteur)
    assert moteur.espace.moteur == "onnx-arcface" and moteur.espace.dimension == 512
    region = Region(60.0, 40.0, 200.0, 240.0, REPERES, 0.95)
    vecteur = moteur.extraire_region(photo, region)
    assert len(vecteur.valeurs) == 512 and vecteur == moteur.extraire_region(photo, region)
    decales = tuple(v + 12 for v in REPERES)
    assert moteur.extraire_region(photo, Region(60.0, 40.0, 200.0, 240.0, decales, 0.95)).valeurs != vecteur.valeurs
    with pytest.raises(ValueError, match="repères"):
        moteur.extraire_region(photo, Region(60.0, 40.0, 200.0, 240.0, REPERES, None))
    with pytest.raises(ValueError, match="hors de la photographie"):
        moteur.extraire_region(photo, Region(200.0, 40.0, 200.0, 240.0, REPERES, 0.95))
    assert moteur.extraire_cadre(photo, (300, 300, 10, 10)) is None  # aucun visage sous ce cadre


def test_arcface_dans_processus_sans_reseau(tmp_path):
    yunet, arcface = modeles()
    Image.new("RGB", (320, 320), "white").save(tmp_path / "photo.png")
    resultat = executer({"operation": "analyser", "moteur": "arcface", "racines": [str(tmp_path)],
                         "photo": "photo.png", "detection": str(yunet), "sha_detection": YUNET_AUTORISE,
                         "reconnaissance": str(arcface), "sha_reconnaissance": ARCFACE_AUTORISE})
    assert resultat["espace"]["moteur"] == "onnx-arcface" and resultat["espace"]["dimension"] == 512
    assert resultat["visages"] == []
