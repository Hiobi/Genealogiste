"""Garanties du lanceur local des visages : premier démarrage, cloisonnement, purge et sorties (#453)."""

import sys
from dataclasses import replace

import pytest
from visages_faux import CADRE_A, ESPACE, creer_scene, interdire_reseau, valeurs_sensibles

from genealogiste_mcp import visages_cli
from genealogiste_mcp.visages import Vecteur, charger_photo, identifiant_zone
from genealogiste_mcp.visages_index import IndexVisages
from genealogiste_mcp.visages_interface import ChoixRevue
from genealogiste_mcp.visages_registre import Registre
from genealogiste_mcp.visages_revue import enregistrer_decision


@pytest.fixture
def scene(app_famille, tmp_path, monkeypatch):
    scene = creer_scene(app_famille, tmp_path, monkeypatch)
    monkeypatch.setattr(visages_cli, "load_config", lambda: scene.config)
    monkeypatch.setattr(visages_cli, "verifier_environnement_graphique", lambda: None)
    return scene


def lancer(monkeypatch, reponses, *arguments):
    """Exécute le lanceur avec des réponses saisies fixées ; rend les questions effectivement posées."""
    questions = []
    suite = iter(reponses)

    def saisie(question):
        questions.append(question)
        return next(suite)

    monkeypatch.setattr("builtins.input", saisie)
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages", *map(str, arguments)])
    visages_cli.main()
    return questions


def arguments_analyse(registre, cle, *autres):
    return ("--media", "O1", "--yunet", "/chemin/yunet", "--sface", "/chemin/sface", "--registre", registre,
            "--cle", cle, "--seuil", "0.8", "--marge", "0.1", *autres)


def test_premier_demarrage_sans_reseau_ni_donnee_biometrique_en_sortie(scene, tmp_path, monkeypatch, capsys, caplog):
    tentatives = interdire_reseau(monkeypatch)
    prive = tmp_path / "premier-demarrage"
    prive.mkdir(mode=0o700)
    cle = tmp_path / "cle-neuve"
    scene.reponses = {CADRE_A: ChoixRevue("I1", "accepte", "légende au dos du tirage", True, CADRE_A)}
    questions = lancer(monkeypatch, ["oui", "fonds synthétique autorisé", "chercheuse", "oui", "non"],
                       *arguments_analyse(prive, cle, "--groupes"))
    assert len(questions) == 5 and "Créer une nouvelle clé" in questions[3]
    assert tentatives == []
    assert [requete["photo"] for requete in scene.moteur.requetes] == ["groupe.png"]

    identifiant = visages_cli.identifiant_stockage(scene.config)
    assert {f.name for f in prive.iterdir()} == {identifiant + suffixe for suffixe in (".sqlite", ".fernet", ".lock")}
    assert all(f.stat().st_mode & 0o077 == 0 for f in (cle, *prive.iterdir()))
    registre = Registre(prive, identifiant, visages_cli.lire_cle(cle))
    assert [(d.personne, d.choix, d.media) for d in registre.historique()] == [("I1", "accepte", "O1")]
    assert len(IndexVisages(prive, identifiant, visages_cli.lire_cle(cle)).lister(ESPACE)) == 4

    sorties = capsys.readouterr()
    texte = sorties.out + sorties.err + caplog.text + "".join(questions)
    assert "Revue terminée : 1 décision(s) enregistrée(s)." in sorties.out
    assert "Revue des groupes terminée : 0 exclusion(s) enregistrée(s)." in sorties.out
    interdits = (*valeurs_sensibles(), "0.98", "cosinus", "MARTIN", "Jean", "légende", "I1", identifiant)
    assert not [mot for mot in interdits if mot in texte]
    scene.verifier_originaux()
    assert scene.app.store.load().personnes["I1"].medias == []


def test_refus_des_droits_avant_tout_calcul_et_toute_ecriture(scene, tmp_path, monkeypatch):
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    for reponses in (["non"], ["oui", "  "], ["oui", "fonds autorisé", ""],
                     ["oui", "fonds autorisé", "auteur", "non"]):
        with pytest.raises(SystemExit, match="Analyse annulée"):
            lancer(monkeypatch, reponses, *arguments_analyse(prive, tmp_path / "cle"))
    assert scene.moteur.requetes == [] and list(prive.iterdir()) == [] and not (tmp_path / "cle").exists()


def test_emplacements_refuses_avant_toute_question(scene, tmp_path, monkeypatch):
    interieur = scene.config.data_dir / "visages"
    interieur.mkdir(mode=0o700)
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    for registre, cle in ((interieur, tmp_path / "cle"), (prive, scene.config.data_dir / "cle"),
                          (prive, scene.config.media_dir / "cle")):
        with pytest.raises(ValueError, match="hors du dépôt, de l'arbre et des pièces"):
            assert lancer(monkeypatch, [], *arguments_analyse(registre, cle)) == []
    assert scene.moteur.requetes == []


