from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.fernet import Fernet, InvalidToken

from genealogiste_mcp.visages_registre import Decision, Registre


@pytest.fixture
def registre(tmp_path):
    tmp_path.chmod(0o700)
    return Registre(tmp_path, "a" * 64, Fernet.generate_key())


def decision(personne="I1", choix="rejete", photo="b" * 64):
    return Decision.creer("zone-1", photo, personne, choix, "chercheur", "portrait incompatible")


def test_refus_et_correction_persistent_chiffres(registre, tmp_path):
    refus = decision()
    registre.ajouter(refus)
    assert registre.choix_actuel("zone-1", "b" * 64, "I1") == refus
    assert registre.personnes_rejetees("zone-1", "b" * 64) == {"I1"}
    assert registre.choix_actuel("zone-1", "c" * 64, "I1") is None
    registre.ajouter(decision(choix="accepte"))
    assert registre.personnes_rejetees("zone-1", "b" * 64) == set()
    assert len(registre.historique()) == 2
    assert registre.choix_actuel("zone-1", "b" * 64, "I1").choix == "accepte"
    contenu = (tmp_path / ("a" * 64 + ".fernet")).read_bytes()
    assert b"chercheur" not in contenu and b"portrait incompatible" not in contenu
    with pytest.raises(InvalidToken):
        Registre(tmp_path, "a" * 64, Fernet.generate_key()).historique()


def test_correction_avant_nouvelle_identite(registre):
    registre.ajouter(decision(choix="accepte"))
    with pytest.raises(ValueError, match="autre identité"):
        registre.ajouter(decision("I2", "accepte"))
    registre.ajouter(decision(choix="rejete"))
    registre.ajouter(decision("I2", "accepte"))
    assert len(registre.historique()) == 3


def test_arbre_et_integrite_du_registre(tmp_path):
    tmp_path.chmod(0o700)
    cle = Fernet.generate_key()
    premier = Registre(tmp_path, "a" * 64, cle)
    second = Registre(tmp_path, "b" * 64, cle)
    premier.ajouter(decision())
    assert second.historique() == []
    source = tmp_path / ("a" * 64 + ".fernet")
    cible = tmp_path / ("b" * 64 + ".fernet")
    cible.write_bytes(source.read_bytes())
    with pytest.raises(ValueError, match="incompatible"):
        second.historique()


def test_refuse_repertoire_non_prive(tmp_path):
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError, match="propriétaire"):
        Registre(tmp_path, "a" * 64, Fernet.generate_key())


def test_purge_ciblee_et_complete(registre):
    registre.ajouter(decision("I1"))
    registre.ajouter(decision("I2"))
    registre.ajouter(decision("I1", photo="c" * 64))
    assert registre.purger(personne="I1", empreinte_photo="b" * 64) == 1
    assert [(d.personne, d.empreinte_photo) for d in registre.historique()] == [
        ("I2", "b" * 64), ("I1", "c" * 64)]
    with pytest.raises(ValueError):
        registre.purger()
    assert registre.purger(tout=True) == 2
    assert registre.historique() == []


def test_conservation_provenance(registre):
    d = Decision("zone-1", "b" * 64, "I1", "accepte", "chercheur", "légende", "2026-01-01T10:00:00+00:00",
                 (1.0, 2.0, 10.0, 12.0), ("portrait-2",), "sface-v1", 0.8)
    registre.ajouter(d)
    assert registre.historique() == [d]
    with pytest.raises(ValueError, match="Score"):
        Decision("zone-1", "b" * 64, "I1", "accepte", "a", "b", "2026-01-01T10:00:00+00:00", score=2)


def test_exclusions_et_purge(registre):
    registre.exclure_rapprochement("zone-a", "zone-b")
    registre.exclure_rapprochement("zone-b", "zone-a")
    assert registre.exclusions({"zone-a", "zone-b"}) == {frozenset({"zone-a", "zone-b"})}
    assert registre.exclusions({"zone-a"}) == set()
    registre.purger(zone="zone-a")
    assert registre.exclusions({"zone-a", "zone-b"}) == set()


def test_ecritures_concurrentes_sans_perte(registre):
    with ThreadPoolExecutor(max_workers=4) as executeur:
        list(executeur.map(lambda i: registre.ajouter(decision(f"I{i}")), range(12)))
    assert {d.personne for d in registre.historique()} == {f"I{i}" for i in range(12)}


def test_personne_acceptee_une_seule_fois_par_cliche(registre):
    def sur(zone, personne="I1", choix="accepte", photo="b" * 64):
        return Decision.creer(zone, photo, personne, choix, "chercheur", "légende")

    registre.ajouter(sur("zone-1"))
    registre.ajouter(sur("zone-1"))  # confirmer la même zone reste permis
    registre.ajouter(sur("zone-2", choix="rejete"))  # un refus ailleurs n'est pas une seconde identification
    registre.ajouter(sur("zone-2", choix="indetermine"))
    registre.ajouter(sur("zone-2", photo="c" * 64))  # autre cliché : la personne peut y figurer
    registre.ajouter(sur("zone-2", "I2"))
    with pytest.raises(ValueError, match="autre zone de cette photographie") as erreur:
        registre.ajouter(sur("zone-3"))
    assert "zone-1" not in str(erreur.value) and "I1" not in str(erreur.value) and "b" * 64 not in str(erreur.value)
    assert len(registre.historique()) == 6
    registre.ajouter(sur("zone-1", choix="rejete"))  # l'autre zone rejetée, la nouvelle devient possible
    registre.ajouter(sur("zone-3"))
    with pytest.raises(ValueError, match="autre zone"):
        registre.ajouter(sur("zone-1"))


def test_correction_de_cadre_et_personne_deja_acceptee(registre):
    def sur(zone, personne="I1"):
        return Decision.creer(zone, "b" * 64, personne, "accepte", "chercheur", "légende")

    registre.ajouter(sur("zone-1"))
    registre.corriger_zone("zone-1", sur("zone-1-corrigee"))  # déplacer le cadre d'une personne acceptée
    assert registre.choix_actuel("zone-1", "b" * 64, "I1").choix == "indetermine"
    assert registre.choix_actuel("zone-1-corrigee", "b" * 64, "I1").choix == "accepte"
    registre.ajouter(sur("zone-2", "I2"))
    avant = registre.historique()
    with pytest.raises(ValueError, match="autre zone"):
        registre.corriger_zone("zone-2", sur("zone-2-corrigee", "I1"))  # I1 est acceptée sur un troisième cadre
    assert registre.historique() == avant
    registre.noter_commit([("zone-1-corrigee", "I1")], "b" * 64, "", "abc1234")  # la provenance n'est pas un doublon
    assert registre.choix_actuel("zone-1-corrigee", "b" * 64, "I1").commit == "abc1234"
