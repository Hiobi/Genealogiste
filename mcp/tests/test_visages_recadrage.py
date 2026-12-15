"""Cadre corrigé recalculé et visage manqué ajouté à la main (#453, critère 2).

Le relecteur corrige une région ou en trace une nouvelle ; le calcul local isolé en tire un vecteur du même
espace, sans quoi seule l'identification manuelle reste possible. Les originaux ne changent jamais.
"""

import json
from datetime import datetime

import pytest
from visages_faux import (
    CADRE_A,
    CADRE_B,
    CADRE_B_CORRIGE,
    CADRE_C,
    ESPACE,
    SEUIL,
    creer_scene,
    isolation_disponible,
)

import genealogiste_mcp.visages as visages
from genealogiste_mcp.tree.proposals import Proposals
from genealogiste_mcp.visages import Region, Vecteur, identifiant_zone, recouvrement
from genealogiste_mcp.visages_git import TreeStoreSansReseau
from genealogiste_mcp.visages_interface import ChoixRevue, texte_cadre_corrige
from genealogiste_mcp.visages_parcours import regrouper_inconnus, zone_du_cadre
from genealogiste_mcp.visages_rattachement import proposer_rattachement

CADRE_MANQUE = (150, 5, 40, 40)
RECALCULER = ChoixRevue("", "recalculer", "", False, CADRE_B_CORRIGE)


@pytest.fixture
def scene(app_famille, tmp_path, monkeypatch):
    return creer_scene(app_famille, tmp_path, monkeypatch)


def propositions(scene):
    if not isolation_disponible():
        pytest.skip("espaces réseau Linux indisponibles")
    config = scene.config
    return Proposals(TreeStoreSansReseau(config.data_dir), config.proposals_dir, config.exiger_source,
                     config.media_reference)


def recalcul(scene, media="O1"):
    """Ce que fait le lanceur : relancer l'analyse avec le cadre et rendre la zone correspondante."""
    def recalculer(cadre):
        photo, zones = scene.analyser(media, cadres=[cadre])
        return zone_du_cadre(photo, zones, cadre)
    return recalculer


# --- Analyse avec cadres tracés à la main --------------------------------------------------------------------


def test_cadre_ajoute_recoit_un_vecteur_indexe_et_date(scene):
    scene.moteur.cadres[CADRE_MANQUE] = [0.6, 0.8]
    photo, zones = scene.analyser("O1", cadres=[CADRE_MANQUE, CADRE_MANQUE])
    assert scene.moteur.requetes[-1]["cadres"] == [CADRE_MANQUE]
    assert [zone.manuelle for zone in zones] == [False] * 4 + [True]
    ajoutee = zones[-1]
    assert ajoutee.cadre == CADRE_MANQUE and ajoutee.confiance_detection is None
    assert ajoutee.identifiant == identifiant_zone(photo.empreinte, CADRE_MANQUE)
    assert scene.index.lire(ajoutee.identifiant, ESPACE) == Vecteur(ESPACE, (0.6, 0.8))
    metas = {zone: meta for zone, _, meta in scene.index.lister(ESPACE)}
    assert metas[ajoutee.identifiant]["cadre"] == list(CADRE_MANQUE)
    assert all(datetime.fromisoformat(meta["calcule"]).tzinfo is not None for meta in metas.values())
    scene.verifier_originaux()


def test_cadre_sans_vecteur_reste_hors_index(scene):
    photo, zones = scene.analyser("O1", cadres=[CADRE_MANQUE])
    assert zones[-1].manuelle and zones[-1].vecteur is None
    assert len(scene.index.lister(ESPACE)) == 4
    assert scene.index.lire(zones[-1].identifiant, ESPACE) is None


def test_cadre_identique_a_une_detection_non_duplique(scene):
    scene.moteur.cadres[CADRE_A] = [0.0, 1.0]
    photo, zones = scene.analyser("O1", cadres=[CADRE_A])
    assert len(zones) == 4 and not zones[0].manuelle
    assert zone_du_cadre(photo, zones, CADRE_A).vecteur == zones[0].vecteur != Vecteur(ESPACE, (0.0, 1.0))


