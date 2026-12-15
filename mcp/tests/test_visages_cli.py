import hashlib
import os
import shutil
import subprocess
import sys

import pytest
from PIL import Image

from genealogiste_mcp.models import Media
from genealogiste_mcp.visages import Espace, Vecteur, charger_photo, identifiant_zone
from genealogiste_mcp.visages_cli import creer_cle, lire_cle, verifier_emplacement
from genealogiste_mcp.visages_index import IndexVisages
from genealogiste_mcp.visages_registre import Registre
from genealogiste_mcp.visages_revue import enregistrer_decision


def test_creation_et_lecture_cle_privee(tmp_path):
    chemin = tmp_path / "cle"
    creer_cle(chemin)
    assert len(lire_cle(chemin)) == 44
    assert os.stat(chemin).st_mode & 0o077 == 0
    with pytest.raises(FileExistsError):
        creer_cle(chemin)
    chemin.chmod(0o644)
    with pytest.raises(ValueError, match="privé"):
        lire_cle(chemin)


def test_emplacements_sous_arbre_et_git_refuses(config, tmp_path):
    with pytest.raises(ValueError, match="hors"):
        verifier_emplacement(config, config.data_dir / "index", tmp_path / "cle")
    depot = tmp_path / "depot"
    depot.mkdir()
    (depot / ".git").mkdir()
    (depot / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    with pytest.raises(ValueError, match="Git"):
        verifier_emplacement(config, depot / "index", tmp_path / "cle")


def test_parcours_cli_local_avec_validation(app_famille, tmp_path, monkeypatch, capsys):
    from genealogiste_mcp import visages_cli

    unshare = shutil.which("unshare") if sys.platform == "linux" else None
    if not unshare or subprocess.run([unshare, "--user", "--map-root-user", "--net", "true"],
                                     capture_output=True, check=False).returncode:
        pytest.skip("espaces réseau Linux indisponibles")
    app = app_famille
    Image.new("RGB", (40, 50)).save(app.config.data_dir / "photo.png")
    arbre = app.store.load()
    arbre.medias["O1"] = Media(id="O1", fichier="photo.png")
    app.store.write(arbre)
    app.store.commit("ajouter média de test")
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    cle = tmp_path / "cle"
    creer_cle(cle)
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    monkeypatch.setattr(visages_cli, "load_config", lambda: app.config)
    monkeypatch.setattr(visages_cli, "verifier_environnement_graphique", lambda: None)
    monkeypatch.setattr(visages_cli, "analyser_media", lambda *a, **k: (photo, []))

    def revue(config, tree, registre, index, media, image, zones, **kwargs):
        enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "accepte", "chercheur", "légende", media="O1")
        return 1

    monkeypatch.setattr(visages_cli, "revoir_zones", revue)
    reponses = iter(["oui", "fonds autorisé", "chercheur", "oui"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(reponses))
    monkeypatch.setattr(visages_cli, "confirmer_diff", lambda diff, avertissements: bool(diff))
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages", "--media", "O1", "--yunet", "/tmp/d",
                                     "--sface", "/tmp/r", "--registre", str(prive), "--cle", str(cle),
                                     "--seuil", "0.8", "--marge", "0.1"])
    visages_cli.main()
    assert "Modification appliquée" in capsys.readouterr().out
    assert app.store.load().personnes["I1"].medias == ["O1"]


def test_purge_par_personne(config, tmp_path, monkeypatch):
    from genealogiste_mcp import visages_cli

    config.data_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 50)).save(config.data_dir / "photo.png")
    photo = charger_photo(list(config.media_racines), "photo.png")
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    cle_path = tmp_path / "cle"
    creer_cle(cle_path)
    cle = lire_cle(cle_path)
    arbre = hashlib.sha256(str(config.data_dir.resolve()).encode()).hexdigest()
    registre = Registre(prive, arbre, cle)
    index = IndexVisages(prive, arbre, cle)
    zone = identifiant_zone(photo.empreinte, (1, 2, 20, 30))
    enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "accepte", "auteur", "légende")
    espace = Espace("test", "1", "sha", "p", 2)
    index.enregistrer(zone, Vecteur(espace, (1, 0)))
    monkeypatch.setattr(visages_cli, "load_config", lambda: config)
    monkeypatch.setattr("builtins.input", lambda prompt: "PURGER")
    monkeypatch.setattr(sys, "argv", ["purger", "--registre", str(prive), "--cle", str(cle_path),
                                     "--personne", "I1"])
    visages_cli.purger_main()
    assert registre.historique() == []
    assert index.lire(zone, espace) is None


def test_cli_selectionne_dlib(app_famille, tmp_path, monkeypatch):
    from genealogiste_mcp import visages_cli

    app = app_famille
    Image.new("RGB", (40, 50)).save(app.config.data_dir / "photo.png")
    arbre = app.store.load()
    arbre.medias["O1"] = Media(id="O1", fichier="photo.png")
    app.store.write(arbre)
    app.store.commit("ajouter média de test")
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    cle = tmp_path / "cle"
    creer_cle(cle)
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    options = []
    monkeypatch.setattr(visages_cli, "load_config", lambda: app.config)
    monkeypatch.setattr(visages_cli, "verifier_environnement_graphique", lambda: None)
    monkeypatch.setattr(visages_cli, "analyser_media", lambda *a, **k: (options.append(k) or (photo, [])))
    monkeypatch.setattr(visages_cli, "revoir_zones", lambda *a, **k: 0)
    reponses = iter(["oui", "fonds autorisé", "chercheur", "non"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(reponses))
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages", "--media", "O1", "--moteur", "dlib",
                                     "--dlib-reperes", "/tmp/reperes", "--dlib-reseau", "/tmp/reseau",
                                     "--registre", str(prive), "--cle", str(cle), "--seuil", "0.8", "--marge", "0.1"])
    visages_cli.main()
    assert options[0]["moteur"] == "dlib"
    assert options[0]["sha_detection"] == visages_cli.DLIB_REPERES_AUTORISE


def test_purge_refusee_si_ecriture_interdite(config, tmp_path, monkeypatch):
    from genealogiste_mcp import visages_cli

    config.ecriture = "interdite"
    monkeypatch.setattr(visages_cli, "load_config", lambda: config)
    monkeypatch.setattr(sys, "argv", ["purger", "--registre", str(tmp_path), "--cle", str(tmp_path / "cle"), "--tout"])
    with pytest.raises(SystemExit, match="ECRITURE=interdite"):
        visages_cli.purger_main()


def test_analyse_refusee_si_ecriture_interdite(config, tmp_path, monkeypatch):
    from genealogiste_mcp import visages_cli

    config.ecriture = "interdite"
    monkeypatch.setattr(visages_cli, "load_config", lambda: config)
    monkeypatch.setattr(sys, "argv", ["visages", "--media", "O1", "--yunet", "/tmp/a", "--sface", "/tmp/b",
                                     "--registre", str(tmp_path), "--cle", str(tmp_path / "cle"),
                                     "--seuil", "0.8", "--marge", "0.1"])
    with pytest.raises(SystemExit, match="ECRITURE=interdite"):
        visages_cli.main()
