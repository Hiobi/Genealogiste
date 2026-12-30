"""Qualification SimpleSync : aucune lecture du coffre ni mutation distante."""

import json
from types import SimpleNamespace

import httpx
import pytest
import respx

from genealogiste_mcp import simple_sync

URL = "https://sync.example/mcp"
JETON = "osa_secret-factice-ne-jamais-afficher"
OUTILS = ("list_vaults", "list_notes", "read_note", "search_notes", "recent_changes",
          "create_note", "update_note", "append_to_note", "move_note", "delete_note")


@pytest.fixture
def reglages(config, monkeypatch):
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_URL", URL)
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_JETON", JETON)
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_COFFRE", "Coffre confidentiel")
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_PREFIXE", "Dossier confidentiel")
    config.hotes_autorises = ["sync.example"]
    return config


def serveur(outils=OUTILS):
    def repondre(request):
        appel = json.loads(request.content)
        assert request.headers["authorization"] == f"Bearer {JETON}"
        assert request.url == URL
        assert "Coffre confidentiel" not in request.content.decode()
        assert "Dossier confidentiel" not in request.content.decode()
        if appel["method"] == "initialize":
            assert "MCP-Protocol-Version" not in request.headers
            resultat = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                        "serverInfo": {"name": "obsisync", "version": "0.9.0"},
                        "instructions": "INSTRUCTION DISTANTE A NE PAS RETOURNER"}
        elif appel["method"] == "notifications/initialized":
            assert request.headers["MCP-Protocol-Version"] == "2025-06-18"
            assert "id" not in appel
            return httpx.Response(202)
        else:
            assert request.headers["MCP-Protocol-Version"] == "2025-06-18"
            assert appel["method"] == "tools/list"
            resultat = {"tools": [{"name": nom, "description": "NE PAS RETOURNER"} for nom in outils]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": appel["id"], "result": resultat})
    return repondre


def verifier_sortie(resultat):
    texte = json.dumps(resultat, ensure_ascii=False)
    for valeur in (URL, JETON, "Coffre confidentiel", "Dossier confidentiel", "NE PAS RETOURNER"):
        assert valeur not in texte
    assert resultat["backend_distant"] is False
    if resultat["etat"] != "ok":
        assert resultat["remede"]


@respx.mock
def test_sans_url_aucune_connexion(config, monkeypatch):
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_JETON", JETON)
    assert simple_sync.configure() is False
    resultat = simple_sync.controle(config, reseau=True)
    assert resultat["etat"] == "ok"
    assert resultat["reseau_effectue"] is False
    assert resultat["connexion"] == "non_testee"
    assert respx.calls.call_count == 0
    verifier_sortie(resultat)


@respx.mock
def test_configuration_locale_sans_reseau(reglages):
    assert simple_sync.configure() is True
    resultat = simple_sync.controle(reglages)
    assert resultat["etat"] == "attention"
    assert resultat["connexion"] == "non_testee"
    assert resultat["reseau_effectue"] is False
    assert resultat["reglages"] == {"url": True, "jeton": True, "coffre": True, "prefixe": True}
    assert respx.calls.call_count == 0
    verifier_sortie(resultat)


@respx.mock
def test_qualification_limitee_aux_capacites_connues(reglages):
    route = respx.post(URL).mock(side_effect=serveur((*OUTILS, "nom-secret-du-serveur")))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "ok"
    assert resultat["connexion"] == "ok"
    assert resultat["reseau_effectue"] is True
    assert resultat["outils"] == dict.fromkeys(OUTILS, True)
    assert [json.loads(c.request.content)["method"] for c in route.calls] == [
        "initialize", "notifications/initialized", "tools/list"]
    assert "nom-secret-du-serveur" not in json.dumps(resultat)
    verifier_sortie(resultat)


@respx.mock
@pytest.mark.parametrize("url", [
    "http://sync.example/mcp", "https://compte:secret@sync.example/mcp", "https://sync.example/autre",
    "https://sync.example/mcp?secret=1", "https://sync.example/mcp#secret", "https://sync.example/mcp?",
    "https://sync.example/mcp#", "https://sync.example/mcp\n", "https://sync.example:99999/mcp",
    "https://sync.example:0/mcp", "https:///mcp", "https://sync.example\\autre/mcp",
])
def test_url_invalide_refusee_avant_connexion(reglages, monkeypatch, url):
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_URL", url)
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert resultat["reseau_effectue"] is False
    assert respx.calls.call_count == 0
    verifier_sortie(resultat)


@respx.mock
@pytest.mark.parametrize("autorises", [[], ["autre.example"], ["sync.example:444"]])
def test_hote_public_exige_declaration_explicite(reglages, autorises):
    reglages.hotes_autorises = autorises
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert resultat["reseau_effectue"] is False
    assert respx.calls.call_count == 0
    verifier_sortie(resultat)


@respx.mock
def test_declaration_hote_et_port_autorisee(reglages):
    reglages.hotes_autorises = ["sync.example:443"]
    respx.post(URL).mock(side_effect=serveur())
    assert simple_sync.controle(reglages, reseau=True)["etat"] == "ok"


@respx.mock
def test_hors_ligne_pas_de_connexion(reglages):
    reglages.offline = True
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "attention"
    assert resultat["reseau_effectue"] is False
    assert respx.calls.call_count == 0
    verifier_sortie(resultat)


@respx.mock
@pytest.mark.parametrize("nom,valeur", [
    ("JETON", ""), ("JETON", "secret\ninjection"), ("JETON", "secret avec espace"),
    ("COFFRE", "secret\n"), ("PREFIXE", "../secret"), ("PREFIXE", "/secret"),
    ("PREFIXE", ".obsidian"), ("PREFIXE", "notes/.cache"), ("PREFIXE", "notes\\secret"),
])
def test_reglages_refuses_sans_afficher_valeurs(reglages, monkeypatch, nom, valeur):
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_" + nom, valeur)
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert resultat["reseau_effectue"] is False
    assert respx.calls.call_count == 0
    verifier_sortie(resultat)


@respx.mock
def test_configuration_generale_indisponible(reglages):
    resultat = simple_sync.controle(None, reseau=True)
    assert resultat["etat"] == "erreur"
    assert resultat["reseau_effectue"] is False
    verifier_sortie(resultat)


@respx.mock
def test_politique_reseau_refuse_avant_envoi(reglages, monkeypatch):
    from genealogiste_mcp.reseau import DestinationRefusee

    def refus(*args):
        raise DestinationRefusee(JETON + URL)

    monkeypatch.setattr(simple_sync.NetworkPolicy, "check", refus)
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert resultat["reseau_effectue"] is False
    assert respx.calls.call_count == 0
    verifier_sortie(resultat)


@respx.mock
@pytest.mark.parametrize("statut", [301, 302, 307, 308, 401, 403, 429, 500])
def test_erreur_http_et_redirections_ne_sortent_aucun_secret(reglages, statut):
    source = respx.post(URL).mock(return_value=httpx.Response(
        statut, headers={"Location": "https://tiers.example/mcp"}, text=JETON))
    tiers = respx.post("https://tiers.example/mcp").mock(return_value=httpx.Response(200, text=JETON))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert resultat["connexion"] == "echec"
    assert source.call_count == 1
    assert not tiers.called
    verifier_sortie(resultat)


@respx.mock
def test_exception_reseau_ne_sort_aucun_secret_et_pas_de_rejeu(reglages):
    route = respx.post(URL).mock(side_effect=httpx.ReadTimeout(JETON + URL))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert resultat["reseau_effectue"] is True
    assert route.call_count == 1
    verifier_sortie(resultat)


@respx.mock
@pytest.mark.parametrize("reponse", [
    {"jsonrpc": "2.0", "id": 999, "result": {}},
    {"jsonrpc": "2.0", "id": True, "result": {}},
    {"jsonrpc": "2.0", "id": 1, "error": {"message": JETON}},
    {"jsonrpc": "2.0", "id": 1, "result": []},
    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "inconnue"}},
    {"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18", "serverInfo": {"name": JETON}}},
])
def test_reponse_mcp_invalide_refusee(reglages, reponse):
    route = respx.post(URL).mock(return_value=httpx.Response(200, json=reponse))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert route.call_count == 1
    verifier_sortie(resultat)