@pytest.mark.parametrize("cadre", [(190, 10, 30, 30), (-1, 0, 5, 5), (0, 0, 0, 5), (1.0, 2, 3, 4), (1, 2, 3)])
def test_cadre_hors_photographie_refuse_avant_tout_calcul(scene, cadre):
    with pytest.raises(ValueError, match="Cadre hors de la photographie"):
        scene.analyser("O1", cadres=[cadre])
    assert scene.moteur.requetes == [] and scene.index.lister(ESPACE) == []


def test_reponse_incoherente_du_calcul_refusee(scene, monkeypatch):
    def tronque(requete):
        return scene.moteur(requete) | {"cadres": []}

    monkeypatch.setattr("genealogiste_mcp.visages_parcours.executer", tronque)
    with pytest.raises(ValueError, match="incohérente"):
        scene.analyser("O1", cadres=[CADRE_MANQUE])
    assert scene.index.lister(ESPACE) == []


def test_zone_du_cadre_absent(scene):
    photo, zones = scene.analyser("O1")
    with pytest.raises(ValueError, match="absent"):
        zone_du_cadre(photo, zones, CADRE_MANQUE)


# --- Revue : recalcul d'un cadre corrigé ---------------------------------------------------------------------


def test_cadre_corrige_recalcule_puis_compare_et_accepte(scene):
    galerie = scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    ancienne = zones[1].identifiant
    scene.moteur.cadres[CADRE_B_CORRIGE] = [0.999, 0.02]  # le bon cadre ressemble nettement au portrait de I1
    scene.reponses = {CADRE_B: [RECALCULER],
                      CADRE_B_CORRIGE: ChoixRevue("I1", "accepte", "ressemblance une fois le cadre corrigé")}
    assert scene.revoir("O1", photo, [zones[1]], recalculer=recalcul(scene)) == 1

    assert scene.informations[CADRE_B] == (True, "")
    assert scene.informations[CADRE_B_CORRIGE] == (True, "Cadre tracé à la main, vecteur recalculé. ")
    assert [c.personne for c in scene.presentes[CADRE_B_CORRIGE]] == ["I1", "I3"]
    corrigee = identifiant_zone(photo.empreinte, CADRE_B_CORRIGE)
    decision = scene.registre.choix_actuel(corrigee, photo.empreinte, "I1")
    assert (decision.choix, decision.cadre, decision.media) == ("accepte", CADRE_B_CORRIGE, "O1")
    assert decision.score > SEUIL and decision.references == (galerie["I1"],)
    assert json.loads(decision.parametres)["espace"]["moteur"] == ESPACE.moteur
    # Le vecteur du mauvais cadre disparaît, celui du cadre corrigé le remplace.
    assert scene.index.lire(ancienne, ESPACE) is None
    assert scene.index.lire(corrigee, ESPACE) == Vecteur(ESPACE, (0.999, 0.02))
    scene.verifier_originaux()


def test_identite_du_cadre_initial_revoquee_par_la_correction(scene):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    ancienne = zones[1].identifiant
    scene.reponses = {CADRE_B: ChoixRevue("I2", "accepte", "nommée au dos du tirage", True, CADRE_B)}
    assert scene.revoir("O1", photo, [zones[1]]) == 1
    scene.moteur.cadres[CADRE_B_CORRIGE] = [0.999, 0.02]
    scene.reponses = {CADRE_B: [RECALCULER],
                      CADRE_B_CORRIGE: ChoixRevue("I2", "accepte", "même personne, cadre resserré", True,
                                                  CADRE_B_CORRIGE)}
    assert scene.revoir("O1", photo, [zones[1]], recalculer=recalcul(scene)) == 1
    corrigee = identifiant_zone(photo.empreinte, CADRE_B_CORRIGE)
    assert scene.registre.choix_actuel(ancienne, photo.empreinte, "I2").choix == "indetermine"
    assert scene.registre.choix_actuel(corrigee, photo.empreinte, "I2").choix == "accepte"
    # Le rattachement ne connaît plus que le cadre corrigé.
    with pytest.raises(ValueError, match="pas acceptée"):
        proposer_rattachement(scene.config, propositions(scene), scene.registre, "O1",
                              [(ancienne, "I2")], justification="rejeu de l'ancien cadre", **scene.droits)


