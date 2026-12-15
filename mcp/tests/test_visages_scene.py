"""Scène de groupe de bout en bout sur `app_famille`, sans moteur ni affichage (#453, critères 2, 3 et 5)."""

import json
import re
from dataclasses import replace

import pytest
from PIL import Image
from visages_faux import (
    CADRE_A,
    CADRE_B,
    CADRE_B_CORRIGE,
    CADRE_C,
    CADRE_D,
    CADRE_PORTRAIT,
    ESPACE,
    MARGE,
    SEUIL,
    creer_scene,
    isolation_disponible,
    valeurs_sensibles,
)

from genealogiste_mcp.tree.proposals import ProposalError, Proposals
from genealogiste_mcp.visages import identifiant_zone
from genealogiste_mcp.visages_git import TreeStoreSansReseau
from genealogiste_mcp.visages_interface import ChoixRevue, motif_abstention, texte_candidat
from genealogiste_mcp.visages_parcours import regrouper_inconnus, revoir_groupes
from genealogiste_mcp.visages_rattachement import appliquer_rattachement, proposer_rattachement
from genealogiste_mcp.visages_revue import enregistrer_decision


@pytest.fixture
def scene(app_famille, tmp_path, monkeypatch):
    return creer_scene(app_famille, tmp_path, monkeypatch)


def revue_du_groupe(scene):
    """Corrige un cadre, valide deux identités, rejette une suggestion et laisse un inconnu."""
    galerie = scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    scene.reponses = {
        CADRE_A: ChoixRevue("I1", "accepte", "ressemblance avec le portrait légendé"),
        CADRE_B: ChoixRevue("I2", "accepte", "nommée au dos du tirage", True, CADRE_B_CORRIGE),
        CADRE_C: ChoixRevue("I3", "rejete", "trop âgé pour ce cliché"),
        CADRE_D: None,
    }
    assert scene.revoir("O1", photo, zones) == 3
    return galerie, photo, {zone.cadre: zone.identifiant for zone in zones}


def test_scene_de_groupe_regions_identites_rejet_et_inconnu(scene):
    galerie, photo, zones = revue_du_groupe(scene)
    registre = scene.registre
    assert [c.personne for c in scene.presentes[CADRE_A]] == ["I1", "I3"]
    assert [c.personne for c in scene.presentes[CADRE_C]] == ["I3", "I1"]

    premiere = registre.choix_actuel(zones[CADRE_A], photo.empreinte, "I1")
    assert (premiere.choix, premiere.cadre, premiere.media) == ("accepte", CADRE_A, "O1")
    assert premiere.references == (galerie["I1"],) and premiere.score > SEUIL
    assert json.loads(premiere.parametres)["metrique"] == "moyenne_cosinus"

    zone_corrigee = identifiant_zone(photo.empreinte, CADRE_B_CORRIGE)
    seconde = registre.choix_actuel(zone_corrigee, photo.empreinte, "I2")
    assert (seconde.choix, seconde.cadre, seconde.score, seconde.references) == ("accepte", CADRE_B_CORRIGE, None, ())
    assert registre.choix_actuel(zones[CADRE_B], photo.empreinte, "I2") is None

    refus = registre.choix_actuel(zones[CADRE_C], photo.empreinte, "I3")
    assert refus.choix == "rejete" and registre.personnes_rejetees(zones[CADRE_C], photo.empreinte) == {"I3"}

    assert not [d for d in registre.historique() if d.zone == zones[CADRE_D]]
    acceptees = {(d.zone, d.personne) for d in registre.historique()
                 if d.empreinte_photo == photo.empreinte and d.choix == "accepte"}
    assert acceptees == {(zones[CADRE_A], "I1"), (zone_corrigee, "I2")}
    scene.verifier_originaux()