def test_cle_absente_pour_un_registre_existant(scene, tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="Clé absente pour un registre existant"):
        lancer(monkeypatch, ["oui", "fonds autorisé", "chercheuse"],
               *arguments_analyse(scene.prive, tmp_path / "cle-perdue"))
    assert scene.moteur.requetes == [] and not (tmp_path / "cle-perdue").exists()


def test_identifiant_de_stockage_cloisonne_les_arbres(config, tmp_path):
    premier = visages_cli.identifiant_stockage(config)
    autre = visages_cli.identifiant_stockage(replace(config, data_dir=tmp_path / "autre-arbre"))
    assert premier != autre and all(len(i) == 64 and int(i, 16) >= 0 for i in (premier, autre))
    assert config.data_dir.name not in premier
    gramps = replace(config, backend="gramps", gramps_url="https://gramps.example/", gramps_user="alice")
    with pytest.raises(ValueError, match="Identifiant d'arbre"):
        visages_cli.identifiant_stockage(gramps)
    identifiants = {premier, visages_cli.identifiant_stockage(gramps, "arbre-1"),
                    visages_cli.identifiant_stockage(gramps, "arbre-2"),
                    visages_cli.identifiant_stockage(replace(gramps, gramps_user="bob"), "arbre-1"),
                    visages_cli.identifiant_stockage(replace(gramps, gramps_url="https://autre.example"), "arbre-1")}
    assert len(identifiants) == 5
    sans_barre = replace(gramps, gramps_url="https://gramps.example")
    assert visages_cli.identifiant_stockage(sans_barre, "arbre-1") in identifiants


def purger(monkeypatch, confirmation, *arguments):
    monkeypatch.setattr("builtins.input", lambda question: confirmation)
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages-purger", *map(str, arguments)])
    visages_cli.purger_main()


def test_purge_par_visage_annulee_puis_complete_sans_toucher_l_autre_arbre(scene, tmp_path, monkeypatch, capsys):
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    chemin_cle = tmp_path / "cle"
    visages_cli.creer_cle(chemin_cle)
    cle = visages_cli.lire_cle(chemin_cle)
    photo = charger_photo(list(scene.config.media_racines), "groupe.png")
    vecteur = Vecteur(ESPACE, (0.987654321, 0.0543219876))
    stockages = {}
    for arbre in (visages_cli.identifiant_stockage(scene.config), "b" * 64):
        registre, index = Registre(prive, arbre, cle), IndexVisages(prive, arbre, cle)
        for cadre, personne in (((10, 10, 30, 30), "I1"), ((60, 10, 30, 30), "I2")):
            enregistrer_decision(registre, photo, cadre, personne, "accepte", "chercheuse", "légende", media="O1")
            index.enregistrer(identifiant_zone(photo.empreinte, cadre), vecteur)
        registre.exclure_rapprochement(identifiant_zone(photo.empreinte, (10, 10, 30, 30)), "c" * 64)
        stockages[arbre] = (registre, index)
    (registre, index), (autre_registre, autre_index) = stockages.values()
    zone = identifiant_zone(photo.empreinte, (10, 10, 30, 30))
    base = ("--registre", prive, "--cle", chemin_cle)
    etat_git = scene.app.store._git("status", "--porcelain")

    with pytest.raises(SystemExit, match="Purge annulée"):
        purger(monkeypatch, "oui", *base, "--tout")
    assert len(registre.historique()) == 2 and len(index.lister(ESPACE)) == 2

    purger(monkeypatch, "PURGER", *base, "--visage", zone)
    assert [d.personne for d in registre.historique()] == ["I2"]
    assert [z for z, _, _ in index.lister(ESPACE)] == [identifiant_zone(photo.empreinte, (60, 10, 30, 30))]
    assert registre.exclusions({zone, "c" * 64}) == set()

    purger(monkeypatch, "PURGER", *base, "--tout")
    assert registre.historique() == [] and index.lister(ESPACE) == []
    assert len(autre_registre.historique()) == 2 and len(autre_index.lister(ESPACE)) == 2
    assert autre_registre.exclusions({zone, "c" * 64}) == {frozenset({zone, "c" * 64})}

    sorties = capsys.readouterr()
    assert sorties.out.count("Purge terminée. 1 vecteur(s) supprimé(s).") == 2
    assert not [mot for mot in (*valeurs_sensibles(), "I1", "I2", zone, "légende") if mot in sorties.out + sorties.err]
    scene.verifier_originaux()
    assert scene.app.store._git("status", "--porcelain") == etat_git