def test_rejet_sur_cadre_recalcule_persiste_apres_reindexation(scene):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    scene.moteur.cadres[CADRE_B_CORRIGE] = [0.999, 0.02]
    scene.reponses = {CADRE_B: [RECALCULER],
                      CADRE_B_CORRIGE: ChoixRevue("I1", "rejete", "implantation des cheveux différente")}
    assert scene.revoir("O1", photo, [zones[1]], recalculer=recalcul(scene)) == 1
    # Un rejet ne révoque rien : le cadre initial garde son vecteur.
    assert scene.index.lire(zones[1].identifiant, ESPACE) is not None

    scene.index.purger()
    photo, zones = scene.analyser("O1", cadres=[CADRE_B_CORRIGE])
    scene.reponses = {}
    assert scene.revoir("O1", photo, [zones[-1]]) == 0
    assert [c.personne for c in scene.presentes[CADRE_B_CORRIGE]] == []  # galerie vidée par la purge
    scene.constituer_galerie()
    assert scene.revoir("O1", photo, [zones[-1]]) == 0
    assert [c.personne for c in scene.presentes[CADRE_B_CORRIGE]] == ["I3"]


def test_cadre_recalcule_sans_vecteur_identification_manuelle_seule(scene):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_B: [RECALCULER],
                      CADRE_B_CORRIGE: ChoixRevue("I2", "accepte", "nommée au dos du tirage", True, CADRE_B_CORRIGE)}
    assert scene.revoir("O1", photo, [zones[1]], recalculer=recalcul(scene)) == 1
    assert scene.presentes[CADRE_B_CORRIGE] == []
    assert "identification manuelle uniquement" in scene.informations[CADRE_B_CORRIGE][1]
    decision = scene.registre.choix_actuel(identifiant_zone(photo.empreinte, CADRE_B_CORRIGE), photo.empreinte, "I2")
    assert (decision.choix, decision.score, decision.moteur, decision.references) == ("accepte", None, "", ())


def test_fermeture_apres_recalcul_ne_decide_rien(scene):
    photo, zones = scene.analyser("O1")
    scene.moteur.cadres[CADRE_B_CORRIGE] = [0.999, 0.02]
    scene.reponses = {CADRE_B: [RECALCULER], CADRE_B_CORRIGE: None}
    assert scene.revoir("O1", photo, [zones[1]], recalculer=recalcul(scene)) == 0
    assert scene.registre.historique() == []
    assert scene.index.lire(zones[1].identifiant, ESPACE) is not None


def test_recalcul_refuse_sans_fonction_ou_sans_nouveau_cadre(scene):
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_B: [RECALCULER]}
    with pytest.raises(ValueError, match="Recalcul indisponible"):
        scene.revoir("O1", photo, [zones[1]])
    assert scene.informations[CADRE_B] == (False, "")
    scene.reponses = {CADRE_B: [ChoixRevue("", "recalculer", "", False, CADRE_B)]}
    with pytest.raises(ValueError, match="Recalcul indisponible"):
        scene.revoir("O1", photo, [zones[1]], recalculer=recalcul(scene))
    assert scene.registre.historique() == []


def test_zone_recalculee_incompatible_refusee(scene):
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_B: [RECALCULER]}
    with pytest.raises(ValueError, match="incompatible"):
        scene.revoir("O1", photo, [zones[1]], recalculer=lambda cadre: zones[2])
    assert scene.registre.historique() == []


def test_photographie_remplacee_avant_recalcul(scene):
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_B: [RECALCULER]}
    appels = []
    (scene.config.data_dir / "groupe.png").write_bytes((scene.config.data_dir / "album.png").read_bytes())
    with pytest.raises(ValueError, match="a changé"):
        scene.revoir("O1", photo, [zones[1]], recalculer=appels.append)
    assert appels == []