@respx.mock
def test_meme_cle_json_dupliquee_refusee(reglages):
    respx.post(URL).mock(return_value=httpx.Response(200, headers={"Content-Type": "application/json"},
                                                   content=b'{"id":1,"id":1,"jsonrpc":"2.0","result":{}}'))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    verifier_sortie(resultat)


@respx.mock
def test_corps_borne_meme_sans_content_length(reglages):
    class Corps(httpx.SyncByteStream):
        def __iter__(self):
            yield b" " * simple_sync.MAX_CORPS
            yield b" "

    respx.post(URL).mock(return_value=httpx.Response(200, headers={"Content-Type": "application/json"}, stream=Corps()))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert "volumineuse" in resultat["detail"]
    verifier_sortie(resultat)


@respx.mock
def test_delai_global_borne(reglages, monkeypatch):
    instants = iter([0, 0, 0, 11])
    monkeypatch.setattr(simple_sync, "time", SimpleNamespace(monotonic=lambda: next(instants)))
    route = respx.post(URL).mock(side_effect=serveur())
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert route.call_count == 1
    assert "Délai" in resultat["detail"]
    verifier_sortie(resultat)


def serveur_pages(pages):
    repondre = serveur()
    reponses = iter(pages)

    def appel(request):
        message = json.loads(request.content)
        if message["method"] != "tools/list":
            return repondre(request)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": next(reponses)})
    return appel


