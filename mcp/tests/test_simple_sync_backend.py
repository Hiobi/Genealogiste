"""Contrat du client de coffre, par le protocole public HTTP/MCP officiel."""

import hashlib
import json

import httpx
import pytest
import respx

from genealogiste_mcp.simple_sync import (
    Client,
    IssueIndeterminee,
    SimpleSyncError,
    accord_automatique,
    identite_backend,
    verifier_backend,
)

URL = "https://sync.example/mcp"
PREFIXE = "Recherche"
JETON = "osa_secret-factice"


def empreinte(texte):
    return hashlib.sha256(texte.encode()).hexdigest()


@pytest.fixture
def reglage(config, monkeypatch):
    config.notes_backend = "simple_sync"
    config.hotes_autorises = ["sync.example"]
    for nom, valeur in {"URL": URL, "JETON": JETON, "COFFRE": "Notes", "PREFIXE": PREFIXE,
                        "ACCORD_TRANSFERT": "oui"}.items():
        monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_" + nom, valeur)
    return config


class Coffre:
    def __init__(self):
        self.notes = {"Recherche/personnes/I1.md": "# Fiche\n\nManuel\n"}
        self.appels = []
        self.mode = "normal"
        self.mutations = 0

    def __call__(self, requete):
        assert requete.headers["authorization"] == "Bearer " + JETON
        rpc = json.loads(requete.content)
        methode = rpc["method"]
        if methode == "initialize":
            resultat = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "obsisync", "version": "0.9.0"}}
        elif methode == "notifications/initialized":
            return httpx.Response(202)
        else:
            assert methode == "tools/call"
            assert requete.headers["MCP-Protocol-Version"] == "2025-06-18"
            nom, args = rpc["params"]["name"], rpc["params"]["arguments"]
            self.appels.append((nom, args))
            assert args["vault"] == "Notes"
            erreur = False
            if nom == "list_notes":
                assert args["folder"] == PREFIXE and args["limit"] == 5000
                texte = "".join(f"{p}  ({len(t)} B, 2026-12-29 12:00)\n" for p, t in self.notes.items())
                if self.mode == "tronque":
                    texte += "... and 1 more (raise limit or pick a folder)\n"
            elif nom == "read_note":
                p = args["path"]
                if p not in self.notes:
                    texte, erreur = f'{json.dumps(p)} does not exist in vault "Notes"', True
                else:
                    t = self.notes[p]
                    h = "0" * 64 if self.mode == "hash-faux" else empreinte(t)
                    texte = f"path: {p}\nmodified: 2026-12-29 12:00\nhash: {h}\n\n{t}"
            else:
                assert nom in ("create_note", "update_note")
                p, t = args["path"], args["content"]
                self.mutations += 1
                if self.mode == "readonly" or (nom == "create_note" and p in self.notes):
                    texte, erreur = JETON + " rejected", True
                elif self.mode == "conflit":
                    assert args["base_hash"]
                    cp = "Recherche/personnes/I1 (conflict 2026-12-29 1230 recette).md"
                    self.notes[cp] = t
                    texte = f"{p} had overlapping changes made meanwhile, so it was left as it is and your version was saved as {cp}."
                elif self.mode == "fusion":
                    assert args["base_hash"]
                    self.notes[p] = t + "Concurrent\n"
                    texte = f"Saved {p}; it had changed meanwhile, so both versions were merged (hash {empreinte(self.notes[p])})."
                else:
                    if nom == "update_note":
                        assert args["base_hash"]
                    self.notes[p] = t
                    if self.mode == "perdue":
                        raise httpx.ReadTimeout(JETON + URL)
                    texte = f"{'Created' if nom == 'create_note' else 'Saved'} {p} (hash {empreinte(t)})."
            resultat = {"content": [{"type": "text", "text": texte}], "isError": erreur}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": resultat})


@respx.mock
def test_inventaire_lecture_creation_mise_a_jour_et_idempotence(reglage):
    serveur = Coffre()
    route = respx.post(URL).mock(side_effect=serveur)
    with Client(reglage) as client:
        notes = client.inventaire()
        assert list(notes) == ["personnes/I1.md"]
        base = notes["personnes/I1.md"]
        assert base.contenu == "# Fiche\n\nManuel\n"
        assert client.lire("personnes/I2.md") is None
        nouvelle = client.ecrire("personnes/I2.md", "Nouvelle\n", None)
        assert nouvelle.etat == "enregistre"
        r = client.ecrire(base.chemin, "# Fiche 2\n\nManuel\n", base)
        assert r.etat == "enregistre"
        assert client.ecrire(r.note.chemin, r.note.contenu, r.note).etat == "enregistre"
    assert serveur.mutations == 2
    assert route.call_count > 2
    assert {nom for nom, _ in serveur.appels} <= {"list_notes", "read_note", "create_note", "update_note"}


