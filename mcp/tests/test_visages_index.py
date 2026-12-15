import pytest
from cryptography.fernet import Fernet, InvalidToken

from genealogiste_mcp.visages import Espace, Vecteur
from genealogiste_mcp.visages_index import IndexVisages


def test_index_chiffre_invalidation_et_purge(tmp_path):
    tmp_path.chmod(0o700)
    cle = Fernet.generate_key()
    index = IndexVisages(tmp_path, "a" * 64, cle)
    espace = Espace("moteur-secret", "1", "modele", "p", 2)
    v = Vecteur(espace, (0.123456789, 0.9))
    zone = "b" * 64
    index.enregistrer(zone, v)
    assert index.lire(zone, espace) == v
    assert index.lire(zone, Espace("moteur-secret", "2", "modele", "p", 2)) is None
    assert b"moteur-secret" not in (tmp_path / ("a" * 64 + ".sqlite")).read_bytes()
    with pytest.raises(InvalidToken):
        IndexVisages(tmp_path, "a" * 64, Fernet.generate_key()).lire(zone, espace)
    assert IndexVisages(tmp_path, "c" * 64, cle).lire(zone, espace) is None
    assert index.supprimer(zone)
    assert not index.supprimer(zone)
    assert index.lire(zone, espace) is None
    index.enregistrer(zone, v)
    assert index.purger() == 1
    assert index.lire(zone, espace) is None


def test_index_refuse_lien_symbolique(tmp_path):
    tmp_path.chmod(0o700)
    cible = tmp_path / "cible.sqlite"
    cible.touch()
    (tmp_path / ("a" * 64 + ".sqlite")).symlink_to(cible)
    with pytest.raises(OSError):
        IndexVisages(tmp_path, "a" * 64, Fernet.generate_key())


def test_index_refuse_fichier_public(tmp_path):
    tmp_path.chmod(0o700)
    fichier = tmp_path / ("a" * 64 + ".sqlite")
    fichier.touch(mode=0o644)
    fichier.chmod(0o644)
    with pytest.raises(ValueError, match="non privé"):
        IndexVisages(tmp_path, "a" * 64, Fernet.generate_key())


def test_lot_invalide_ne_laisse_aucune_ecriture(tmp_path):
    tmp_path.chmod(0o700)
    index = IndexVisages(tmp_path, "a" * 64, Fernet.generate_key())
    espace = Espace("moteur", "1", "modele", "p", 2)
    vecteur = Vecteur(espace, (1, 0))
    with pytest.raises(ValueError, match="zone invalide"):
        index.enregistrer_lot({"b" * 64: vecteur, "invalide": vecteur})
    assert index.lire("b" * 64, espace) is None
