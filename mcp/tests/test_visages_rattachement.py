import json
import os
import shutil
import subprocess
import sys
import threading

import pytest
from cryptography.fernet import Fernet
from PIL import Image

from genealogiste_mcp import server
from genealogiste_mcp.models import Media
from genealogiste_mcp.tree.proposals import ProposalError, Proposals, _verrou_registre_visage
from genealogiste_mcp.tree.store import GitError
from genealogiste_mcp.visages import charger_photo
from genealogiste_mcp.visages_git import TreeStoreSansReseau
from genealogiste_mcp.visages_rattachement import appliquer_rattachement, proposer_rattachement
from genealogiste_mcp.visages_registre import Registre
from genealogiste_mcp.visages_revue import enregistrer_decision


@pytest.fixture(autouse=True)
def isolement_disponible():
    unshare = shutil.which("unshare") if sys.platform == "linux" else None
    if not unshare or subprocess.run([unshare, "--user", "--map-root-user", "--net", "true"],
                                     capture_output=True, check=False).returncode:
        pytest.skip("espaces réseau Linux indisponibles")


@pytest.fixture
def contexte(app_famille, tmp_path):
    app = app_famille
    Image.new("RGB", (40, 50)).save(app.config.data_dir / "photo.png")
    tree = app.store.load()
    tree.medias["O1"] = Media(id="O1", fichier="photo.png")
    app.store.write(tree)
    app.store.commit("ajouter média de test")
    store_local = TreeStoreSansReseau(app.config.data_dir)
    app.proposals = Proposals(store_local, app.config.proposals_dir, app.config.exiger_source,
                              app.config.media_reference)
    app.backend = app.proposals
    prive = tmp_path / "registre-prive"
    prive.mkdir(mode=0o700)
    registre = Registre(prive, "a" * 64, Fernet.generate_key())
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    zone = enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "accepte", "chercheur", "légende",
                                media="O1")
    return app, registre, zone


def proposer(contexte):
    app, registre, zone = contexte
    return proposer_rattachement(app.config, app.proposals, registre, "O1", [(zone, "I1")],
                                  droits_confirmes=True, justification_inconnus="fonds autorisé",
                                  justification="identification vérifiée")


def test_diff_accord_et_application_unique(contexte):
    app, _, _ = contexte
    proposition = proposer(contexte)
    assert proposition["diff"]
    assert "O1" not in app.store.load().personnes["I1"].medias
    resultat = server.arbre_appliquer(proposition["jeton"])
    assert resultat["ecrit"]
    assert app.store.load().personnes["I1"].medias.count("O1") == 1
    assert "erreur" in server.arbre_appliquer(proposition["jeton"])


def test_deux_identifications_et_rejeu_sans_doublon(contexte):
    app, registre, zone = contexte
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    autre = enregistrer_decision(registre, photo, (20, 2, 15, 30), "I2", "accepte", "chercheur", "légende",
                                  media="O1")
    proposition = proposer_rattachement(app.config, app.proposals, registre, "O1", [(zone, "I1"), (autre, "I2")],
                                        droits_confirmes=True, justification_inconnus="fonds autorisé",
                                        justification="légendes vérifiées")
    assert appliquer_rattachement(app.config, app.proposals, registre, proposition["jeton"], accord=True)["ecrit"]
    arbre = app.store.load()
    assert arbre.personnes["I1"].medias.count("O1") == 1
    assert arbre.personnes["I2"].medias.count("O1") == 1
    with pytest.raises(ProposalError, match="ne modifie rien"):
        proposer(contexte)


def test_accord_distinct_et_trace_du_commit(contexte):
    app, registre, zone = contexte
    proposition = proposer(contexte)
    with pytest.raises(ValueError, match="Accord explicite"):
        appliquer_rattachement(app.config, app.proposals, registre, proposition["jeton"], accord=False)
    resultat = appliquer_rattachement(app.config, app.proposals, registre, proposition["jeton"], accord=True)
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    assert registre.choix_actuel(zone, photo.empreinte, "I1").commit == resultat["commit"]


def test_ecriture_interdite_refuse_application(contexte):
    app, registre, _ = contexte
    proposition = proposer(contexte)
    app.config.ecriture = "interdite"
    with pytest.raises(ValueError, match="ECRITURE=interdite"):
        appliquer_rattachement(app.config, app.proposals, registre, proposition["jeton"], accord=True)
    assert "O1" not in app.store.load().personnes["I1"].medias


def test_commit_local_ne_lance_pas_les_hooks_du_depot(contexte, tmp_path):
    app, registre, _ = contexte
    marqueur = tmp_path / "hook-execute"
    hook = app.config.data_dir / ".git" / "hooks" / "post-commit"
    hook.write_text(f"#!/bin/sh\ntouch '{marqueur}'\n", encoding="utf-8")
    hook.chmod(0o700)
    proposition = proposer(contexte)
    assert appliquer_rattachement(app.config, app.proposals, registre, proposition["jeton"], accord=True)["ecrit"]
    assert not marqueur.exists()


