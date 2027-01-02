"""Intégration des notes distantes : contrats serveur, sans requête réelle."""

import sys
from types import SimpleNamespace

import pytest

from genealogiste_mcp import server
from genealogiste_mcp.config import load_config, notes_backend_mode
from genealogiste_mcp.notes import NotesError
from genealogiste_mcp.serveur_mcp import ServeurMCP


@pytest.mark.parametrize("valeur", [None, "", "local", "  LOCAL  "])
def test_backend_local_par_defaut(valeur):
    assert notes_backend_mode(valeur) == "local"


def test_backend_inconnu_refuse_sans_reprendre_valeur():
    with pytest.raises(ValueError, match="local | simple_sync") as exc:
        notes_backend_mode("valeur-confidentielle")
    assert "valeur-confidentielle" not in str(exc.value)


def test_configuration_backend_explicit(monkeypatch, configuration_isolee):
    monkeypatch.setenv("GENEALOGISTE_NOTES_BACKEND", "simple_sync")
    assert load_config().notes_backend == "simple_sync"


def test_execution_apres_garde_et_appel_direct():
    mcp = ServeurMCP("essai")
    appels = []
    mcp.execution = lambda nom, fn, args, kw: appels.append(nom) or fn(*args, **kw)

    @mcp.tool()
    def essai(valeur: str = "défaut") -> dict:
        return {"valeur": valeur}

    mcp.garde = lambda *a: {"erreur": "refus"}
    assert essai() == {"erreur": "refus"}
    assert appels == []
    mcp.garde = None
    assert essai("ok") == {"valeur": "ok"}
    assert appels == ["essai"]


def test_snapshot_refuse_avant_metier(monkeypatch):
    def refuser(fn):
        raise NotesError("Instantané indisponible")
    a = SimpleNamespace(config=SimpleNamespace(notes_backend="simple_sync"),
                        notes=SimpleNamespace(executer=refuser))
    monkeypatch.setattr(server, "app", lambda: a)
    appels = []
    out = server._execution_coffre("courrier_proposer", lambda: appels.append(True), (), {})
    assert out == {"erreur": "Instantané indisponible"}
    assert not appels


@pytest.mark.parametrize("nom", ["arbre_appliquer", "journal_ajouter"])
def test_declencheurs_background_hors_session_englobante(monkeypatch, nom):
    def interdit():
        raise AssertionError("App ne doit pas être chargée par le wrapper")
    monkeypatch.setattr(server, "app", interdit)
    assert server._execution_coffre(nom, lambda: {"ok": True}, (), {}) == {"ok": True}


def test_auto_distant_desactive_sans_accord(monkeypatch):
    from genealogiste_mcp import simple_sync
    monkeypatch.setattr(simple_sync, "accord_automatique", lambda: False, raising=False)
    a = SimpleNamespace(config=SimpleNamespace(notes_auto=True, notes_backend="simple_sync"),
                        notes=SimpleNamespace(enabled=lambda: True))
    out = server.App.refresh_notes(a, ["I1"])
    assert out["ecrites"] == [] and out["erreurs"] == []
    assert out["alertes"]


def test_app_choisit_backend_distant_sans_construire_reseau(config_factory, monkeypatch):
    appels = []

    def construire(config, journal):
        appels.append(config.notes_backend)
        return SimpleNamespace(dir=None)

    monkeypatch.setitem(sys.modules, "genealogiste_mcp.notes_distantes", SimpleNamespace(NotesDistantes=construire))
    a = server.App(config_factory(notes_backend="simple_sync"), sleeper=lambda _: None)
    assert appels == ["simple_sync"]
    assert a.notes.dir is None


def test_auto_distant_relaie_conflit_dans_erreurs(monkeypatch):
    from genealogiste_mcp import simple_sync
    monkeypatch.setattr(simple_sync, "accord_automatique", lambda: True, raising=False)
    a = SimpleNamespace(config=SimpleNamespace(notes_auto=True, notes_backend="simple_sync"),
                        notes=SimpleNamespace(enabled=lambda: True, generate=lambda *a: {
                            "ecrites": [], "erreurs": ["Conflit distant : copie à relire"],
                            "alertes": ["Version canonique conservée"]}), tree=lambda: None)
    out = server.App.refresh_notes(a, ["I1"])
    assert out["erreurs"] == ["Conflit distant : copie à relire"]
    assert out["alertes"] == ["Version canonique conservée"]