def test_scene_de_groupe_rattachement_des_seules_identites_validees(scene, caplog):
    if not isolation_disponible():
        pytest.skip("espaces réseau Linux indisponibles")
    _, photo, zones = revue_du_groupe(scene)
    app = scene.app
    backend = Proposals(TreeStoreSansReseau(app.config.data_dir), app.config.proposals_dir,
                        app.config.exiger_source, app.config.media_reference)
    dernier = {(d.zone, d.personne): d for d in scene.registre.historique() if d.empreinte_photo == photo.empreinte}
    identifications = sorted((d.zone, d.personne) for d in dernier.values() if d.choix == "accepte")
    assert [personne for _, personne in identifications] in (["I1", "I2"], ["I2", "I1"])
    liens_avant = {p.id: list(p.medias) for p in app.store.load().personnes.values()}
    proposition = proposer_rattachement(app.config, backend, scene.registre, "O1", identifications,
                                        justification="Identifications revues localement", **scene.droits)
    assert {p.id: list(p.medias) for p in app.store.load().personnes.values()} == liens_avant
    assert re.search(r"O1", proposition["diff"])

    enregistrement = json.loads(backend.tokens._path(proposition["jeton"]).read_text(encoding="utf-8"))
    texte = json.dumps(enregistrement, ensure_ascii=False)
    assert not [valeur for valeur in valeurs_sensibles() if valeur in texte]
    garde = enregistrement["garde_visage"]
    assert set(garde) == {"photo", "photo_sha256", "registre", "registre_sha256", "reference_media", "racines",
                          "media", "identifications"}
    assert not re.search(r"vecteur|valeurs|score|cadre|chercheuse|légende|ressemblance", texte)

    resultat = appliquer_rattachement(app.config, backend, scene.registre, proposition["jeton"], accord=True)
    assert resultat["ecrit"] and "provenance_erreur" not in resultat
    liens = {p.id: list(p.medias) for p in app.store.load().personnes.values()}
    assert liens["I1"] == ["O1"] and liens["I2"] == ["O1"]
    assert all(not medias for personne, medias in liens.items() if personne not in {"I1", "I2"})
    scene.verifier_originaux()

    tracee = scene.registre.choix_actuel(zones[CADRE_A], photo.empreinte, "I1")
    assert tracee.commit == resultat["commit"]
    assert (tracee.cadre, tracee.justification, tracee.auteur, tracee.media) == (
        CADRE_A, "ressemblance avec le portrait légendé", "chercheuse", "O1")
    journal_git = backend.store._git("log", "-1", "--format=%H%n%B", resultat["commit"])
    assert journal_git.startswith(resultat["commit"]) and proposition["jeton"] in journal_git
    assert not re.search(r"score|cosinus|\d\.\d{4}", journal_git)
    assert not [valeur for valeur in valeurs_sensibles() if valeur in journal_git + caplog.text]

    with pytest.raises(ProposalError, match="ne modifie rien"):
        proposer_rattachement(app.config, backend, scene.registre, "O1", identifications,
                              justification="rejeu", **scene.droits)
    assert {p.id: list(p.medias) for p in app.store.load().personnes.values()} == liens


def test_rejeu_partiel_sans_doublon(scene):
    if not isolation_disponible():
        pytest.skip("espaces réseau Linux indisponibles")
    _, photo, zones = revue_du_groupe(scene)
    app = scene.app
    backend = Proposals(TreeStoreSansReseau(app.config.data_dir), app.config.proposals_dir,
                        app.config.exiger_source, app.config.media_reference)
    premiere = [(zones[CADRE_A], "I1")]
    toutes = [*premiere, (identifiant_zone(photo.empreinte, CADRE_B_CORRIGE), "I2")]
    for identifications in (premiere, toutes):
        proposition = proposer_rattachement(app.config, backend, scene.registre, "O1", identifications,
                                            justification="Identifications revues localement", **scene.droits)
        assert appliquer_rattachement(app.config, backend, scene.registre, proposition["jeton"],
                                      accord=True)["ecrit"]
    arbre = app.store.load()
    assert arbre.personnes["I1"].medias == ["O1"] and arbre.personnes["I2"].medias == ["O1"]
    assert app.store.text().count("@O1@") == 3


def test_scores_contexte_incertitude_et_abstention_separes(scene):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    assert scene.revoir("O1", photo, zones) == 0
    sans_date = {cadre: [(c.personne, c.score) for c in candidats] for cadre, candidats in scene.presentes.items()}
    assert all(not c.contexte for candidats in scene.presentes.values() for c in candidats)
    historique = scene.registre.historique()

    assert scene.revoir("O1", photo, zones, prise_de_vue=(1900, 1905)) == 0
    assert {cadre: [(c.personne, c.score) for c in candidats]
            for cadre, candidats in scene.presentes.items()} == sans_date
    premier, second = scene.presentes[CADRE_A]
    assert premier.personne == "I1" and -1 <= premier.score <= 1
    assert premier.contexte == ("prise de vue postérieure au décès, portrait post mortem possible",)
    assert second.personne == "I3" and second.contexte == ()
    assert scene.registre.historique() == historique

    texte = texte_candidat(premier, SEUIL, MARGE)
    assert f"{premier.score:.4f}" in texte and "%" not in texte
    score, contexte = texte.split(" Contexte chronologique, sans effet sur le score : ")
    assert "postérieure au décès" in contexte and "décès" not in score
    assert "Contexte" not in texte_candidat(second, SEUIL, MARGE)

    def scores(cadre):
        return [c.score for c in scene.presentes[cadre]]

    assert motif_abstention(scores(CADRE_A), SEUIL, MARGE) == ""
    assert "Aucun candidat au-dessus du seuil" in motif_abstention(scores(CADRE_D), SEUIL, MARGE)
    assert "Aucun candidat au-dessus du seuil" in motif_abstention([], SEUIL, MARGE)
    assert "Marge insuffisante" in motif_abstention(scores(CADRE_B), 0.5, MARGE)
    assert len(scores(CADRE_B)) == 2 and len(scores(CADRE_D)) == 2