# --- Revue : visage manqué par le détecteur ------------------------------------------------------------------


def test_visage_manque_ajoute_compare_valide_et_rattachable(scene):
    galerie = scene.constituer_galerie()
    scene.moteur.cadres[CADRE_MANQUE] = [0.03, 0.999]
    photo, zones = scene.analyser("O1", cadres=[CADRE_MANQUE])
    scene.reponses = {CADRE_MANQUE: ChoixRevue("I3", "accepte", "même visage que le portrait légendé")}
    assert scene.revoir("O1", photo, [zones[-1]]) == 1
    assert scene.informations[CADRE_MANQUE][1] == "Cadre tracé à la main, vecteur recalculé. "
    assert [c.personne for c in scene.presentes[CADRE_MANQUE]] == ["I3", "I1"]
    decision = scene.registre.choix_actuel(zones[-1].identifiant, photo.empreinte, "I3")
    assert decision.score > SEUIL and decision.references == (galerie["I3"],)
    proposition = proposer_rattachement(scene.config, propositions(scene), scene.registre, "O1",
                                         [(zones[-1].identifiant, "I3")], justification="visage ajouté à la main",
                                         **scene.droits)
    assert "I3" in proposition["diff"]
    scene.verifier_originaux()


def test_visage_ajoute_sans_identite_reste_inconnu_et_groupable(scene):
    scene.moteur.cadres[CADRE_MANQUE] = [-0.61, -0.79]  # proche du visage inconnu de l'album
    photo, zones = scene.analyser("O1", cadres=[CADRE_MANQUE])
    scene.analyser("O4")
    scene.reponses = {}
    assert scene.revoir("O1", photo, zones) == 0 and scene.registre.historique() == []
    groupes, isoles = regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE,
                                    seuil=0.99, minimum=2, **scene.droits)
    # Le visage ajouté est traité comme tout inconnu : groupé ou isolé, jamais écarté ni nommé.
    assert zones[-1].identifiant in {zone for groupe in groupes for zone in groupe} | set(isoles)


# --- Adaptateurs et processus isolé --------------------------------------------------------------------------


def test_recouvrement():
    assert recouvrement((0, 0, 10, 10), (0, 0, 10, 10)) == 1
    assert recouvrement((0, 0, 10, 10), (10, 0, 10, 10)) == 0
    assert recouvrement((0, 0, 10, 10), (5, 0, 10, 10)) == pytest.approx(1 / 3)


def test_region_factice_des_cadres_valide():
    assert Region(1.0, 2.0, 3.0, 4.0, (0.0,) * 10, None).confiance is None
    assert visages.RECOUVREMENT_CADRE == 0.3


def test_texte_du_cadre_corrige():
    assert "recalculer pour comparer" in texte_cadre_corrige(True)
    assert "Identification manuelle uniquement" in texte_cadre_corrige(False)
    assert CADRE_C  # scène partagée


# --- Lanceur -------------------------------------------------------------------------------------------------


def lancer(scene, monkeypatch, tmp_path, *arguments):
    import sys

    from genealogiste_mcp import visages_cli
    from genealogiste_mcp.visages_cli import creer_cle

    cle = tmp_path / "cle-lanceur"
    creer_cle(cle)
    prive = tmp_path / "prive-lanceur"
    prive.mkdir(mode=0o700)
    monkeypatch.setattr(visages_cli, "load_config", lambda: scene.config)
    monkeypatch.setattr(visages_cli, "verifier_environnement_graphique", lambda: None)
    reponses = iter(["oui", "fonds autorisé", "chercheuse", "non"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(reponses))
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages", "--media", "O1", "--yunet", "/tmp/d", "--sface", "/tmp/r",
                                     "--registre", str(prive), "--cle", str(cle), "--seuil", "0.8", "--marge", "0.1",
                                     *arguments])
    return visages_cli