def test_photo_modifiee_refuse_application(contexte):
    app, _, _ = contexte
    proposition = proposer(contexte)
    Image.new("RGB", (40, 50), "red").save(app.config.data_dir / "photo.png")
    resultat = server.arbre_appliquer(proposition["jeton"])
    assert "ont changé" in resultat["erreur"]
    assert "O1" not in app.store.load().personnes["I1"].medias


def test_reference_media_reoriente_refuse_application(contexte):
    app, _, _ = contexte
    repertoire = app.config.data_dir
    lien = repertoire / "lien.png"
    lien.symlink_to("photo.png")
    arbre = app.store.load()
    arbre.medias["O1"].fichier = "lien.png"
    app.store.write(arbre)
    proposition = proposer(contexte)
    (repertoire / "copie.png").write_bytes((repertoire / "photo.png").read_bytes())
    lien.unlink()
    lien.symlink_to("copie.png")
    assert "ont changé" in server.arbre_appliquer(proposition["jeton"])["erreur"]


def test_decision_revoquee_refuse_application(contexte):
    app, registre, zone = contexte
    proposition = proposer(contexte)
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "rejete", "chercheur", "erreur", media="O1")
    assert "ont changé" in server.arbre_appliquer(proposition["jeton"])["erreur"]
    with pytest.raises(ValueError, match="acceptée"):
        proposer(contexte)


def test_identification_vivant_refusee(contexte):
    app, registre, _ = contexte
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    zone = enregistrer_decision(registre, photo, (0, 0, 10, 10), "I9", "accepte", "chercheur", "erreur",
                                media="O1")
    with pytest.raises(ValueError, match="vivante"):
        proposer_rattachement(app.config, app.proposals, registre, "O1", [(zone, "I9")],
                               droits_confirmes=True, justification_inconnus="fonds autorisé", justification="test")


def test_arbre_modifie_et_jeton_expire_refuses(contexte):
    app, _, _ = contexte
    premiere = proposer(contexte)
    arbre = app.store.load()
    arbre.personnes["I2"].vivant = "N"
    app.store.write(arbre)
    assert "changé" in server.arbre_appliquer(premiere["jeton"])["erreur"]
    seconde = proposer(contexte)
    record = app.proposals.tokens.peek(seconde["jeton"])
    record["cree"] = 0
    app.proposals.tokens._path(seconde["jeton"]).write_text(json.dumps(record), encoding="utf-8")
    assert "expirée" in server.arbre_appliquer(seconde["jeton"])["erreur"]


def test_refuse_application_avec_push_git_configure(contexte):
    app, _, _ = contexte
    proposition = proposer(contexte)
    app.proposals.store.remote = "https://example.invalid/depot.git"
    assert "distant" in server.arbre_appliquer(proposition["jeton"])["erreur"]
    assert "O1" not in app.store.load().personnes["I1"].medias


def test_refuse_application_sans_git_isole(contexte):
    app, _, _ = contexte
    proposition = proposer(contexte)
    app.backend = Proposals(app.store, app.config.proposals_dir, app.config.exiger_source, app.config.media_reference)
    assert "Git doit" in server.arbre_appliquer(proposition["jeton"])["erreur"]
    assert "O1" not in app.store.load().personnes["I1"].medias


def test_git_refuse_sans_isolation(contexte, monkeypatch):
    app, _, _ = contexte
    monkeypatch.setattr("genealogiste_mcp.visages_git.shutil.which", lambda nom: None)
    with pytest.raises(GitError, match="Isolation réseau"):
        app.proposals.store._git("status")


def test_processus_git_ne_peut_pas_ouvrir_socket(contexte, tmp_path, monkeypatch):
    app, _, _ = contexte
    repertoire = tmp_path / "commandes"
    repertoire.mkdir()
    git = repertoire / "git"
    git.write_text("#!/bin/sh\nexec /usr/bin/python3 -c 'import socket; socket.socket()'\n", encoding="utf-8")
    git.chmod(0o700)
    monkeypatch.setenv("PATH", str(repertoire) + ":" + os.environ["PATH"])
    with pytest.raises(GitError, match="isolée"):
        app.proposals.store._git("status")


def test_verrou_protege_decisions_pendant_application(contexte):
    app, registre, _ = contexte
    proposition = proposer(contexte)
    garde = app.proposals.tokens.peek(proposition["jeton"])["garde_visage"]
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    debut = threading.Event()
    fin = threading.Event()

    def revoquer():
        debut.set()
        enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "rejete", "chercheur", "erreur", media="O1")
        fin.set()

    with _verrou_registre_visage(garde):
        thread = threading.Thread(target=revoquer)
        thread.start()
        assert debut.wait(2)
        assert not fin.wait(0.1)
    thread.join(timeout=3)
    assert fin.is_set()