def test_contexte_fourni_ne_connecte_pas_coffre(monkeypatch):
    monkeypatch.setattr(server, "app", lambda: pytest.fail("Pas d'accès au coffre"))

    def verifier(texte="", note=""):
        return {"texte": texte}

    assert server._execution_coffre("contexte_verifier", verifier, (), {"texte": "test"}) == {"texte": "test"}


def test_auto_interdit_meme_avec_optin(monkeypatch):
    from genealogiste_mcp import simple_sync

    monkeypatch.setattr(simple_sync, "accord_automatique", lambda: True)
    a = SimpleNamespace(config=SimpleNamespace(notes_auto=True, notes_backend="simple_sync", ecriture="interdite"),
                        notes=SimpleNamespace(enabled=lambda: True), tree=lambda: pytest.fail("aucun chargement"))
    assert server.App.refresh_notes(a, ["I1"])["alertes"]


@pytest.mark.parametrize("nom", ["courrier_proposer", "courrier_repondre"])
def test_proposition_courrier_distante_bloquee_sans_ecriture(monkeypatch, nom):
    a = SimpleNamespace(config=SimpleNamespace(notes_backend="simple_sync", ecriture="interdite"))
    monkeypatch.setattr(server, "app", lambda: a)
    out = server._execution_coffre(nom, lambda: pytest.fail("aucun appel"), (), {})
    assert out["refus"] == "ecriture_interdite"


def test_configuration_distante_incomplete_laisse_le_serveur_demarrer(config_factory, monkeypatch):
    """Réglage SimpleSync manquant : l'arbre reste utilisable, les outils de notes nomment le réglage manquant,
    sans valeur ni jeton dans le message, et rien ne se replie sur un coffre local."""
    for nom in ("URL", "JETON", "COFFRE", "PREFIXE", "ACCORD_TRANSFERT"):
        monkeypatch.delenv("GENEALOGISTE_SIMPLE_SYNC_" + nom, raising=False)
    for nom, valeur in {"URL": "https://sync.example/mcp", "JETON": "jeton-synthetique-secret",
                        "COFFRE": "coffre-test"}.items():
        monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_" + nom, valeur)
    a = server.App(config_factory(notes_backend="simple_sync", hotes_autorises=["sync.example"]),
                   sleeper=lambda _: None)
    server.set_app(a)
    try:
        assert "erreur" not in server.arbre_info()
        assert a.notes.enabled() is False and a.notes.dir is None
        reponses = [server.notes_generer("tout"), server.notes_synchronisation(),
                    server.courrier_proposer(destinataire="x@y.example", objet="o", corps="c", sans_personne=True),
                    server.repertoire_services()]
        for r in reponses:
            assert "GENEALOGISTE_SIMPLE_SYNC_PREFIXE" in r["erreur"], r
            assert "GENEALOGISTE_SIMPLE_SYNC_ACCORD_TRANSFERT" in r["erreur"]
            assert "GENEALOGISTE_SIMPLE_SYNC_COFFRE" not in r["erreur"]
            assert "jeton-synthetique-secret" not in r["erreur"] and "sync.example" not in r["erreur"]
        assert a.refresh_notes(["I1"])["erreurs"]
        controle = next(c for c in server.diagnostic()["controles"] if c["controle"] == "notes_distantes")
        assert controle["etat"] == "erreur" and "GENEALOGISTE_SIMPLE_SYNC_PREFIXE" in controle["detail"]
    finally:
        server.set_app(None)


@pytest.mark.parametrize("reglage,attendu", [
    ({"hotes_autorises": []}, "GENEALOGISTE_HOTES_AUTORISES"),
    ({"hotes_autorises": ["sync.example"], "notes_vivants": "complet"}, "GENEALOGISTE_NOTES_VIVANTS"),
])
def test_motif_nomme_les_reglages_generaux(config_factory, monkeypatch, reglage, attendu):
    from genealogiste_mcp import simple_sync
    for nom, valeur in {"URL": "https://sync.example/mcp", "JETON": "jeton-synthetique-secret",
                        "COFFRE": "coffre-test", "PREFIXE": "genealogie", "ACCORD_TRANSFERT": "oui"}.items():
        monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_" + nom, valeur)
    motif = simple_sync.motif_backend(config_factory(notes_backend="simple_sync", **reglage))
    assert attendu in motif and "SIMPLE_SYNC_" not in motif
    assert simple_sync.motif_backend(config_factory(notes_backend="simple_sync",
                                                    hotes_autorises=["sync.example"])) == ""
