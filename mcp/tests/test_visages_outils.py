"""Outils MCP de reconnaissance (visages_comparer, visages_suggerer) : scène synthétique, faux moteur."""

import json
import os
import random
from dataclasses import replace

import pytest
from PIL import Image
from visages_faux import CADRE_A, CADRE_C, CADRE_D, creer_scene, interdire_reseau, valeurs_sensibles

from genealogiste_mcp import server, visages_outils
from genealogiste_mcp.visages_interface import ChoixRevue


@pytest.fixture
def scene(app_famille, tmp_path, monkeypatch):
    scene = creer_scene(app_famille, tmp_path, monkeypatch)
    cle = tmp_path / "cle-visages"
    cle.write_bytes(scene.cle + b"\n")
    os.chmod(cle, 0o600)
    scene.app.config = replace(scene.config, visages_detection=tmp_path / "detection.onnx",
                               visages_reconnaissance=tmp_path / "reconnaissance.onnx",
                               visages_registre=scene.prive, visages_cle=cle)
    monkeypatch.setattr("genealogiste_mcp.visages_outils.executer", scene.moteur)
    monkeypatch.setattr("genealogiste_mcp.visages_comparer.executer", scene.moteur)
    monkeypatch.setattr("genealogiste_mcp.visages_cli.identifiant_stockage", lambda config, arbre="": "a" * 64)
    scene.tentatives = interdire_reseau(monkeypatch)
    return scene


def etat_prive(scene) -> dict:
    return {chemin.name: chemin.read_bytes() for chemin in scene.prive.iterdir() if chemin.suffix != ".lock"}


def sans_donnee_biometrique(reponse: dict) -> None:
    texte = json.dumps(reponse, ensure_ascii=False)
    assert not [valeur for valeur in valeurs_sensibles() if valeur in texte]
    assert "vecteur" not in texte.replace("ni vecteur", "")


def test_comparer_rend_les_scores_sans_rien_ecrire(scene):
    avant = etat_prive(scene)
    reponse = server.visages_comparer(["portrait-i1.png", "groupe.png", "album.png"], droits_confirmes=True)
    assert [photo["visages"] for photo in reponse["photos"]] == [1, 4, 1]
    assert [photo["fichier"] for photo in reponse["photos"]] == ["portrait-i1.png", "groupe.png", "album.png"]
    assert len(reponse["paires"]) == 4 + 1 + 4
    scores = [paire["similarite"] for paire in reponse["paires"]]
    assert scores == sorted(scores, reverse=True)
    premiere = reponse["paires"][0]
    assert (premiere["a"], premiere["b"], premiere["similarite"]) == ("2.4", "3.1", 1.0)  # même faux vecteur
    assert any("non étalonnés" in ligne for ligne in reponse["avertissements"])
    assert any("Ne jamais conclure" in ligne for ligne in reponse["avertissements"])
    sans_donnee_biometrique(reponse)
    assert etat_prive(scene) == avant and scene.tentatives == []
    scene.verifier_originaux()
    assert len(server.visages_comparer(["portrait-i1.png", "groupe.png"], droits_confirmes=True,
                                       meme_photo=True)["paires"]) == 4 + 6


def test_suggerer_classe_la_galerie_validee_sans_rien_ecrire(scene):
    scene.constituer_galerie()
    avant, decisions = etat_prive(scene), len(scene.registre.historique())
    reponse = server.visages_suggerer("groupe.png", droits_confirmes=True)
    assert reponse["galerie"] == {"personnes": 2, "portraits": 2}
    par_cadre = {tuple(visage["cadre"]): visage["candidats"] for visage in reponse["visages"]}
    assert [c["personne"] for c in par_cadre[CADRE_A]] == ["I1", "I3"]
    assert [c["personne"] for c in par_cadre[CADRE_C]] == ["I3", "I1"]
    assert par_cadre[CADRE_A][0]["similarite"] > 0.99 and par_cadre[CADRE_D][0]["similarite"] < 0
    assert par_cadre[CADRE_A][0]["portraits"] == 1
    assert any("peut ne pas y figurer" in ligne for ligne in reponse["avertissements"])
    sans_donnee_biometrique(reponse)
    assert etat_prive(scene) == avant and len(scene.registre.historique()) == decisions
    assert scene.tentatives == []
    assert len(server.visages_suggerer("groupe.png", droits_confirmes=True, limite=1)["visages"][0]["candidats"]) == 1


def test_suggerer_respecte_les_refus_du_relecteur(scene):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_C: ChoixRevue("I3", "rejete", "trop âgé pour ce cliché")}
    assert scene.revoir("O1", photo, zones) == 1
    reponse = server.visages_suggerer("groupe.png", droits_confirmes=True)
    par_cadre = {tuple(visage["cadre"]): visage["candidats"] for visage in reponse["visages"]}
    assert [c["personne"] for c in par_cadre[CADRE_C]] == ["I1"]