def test_lanceur_ajoute_un_cadre_et_recalcule_un_cadre_corrige(scene, monkeypatch, tmp_path, capsys):
    cli = lancer(scene, monkeypatch, tmp_path, "--ajouter", "150,5,40,40")
    monkeypatch.setattr(cli, "analyser_media", lambda *a, **k: (
        scene.moteur.requetes.append(k["cadres"]) or scene.analyser("O1", cadres=k["cadres"])))
    recalculees = []

    def revue(*a, recalculer, **k):
        recalculees.append(recalculer(CADRE_B_CORRIGE))
        return 0

    monkeypatch.setattr(cli, "revoir_zones", revue)
    scene.moteur.cadres[CADRE_B_CORRIGE] = [0.999, 0.02]
    cli.main()
    demandes = [requete for requete in scene.moteur.requetes if isinstance(requete, list)]
    assert demandes == [[CADRE_MANQUE], [CADRE_MANQUE, CADRE_B_CORRIGE]]
    assert recalculees[0].cadre == CADRE_B_CORRIGE and recalculees[0].manuelle and recalculees[0].vecteur is not None
    sortie = capsys.readouterr().out
    assert "1 cadre(s) ajouté(s) sans vecteur calculable" in sortie
    assert "0.999" not in sortie and "150" not in sortie


@pytest.mark.parametrize("valeur", ["1,2,3", "a,b,c,d", "1.5,2,3,4"])
def test_lanceur_refuse_un_cadre_mal_forme(scene, monkeypatch, tmp_path, valeur):
    cli = lancer(scene, monkeypatch, tmp_path, "--ajouter", valeur)
    monkeypatch.setattr(cli, "analyser_media", lambda *a, **k: pytest.fail("analyse lancée"))
    with pytest.raises(SystemExit, match="quatre nombres entiers"):
        cli.main()


# --- Refus du registre pendant la revue ----------------------------------------------------------------------


def test_refus_du_registre_montre_une_fois_puis_autre_choix(scene):
    """Deux identités sur une zone : le motif revient dans la fenêtre, le relecteur choisit autrement."""
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_A: ChoixRevue("I1", "accepte", "légende", True, CADRE_A)}
    assert scene.revoir("O1", photo, [zones[0]]) == 1
    scene.reponses = {CADRE_A: [ChoixRevue("I2", "accepte", "autre lecture de la légende", True, CADRE_A),
                                ChoixRevue("I2", "indetermine", "légende ambiguë", True, CADRE_A)],
                      CADRE_C: ChoixRevue("I3", "accepte", "légende", True, CADRE_C)}
    assert scene.revoir("O1", photo, [zones[0], zones[2]]) == 2  # la zone suivante n'est pas perdue
    recalcul_possible, information = scene.informations[CADRE_A]
    assert information.startswith("Décision refusée : Une autre identité est déjà acceptée pour cette zone. ")
    assert scene.registre.choix_actuel(zones[0].identifiant, photo.empreinte, "I1").choix == "accepte"
    assert scene.registre.choix_actuel(zones[0].identifiant, photo.empreinte, "I2").choix == "indetermine"


def test_second_refus_d_affilee_interrompt_la_revue(scene):
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_A: ChoixRevue("I1", "accepte", "légende", True, CADRE_A)}
    assert scene.revoir("O1", photo, [zones[0]]) == 1
    scene.reponses = {CADRE_C: ChoixRevue("I1", "accepte", "même personne, pense-t-on", True, CADRE_C)}
    with pytest.raises(ValueError, match="autre zone"):
        scene.revoir("O1", photo, [zones[2]])
    assert "Décision refusée" in scene.informations[CADRE_C][1]
    assert len(scene.registre.historique()) == 1


def test_fermeture_apres_refus_passe_a_la_zone_suivante(scene):
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_A: ChoixRevue("I1", "accepte", "légende", True, CADRE_A)}
    assert scene.revoir("O1", photo, [zones[0]]) == 1
    scene.reponses = {CADRE_B: [ChoixRevue("I1", "accepte", "ressemblance", True, CADRE_B), None],
                      CADRE_C: ChoixRevue("I3", "accepte", "légende", True, CADRE_C)}
    assert scene.revoir("O1", photo, [zones[1], zones[2]]) == 1
    assert scene.registre.choix_actuel(zones[1].identifiant, photo.empreinte, "I1") is None