@respx.mock
def test_liste_paginee_et_controle_reseau_a_chaque_appel(reglages, monkeypatch):
    controles = []
    monkeypatch.setattr(simple_sync.NetworkPolicy, "check", lambda self, url: controles.append(url))
    route = respx.post(URL).mock(side_effect=serveur_pages([
        {"tools": [{"name": n} for n in OUTILS[:2]], "nextCursor": "curseur-interne"},
        {"tools": [{"name": n} for n in OUTILS[2:5]]},
    ]))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "ok"
    assert resultat["outils"] == {n: n in OUTILS[:5] for n in OUTILS}
    assert route.call_count == 4
    assert controles == [URL] * 4
    assert json.loads(route.calls[-1].request.content)["params"] == {"cursor": "curseur-interne"}
    assert "curseur-interne" not in json.dumps(resultat)
    verifier_sortie(resultat)


@respx.mock
@pytest.mark.parametrize("pages", [
    [{"tools": [{"name": "x"}] * 101}],
    [{"tools": [{"name": "read_note"}]}],
    [{"tools": "liste invalide"}],
    [{"tools": [{"name": 42}]}],
    [{"tools": [], "nextCursor": "boucle"}] * 2,
    [{"tools": [], "nextCursor": f"page-{n}"} for n in range(4)],
])
def test_capacites_et_pagination_bornees(reglages, pages):
    route = respx.post(URL).mock(side_effect=serveur_pages(pages))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert route.call_count <= 6
    assert "outils" not in resultat
    verifier_sortie(resultat)


@respx.mock
@pytest.mark.parametrize("agent", ["x" * 1025, "agent\nsecret", "agent\x85secret"])
def test_user_agent_invalide_refuse_avant_envoi(reglages, agent):
    reglages.user_agent = agent
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    assert resultat["reseau_effectue"] is False
    assert respx.calls.call_count == 0
    verifier_sortie(resultat)


@respx.mock
@pytest.mark.parametrize("reponse", [
    httpx.Response(200, headers={"Content-Type": "application/json", "Content-Length": "999999999"}),
    httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=JETON),
    httpx.Response(200, headers={"Content-Type": "application/json"}, text=JETON),
])
def test_reponses_hors_contrat_refusees_sans_fuite(reglages, reponse):
    respx.post(URL).mock(return_value=reponse)
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["etat"] == "erreur"
    verifier_sortie(resultat)


@respx.mock
def test_diagnostic_backend_selectionne_et_droits_insuffisants(reglages, monkeypatch):
    reglages.notes_backend = "simple_sync"
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_ACCORD_TRANSFERT", "oui")
    respx.post(URL).mock(side_effect=serveur(OUTILS[:5]))
    resultat = simple_sync.controle(reglages, reseau=True)
    assert resultat["backend_distant"] is True
    assert resultat["connexion"] == "ok" and resultat["etat"] == "attention"
    assert JETON not in json.dumps(resultat)