def test_galerie_vide_ou_absente(scene):
    reponse = server.visages_suggerer("groupe.png", droits_confirmes=True)
    assert "Aucune galerie" in reponse["erreur"] or reponse["galerie"] == {"personnes": 0, "portraits": 0}
    for chemin in scene.prive.iterdir():
        chemin.unlink()
    assert "Aucune galerie" in server.visages_suggerer("groupe.png", droits_confirmes=True)["erreur"]
    assert list(scene.prive.iterdir()) == []  # ni registre ni index créés par l'outil


@pytest.mark.parametrize("appel", [
    lambda: server.visages_comparer(["portrait-i1.png", "groupe.png"]),
    lambda: server.visages_comparer(["portrait-i1.png", "groupe.png"], droits_confirmes="oui"),
    lambda: server.visages_suggerer("groupe.png"),
])
def test_droits_non_confirmes_aucun_calcul(scene, appel):
    assert "Droits non confirmés" in appel()["erreur"]
    assert scene.moteur.requetes == []


def test_demandes_invalides_refusees_avant_le_calcul(scene, tmp_path):
    dehors = tmp_path / "dehors.png"
    dehors.write_bytes((scene.config.data_dir / "album.png").read_bytes())
    for photos in (["groupe.png"], ["groupe.png", "groupe.png"], ["groupe.png", "absente.png"],
                   ["groupe.png", str(dehors)], ["groupe.png", "https://exemple.invalid/a.png"],
                   ["groupe.png"] * 13):
        assert "erreur" in server.visages_comparer(photos, droits_confirmes=True), photos
    assert "erreur" in server.visages_suggerer(str(dehors), droits_confirmes=True)
    assert "erreur" in server.visages_suggerer("groupe.png", droits_confirmes=True, limite=0)
    assert scene.moteur.requetes == []


def test_modeles_ou_galerie_non_configures(scene):
    config = scene.config
    scene.app.config = replace(config, visages_detection=None)
    assert "GENEALOGISTE_VISAGES_DETECTION" in server.visages_comparer(["album.png", "groupe.png"],
                                                                       droits_confirmes=True)["erreur"]
    scene.app.config = replace(config, visages_cle=None)
    assert "GENEALOGISTE_VISAGES_CLE" in server.visages_suggerer("groupe.png", droits_confirmes=True)["erreur"]
    scene.app.config = replace(config, visages_moteur="inconnu")
    assert "Moteur inconnu" in server.visages_comparer(["album.png", "groupe.png"], droits_confirmes=True)["erreur"]
    scene.app.config = replace(config, backend="gramps")
    assert "backend fichier" in server.visages_suggerer("groupe.png", droits_confirmes=True)["erreur"]
    assert scene.moteur.requetes == []


def test_panne_du_moteur_rendue_en_erreur(scene, monkeypatch):
    def panne(requete, **options):
        raise RuntimeError("Bibliothèques du moteur absentes : installer l'option « visages »")

    monkeypatch.setattr("genealogiste_mcp.visages_outils.executer", panne)
    monkeypatch.setattr("genealogiste_mcp.visages_comparer.executer", panne)
    scene.constituer_galerie()
    assert "installer l'option" in server.visages_comparer(["album.png", "groupe.png"], droits_confirmes=True)["erreur"]
    assert "installer l'option" in server.visages_suggerer("groupe.png", droits_confirmes=True)["erreur"]


def test_vivant_apparu_apres_identification_ecarte_des_candidats(scene, monkeypatch):
    scene.constituer_galerie()
    monkeypatch.setattr("genealogiste_mcp.visages_revue.is_living",
                        lambda arbre, personne: {"vivant": personne.id == "I1"})
    reponse = server.visages_suggerer("groupe.png", droits_confirmes=True)
    assert reponse["galerie"] == {"personnes": 1, "portraits": 1}
    assert {c["personne"] for visage in reponse["visages"] for c in visage["candidats"]} == {"I3"}


def test_ecriture_interdite_refuse_les_deux_outils():
    from genealogiste_mcp import outils

    assert all(outils.branche_ecriture(nom, {}) for nom in ("visages_comparer", "visages_suggerer"))
    assert visages_outils.CANDIDATS_MAX == 20


# --- Lots : un dossier ou une liste en un seul appel ------------------------------------------------------------

def bruit(chemin, graine: str) -> None:
    points = random.Random(graine).randbytes(12 * 9)
    Image.frombytes("L", (12, 9), points).resize((120, 90), Image.Resampling.NEAREST).save(chemin)