@respx.mock
@pytest.mark.parametrize("mode,etat", [("fusion", "fusion"), ("conflit", "conflit")])
def test_concurrence_visible_et_verifiee(reglage, mode, etat):
    serveur = Coffre()
    respx.post(URL).mock(side_effect=serveur)
    with Client(reglage) as client:
        base = client.lire("personnes/I1.md")
        serveur.mode = mode
        r = client.ecrire(base.chemin, "# Proposition\n\nManuel\n", base)
    assert r.etat == etat
    if mode == "conflit":
        assert r.note == base
        assert r.copie.contenu == "# Proposition\n\nManuel\n"
    else:
        assert r.note.contenu.endswith("Concurrent\n")
        assert r.copie is None
    assert serveur.mutations == 1


@respx.mock
def test_reponse_perdue_jamais_rejouee(reglage):
    serveur = Coffre()
    respx.post(URL).mock(side_effect=serveur)
    with Client(reglage) as client:
        base = client.lire("personnes/I1.md")
        serveur.mode = "perdue"
        with pytest.raises(IssueIndeterminee) as e:
            client.ecrire(base.chemin, "Changement\n", base)
        assert JETON not in str(e.value) and URL not in str(e.value)
    assert serveur.mutations == 1
    assert serveur.notes["Recherche/personnes/I1.md"] == "Changement\n"


@respx.mock
@pytest.mark.parametrize("mode", ["readonly", "normal"])
def test_creation_existante_ou_droit_refuse_sans_ecrasement(reglage, mode):
    serveur = Coffre()
    serveur.mode = mode
    respx.post(URL).mock(side_effect=serveur)
    with Client(reglage) as client, pytest.raises(SimpleSyncError) as e:
        client.ecrire("personnes/I1.md", "A ne pas ecrire", None)
    assert JETON not in str(e.value)
    assert serveur.notes["Recherche/personnes/I1.md"] == "# Fiche\n\nManuel\n"


@respx.mock
@pytest.mark.parametrize("mode", ["hash-faux", "tronque"])
def test_note_alteree_ou_inventaire_tronque_refuses(reglage, mode):
    serveur = Coffre()
    serveur.mode = mode
    respx.post(URL).mock(side_effect=serveur)
    with Client(reglage) as client, pytest.raises(SimpleSyncError):
        client.inventaire()
    assert serveur.mutations == 0


@respx.mock
@pytest.mark.parametrize("path", ["../autre.md", "/autre.md", ".obsidian/x.md", "x.txt", "x\\y.md", "x\ny.md"])
def test_chemin_refuse_avant_toute_requete(reglage, path):
    client = Client(reglage)
    with pytest.raises(SimpleSyncError):
        client.lire(path)
    assert len(respx.calls) == 0
    client.close()


@respx.mock
def test_prefixe_exterieur_collision_et_binaires(reglage):
    serveur = Coffre()
    serveur.notes["Recherche/image.png"] = "binaire-ignore"
    respx.post(URL).mock(side_effect=serveur)
    with Client(reglage) as client:
        assert list(client.inventaire()) == ["personnes/I1.md"]
        serveur.notes["Recherche/personnes/i1.md"] = "collision"
        with pytest.raises(SimpleSyncError, match="Collision"):
            client.inventaire()
        del serveur.notes["Recherche/personnes/i1.md"]
        serveur.notes["Autre/note.md"] = "hors prefixe"
        with pytest.raises(SimpleSyncError):
            client.inventaire()


def test_validation_backend_sans_reseau_et_identite_sans_jeton(reglage, monkeypatch):
    verifier_backend(reglage)
    identite = identite_backend(reglage)
    assert len(identite) == 24
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_JETON", "autre-secret")
    assert identite_backend(reglage) == identite
    assert not accord_automatique()
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_AUTO", "oui")
    assert accord_automatique()
    reglage.offline = True
    verifier_backend(reglage)
    with pytest.raises(SimpleSyncError):
        Client(reglage)


@pytest.mark.parametrize("nom,valeur", [("ACCORD_TRANSFERT", "non"), ("COFFRE", ""), ("PREFIXE", "")])
def test_accord_et_perimetre_requis(reglage, monkeypatch, nom, valeur):
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_" + nom, valeur)
    with pytest.raises(SimpleSyncError):
        verifier_backend(reglage)


def test_vivants_complets_refuses(reglage):
    reglage.notes_vivants = "complet"
    with pytest.raises(SimpleSyncError):
        verifier_backend(reglage)


@respx.mock
def test_volume_total_borne_pendant_les_lectures(reglage, monkeypatch):
    from genealogiste_mcp import simple_sync

    serveur = Coffre()
    serveur.notes = {f"Recherche/note{i}.md": "123456" for i in range(10)}
    monkeypatch.setattr(simple_sync, "MAX_COFFRE", 10)
    respx.post(URL).mock(side_effect=serveur)
    with Client(reglage) as client, pytest.raises(SimpleSyncError, match="volume"):
        client.inventaire()
    assert [nom for nom, _ in serveur.appels].count("read_note") == 2
