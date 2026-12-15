import hashlib
import os
from dataclasses import asdict
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from PIL import Image

from genealogiste_mcp.models import Media, Person, Tree
from genealogiste_mcp.visages import Espace, Vecteur, identifiant_zone
from genealogiste_mcp.visages_index import IndexVisages
from genealogiste_mcp.visages_interface import ChoixRevue
from genealogiste_mcp.visages_parcours import analyser_media, regrouper_inconnus, revoir_groupes, revoir_zones
from genealogiste_mcp.visages_registre import Registre


def test_analyse_locale_controles_et_index(config, tmp_path, monkeypatch):
    config.data_dir.mkdir(parents=True, exist_ok=True)
    fichier = config.data_dir / "photo.png"
    Image.new("RGB", (40, 50)).save(fichier)
    arbre = Tree(personnes={"I1": Person(id="I1", vivant="N")},
                 medias={"O1": Media(id="O1", fichier="photo.png")})
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    index = IndexVisages(prive, "a" * 64, Fernet.generate_key())
    espace = Espace("test", "1", "sha", "p", 2)
    resultat = {"empreinte": hashlib.sha256(fichier.read_bytes()).hexdigest(), "espace": asdict(espace),
                "visages": [{"region": {"x": 1., "y": 2., "largeur": 10., "hauteur": 12., "confiance": 0.9},
                             "vecteur": [1., 0.]}]}
    appels = []

    def moteur(requete):
        appels.append(requete)
        return resultat

    monkeypatch.setattr("genealogiste_mcp.visages_parcours.executer", moteur)
    options = dict(detection=tmp_path / "d", sha_detection="d", reconnaissance=tmp_path / "r",
                   sha_reconnaissance="r", justification_inconnus="fonds autorisé")
    with pytest.raises(ValueError, match="Droits"):
        analyser_media(config, arbre, index, "O1", ["I1"], droits_confirmes=False, **options)
    assert appels == []
    photo, zones = analyser_media(config, arbre, index, "O1", ["I1"], droits_confirmes=True, **options)
    assert photo.empreinte == resultat["empreinte"]
    assert zones[0].cadre == (1, 2, 10, 12)
    assert index.lire(zones[0].identifiant, espace) == zones[0].vecteur
    registre = Registre(prive, "a" * 64, Fernet.generate_key())
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.revoir",
                        lambda *args, **kwargs: ChoixRevue("I1", "accepte", "légende", True))
    assert revoir_zones(config, arbre, registre, index, "O1", photo, zones, auteur="chercheur",
                         droits_confirmes=True, justification_inconnus="fonds autorisé", seuil=0.8, marge=0.1) == 1
    decision = registre.choix_actuel(zones[0].identifiant, photo.empreinte, "I1")
    assert decision.choix == "accepte" and decision.media == "O1" and decision.score is None
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.revoir",
                        lambda *args, **kwargs: ChoixRevue("I1", "accepte", "correction", True, (2, 3, 10, 12)))
    assert revoir_zones(config, arbre, registre, index, "O1", photo, zones, auteur="chercheur",
                         droits_confirmes=True, justification_inconnus="fonds autorisé", seuil=0.8, marge=0.1) == 1
    assert registre.historique()[-1].cadre == (2, 3, 10, 12)
    assert registre.historique()[-1].zone != zones[0].identifiant
    assert registre.choix_actuel(zones[0].identifiant, photo.empreinte, "I1").choix == "indetermine"
    resultat["empreinte"] = "0" * 64
    with pytest.raises(ValueError, match="changé"):
        analyser_media(config, arbre, index, "O1", ["I1"], droits_confirmes=True, **options)


def test_analyse_avec_modeles_reels_et_image_synthetique(config, tmp_path):
    detection = os.environ.get("GENEALOGISTE_TEST_YUNET")
    reconnaissance = os.environ.get("GENEALOGISTE_TEST_SFACE")
    if not detection or not reconnaissance:
        pytest.skip("modèles OpenCV locaux non fournis")
    config.data_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 320), "white").save(config.data_dir / "photo.png")
    arbre = Tree(personnes={"I1": Person(id="I1", vivant="N")},
                 medias={"O1": Media(id="O1", fichier="photo.png")})
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    index = IndexVisages(prive, "a" * 64, Fernet.generate_key())
    def empreinte(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    photo, zones = analyser_media(config, arbre, index, "O1", ["I1"], droits_confirmes=True,
                                   justification_inconnus="image synthétique", detection=Path(detection),
                                   sha_detection=empreinte(detection), reconnaissance=Path(reconnaissance),
                                   sha_reconnaissance=empreinte(reconnaissance))
    assert photo.image.size == (320, 320) and zones == []


def test_groupes_inconnus_respectent_photos_et_exclusions(config, tmp_path, monkeypatch):
    config.data_dir.mkdir(parents=True, exist_ok=True)
    for nom, couleur in (("a.png", "white"), ("b.png", "black")):
        Image.new("RGB", (40, 50), couleur).save(config.data_dir / nom)
    arbre = Tree(medias={"O1": Media(id="O1", fichier="a.png"), "O2": Media(id="O2", fichier="b.png")})
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    cle = Fernet.generate_key()
    index = IndexVisages(prive, "a" * 64, cle)
    registre = Registre(prive, "a" * 64, cle)
    espace = Espace("test", "1", "sha", "p", 2)
    empreinte_a = hashlib.sha256((config.data_dir / "a.png").read_bytes()).hexdigest()
    empreinte_b = hashlib.sha256((config.data_dir / "b.png").read_bytes()).hexdigest()
    z1 = identifiant_zone(empreinte_a, (1, 1, 10, 10))
    z2 = identifiant_zone(empreinte_a, (20, 1, 10, 10))
    z3 = identifiant_zone(empreinte_b, (1, 1, 10, 10))
    index.enregistrer_lot({z: Vecteur(espace, (1, 0)) for z in (z1, z2, z3)},
                          metadonnees={z1: {"media": "O1", "photo": empreinte_a, "cadre": (1, 1, 10, 10)},
                                       z2: {"media": "O1", "photo": empreinte_a, "cadre": (20, 1, 10, 10)},
                                       z3: {"media": "O2", "photo": empreinte_b, "cadre": (1, 1, 10, 10)}})
    options = dict(droits_confirmes=True, justification_inconnus="fonds autorisé", seuil=0.9, minimum=2)
    groupes, _ = regrouper_inconnus(config, arbre, registre, index, espace, **options)
    assert not any(z1 in g and z2 in g for g in groupes)
    groupe = groupes[0]
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.revoir_groupe",
                        lambda zones: [(zones[0][0], zones[1][0])])
    assert revoir_groupes(config, arbre, registre, index, espace, **options) == 1
    assert frozenset(groupe) in registre.exclusions(set(groupe))
    registre.exclure_rapprochement(z1, z3)
    groupes, _ = regrouper_inconnus(config, arbre, registre, index, espace, **options)
    assert not any(z1 in g and z3 in g for g in groupes)