def test_dossier_entier_en_un_appel_extrait_borne(scene, monkeypatch):
    # les clichés de la scène sont des aplats, tous « copies » les uns des autres pour la signature visuelle
    monkeypatch.setattr(visages_outils, "quasi_doublon", lambda a, b: False)
    (scene.config.data_dir / "notes.txt").write_text("pas une image")
    (scene.config.data_dir / "abimee.png").write_bytes(b"pas une image")
    avant = etat_prive(scene)
    reponse = server.visages_comparer_dossier(".", droits_confirmes=True, paires=3, voisins=1)
    assert [photo["fichier"] for photo in reponse["photos"]] == ["album.png", "groupe.png", "portrait-i1.png",
                                                                 "portrait-i3.png"]
    assert [photo["visages"] for photo in reponse["photos"]] == [1, 4, 1, 1]
    assert [ignoree["fichier"] for ignoree in reponse["ignorees"]] == ["abimee.png"]
    # 7 visages : 21 paires, moins les 6 internes au groupe
    assert reponse["paires_total"] == 15 and len(reponse["paires"]) == 3
    assert (reponse["paires"][0]["a"], reponse["paires"][0]["b"], reponse["paires"][0]["similarite"]) == ("1.1", "2.4", 1.0)
    voisins = {visage["visage"]: visage["voisins"] for visage in reponse["visages"]}
    assert all(len(liste) == 1 for liste in voisins.values())
    assert voisins["3.1"][0]["visage"] == "2.1" and voisins["2.4"][0]["visage"] == "1.1"
    assert any("Extrait : 3 paires sur 15" in ligne for ligne in reponse["avertissements"])
    sans_donnee_biometrique(reponse)
    assert etat_prive(scene) == avant and scene.tentatives == []
    scene.verifier_originaux()


def test_dossier_copies_ecartees_sous_dossiers_et_bornes(scene, tmp_path):
    lot = scene.config.data_dir / "lot"
    (lot / "sous").mkdir(parents=True)
    (lot / ".cache").mkdir()
    for nom in ("album.png", "groupe.png"):
        bruit(lot / nom, nom)
    (lot / "sous" / "album.png").write_bytes((lot / "album.png").read_bytes())
    (lot / ".cache" / "groupe.png").write_bytes((scene.config.data_dir / "groupe.png").read_bytes())
    assert len(server.visages_comparer_dossier("lot", droits_confirmes=True)["photos"]) == 2
    reponse = server.visages_comparer_dossier("lot", droits_confirmes=True, recursif=True)
    assert [photo["fichier"] for photo in reponse["photos"]] == ["album.png", "groupe.png", "sous/album.png"]
    assert reponse["copies"] == [[1, 3]] and reponse["paires_total"] == 8
    assert not [paire for paire in reponse["paires"] if {paire["a"][0], paire["b"][0]} == {"1", "3"}]
    requetes = len(scene.moteur.requetes)
    for appel in (lambda: server.visages_comparer_dossier("lot"),
                  lambda: server.visages_comparer_dossier("absent", droits_confirmes=True),
                  lambda: server.visages_comparer_dossier(str(tmp_path), droits_confirmes=True),
                  lambda: server.visages_comparer_dossier("lot/sous", droits_confirmes=True),
                  lambda: server.visages_comparer_dossier("lot", droits_confirmes=True, paires=201),
                  lambda: server.visages_comparer_dossier("lot", droits_confirmes=True, voisins=-1)):
        assert "erreur" in appel()
    assert len(scene.moteur.requetes) == requetes


def test_dossier_trop_volumineux_refuse_avant_le_calcul(scene, monkeypatch):
    monkeypatch.setattr(visages_outils, "LOT_MAX", 3)
    assert "3 au plus" in server.visages_comparer_dossier(".", droits_confirmes=True)["erreur"]
    assert scene.moteur.requetes == []


def test_suggerer_une_liste_en_un_appel(scene):
    scene.constituer_galerie()
    (scene.config.data_dir / "abimee.png").write_bytes(b"pas une image")
    avant = etat_prive(scene)
    reponse = server.visages_suggerer(photos=["groupe.png", "abimee.png", "album.png", "portrait-i1.png"],
                                      droits_confirmes=True, limite=1)
    assert [photo["fichier"] for photo in reponse["photos"]] == ["groupe.png", "abimee.png", "album.png",
                                                                 "portrait-i1.png"]
    assert "erreur" in reponse["photos"][1] and "visages" not in reponse["photos"][1]
    assert reponse["photos"][0]["visages"][0]["candidats"][0]["personne"] == "I1"
    # un portrait de la galerie n'est pas comparé à lui-même
    assert [c["personne"] for c in reponse["photos"][3]["visages"][0]["candidats"]] == ["I3"]
    assert reponse["galerie"] == {"personnes": 2, "portraits": 2}
    sans_donnee_biometrique(reponse)
    assert etat_prive(scene) == avant
    assert "erreur" in server.visages_suggerer(droits_confirmes=True)
    assert "erreur" in server.visages_suggerer("groupe.png", photos=["album.png"], droits_confirmes=True)
    assert "erreur" in server.visages_suggerer(photos=["groupe.png", "groupe.png"], droits_confirmes=True)