def test_choix_indetermine_enregistre_sans_alimenter_la_galerie(scene):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_A: ChoixRevue("I1", "indetermine", "tirage trop flou")}
    assert scene.revoir("O1", photo, zones) == 1
    decision = scene.registre.choix_actuel(zones[0].identifiant, photo.empreinte, "I1")
    assert decision.choix == "indetermine" and decision.score is not None
    album, zones_album = scene.analyser("O4")
    scene.reponses = {}
    scene.revoir("O4", album, zones_album)
    sources = {c.photo.empreinte for c in scene.presentes[CADRE_PORTRAIT]}
    assert photo.empreinte not in sources and len(sources) == 2


def test_refus_et_scission_persistent_apres_reindexation(scene, monkeypatch):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    _, zones_album = scene.analyser("O4")
    inconnus = {zones[3].identifiant, zones_album[0].identifiant}
    scene.reponses = {CADRE_C: ChoixRevue("I3", "rejete", "trop âgé pour ce cliché")}
    assert scene.revoir("O1", photo, zones) == 1
    options = dict(seuil=SEUIL, minimum=2, **scene.droits)
    groupes, _ = regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE, **options)
    assert set(groupes[0]) == inconnus
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.revoir_groupe",
                        lambda apercus: [(apercus[0][0], apercus[1][0])])
    assert revoir_groupes(scene.config, scene.arbre, scene.registre, scene.index, ESPACE, **options) == 1
    historique = scene.registre.historique()

    assert scene.index.purger() == 7
    nouvel_espace = replace(ESPACE, empreinte_modele="f" * 64)
    scene.moteur.espace = nouvel_espace
    for media in ("O2", "O3", "O4"):
        scene.analyser(media)
    photo, nouvelles = scene.analyser("O1")
    assert [z.identifiant for z in nouvelles] == [z.identifiant for z in zones]
    assert nouvelles[0].vecteur.espace == nouvel_espace
    assert scene.index.lister(ESPACE) == [] and len(scene.index.lister(nouvel_espace)) == 7

    scene.reponses = {}
    assert scene.revoir("O1", photo, nouvelles) == 0
    assert [c.personne for c in scene.presentes[CADRE_A]] == ["I1", "I3"]
    assert [c.personne for c in scene.presentes[CADRE_C]] == ["I1"]
    groupes, isoles = regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, nouvel_espace,
                                         **options)
    assert not any(inconnus <= set(groupe) for groupe in groupes) and inconnus <= set(isoles)
    assert scene.registre.historique() == historique


def test_aucune_hypothese_automatique_dans_la_galerie(scene, monkeypatch):
    for media in ("O2", "O3", "O4"):
        scene.analyser(media)
    photo, zones = scene.analyser("O1")
    assert scene.revoir("O1", photo, zones) == 0
    assert all(candidats == [] for candidats in scene.presentes.values()) and len(scene.presentes) == 4

    options = dict(seuil=SEUIL, minimum=2, **scene.droits)
    groupes, _ = regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE, **options)
    assert groupes
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.revoir_groupe", lambda apercus: [])
    assert revoir_groupes(scene.config, scene.arbre, scene.registre, scene.index, ESPACE, **options) == 0
    assert scene.registre.historique() == []

    portrait, zones_portrait = scene.analyser("O2")
    for choix in ("indetermine", "rejete"):
        enregistrer_decision(scene.registre, portrait, CADRE_PORTRAIT, "I1", choix, "chercheuse", "doute",
                             media="O2")
        assert scene.revoir("O1", photo, zones) == 0
        assert all(candidats == [] for candidats in scene.presentes.values())

    scene.registre.purger(tout=True)
    scene.identifier_portrait("O2", "I1")
    scene.reponses = {CADRE_B: ChoixRevue("I2", "accepte", "nommée au dos", True, CADRE_B_CORRIGE)}
    assert scene.revoir("O1", photo, zones) == 1
    assert [c.personne for c in scene.presentes[CADRE_A]] == ["I1"]
    album, zones_album = scene.analyser("O4")
    scene.reponses = {}
    assert scene.revoir("O4", album, zones_album) == 0
    candidats = scene.presentes[CADRE_PORTRAIT]
    assert [c.personne for c in candidats] == ["I1"]
    assert candidats[0].photo.empreinte == portrait.empreinte
    assert len(scene.registre.historique()) == 2


def test_reference_remplacee_ou_revoquee_retiree_de_la_galerie(scene):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    scene.revoir("O1", photo, zones)
    assert [c.personne for c in scene.presentes[CADRE_A]] == ["I1", "I3"]
    Image.new("L", (200, 60), 250).save(scene.config.data_dir / "portrait-i1.png")
    scene.revoir("O1", photo, zones)
    assert [c.personne for c in scene.presentes[CADRE_A]] == ["I3"]
    portrait, _ = scene.analyser("O3")
    enregistrer_decision(scene.registre, portrait, CADRE_PORTRAIT, "I3", "rejete", "chercheuse", "légende erronée",
                         media="O3")
    scene.revoir("O1", photo, zones)
    assert scene.presentes[CADRE_A] == []
