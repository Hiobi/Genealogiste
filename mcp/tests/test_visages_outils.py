"""Outils MCP de reconnaissance (visages_comparer, visages_suggerer) : scène synthétique, faux moteur."""

import json
import os
from dataclasses import replace

import pytest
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
