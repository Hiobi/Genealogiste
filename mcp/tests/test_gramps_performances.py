"""#447 : écritures Gramps plus rapides et jamais bloquées derrière une collecte réseau.

- voie de collecte : les outils de collecte réseau ont leur propre verrou, une proposition ou une écriture ne les
  attend pas ;
- journal des transactions lu de façon incrémentale, objets lourds relus à la demande ;
- rafraîchissement sans copie profonde de la base, base inchangée rendue telle quelle ;
- une seule lecture gramps_to_tree par instantané (propose, diff, load).
"""

from __future__ import annotations

import asyncio
import json
import threading
import time

import anyio
import pytest
from gramps_fake import FakeGrampsWeb
from test_gramps_backend import CIT_DEATH, make_app, seed

from genealogiste_mcp import outils, server
from genealogiste_mcp.gramps import mapping
from genealogiste_mcp.gramps.journal_transactions import JournalTransactions
from genealogiste_mcp.serveur_mcp import ServeurMCP


@pytest.fixture
def fake():
    with FakeGrampsWeb() as f:
        yield f


@pytest.fixture
def gapp(tmp_path, fake, tree):
    seed(fake, tree)
    a = make_app(tmp_path)
    yield a
    server.set_app(None)


# ---------------------------------------------------------------------------- voie de collecte

def test_voie_collecte_au_catalogue():
    assert {"archives_planche", "archive_image", "pistes_contexte", "gallica_texte"} <= outils.VOIE_COLLECTE
    assert all(outils.OUTILS[n] == (outils.RESEAU, outils.COLLECTE) for n in outils.VOIE_COLLECTE)
    # client Gramps Web partagé avec les écritures, contrôle de santé : sous le verrou global
    assert not {"gramps_recherche", "gramps_personne", "diagnostic"} & outils.VOIE_COLLECTE
    assert server.mcp.voie_collecte == set(outils.VOIE_COLLECTE)
    assert not server.mcp.voie_collecte & server.mcp.sans_verrou
    assert not {n for n, (_, c) in outils.OUTILS.items() if c in (outils.PROPOSITION, outils.ECRITURE)} \
        & server.mcp.voie_collecte


def _service():
    service = ServeurMCP("essai")
    service.intervalle_battement = 0
    en_cours = threading.Event()

    @service.tool()
    def collecte_lente() -> dict:
        en_cours.set()
        time.sleep(1.5)
        return {"ok": True}

    @service.tool()
    def autre_collecte() -> dict:
        return {"ok": True}

    @service.tool()
    def ecriture() -> dict:
        return {"ok": True}

    service.voie_collecte = {"collecte_lente", "autre_collecte"}
    return service, en_cours


def test_ecriture_non_bloquee_par_une_collecte():
    service, en_cours = _service()

    async def scenario():
        with anyio.fail_after(20):
            lente = asyncio.create_task(service.call_tool("collecte_lente", {}))
            while not en_cours.is_set():
                await asyncio.sleep(0.01)
            debut = time.monotonic()
            r = await service.call_tool("ecriture", {})
            duree = time.monotonic() - debut
            await lente
            return duree, r

    duree, r = asyncio.run(scenario())
    assert not r.is_error and duree < 1.0


def test_collectes_serialisees_entre_elles():
    service, en_cours = _service()

    async def scenario():
        with anyio.fail_after(20):
            lente = asyncio.create_task(service.call_tool("collecte_lente", {}))
            while not en_cours.is_set():
                await asyncio.sleep(0.01)
            debut = time.monotonic()
            await service.call_tool("autre_collecte", {})
            duree = time.monotonic() - debut
            await lente
            return duree

    assert asyncio.run(scenario()) > 1.0


def test_releve_d_hotes_propre_a_chaque_appel(app):
    http = app.http

    def appel(nom, sortie):
        def corps():
            releve = http.nouveau_releve()
            http.hotes_contactes.append(nom)
            time.sleep(0.05)
            sortie[nom] = list(http.hotes_contactes) == [nom] and releve is http.hotes_contactes
        import contextvars
        threading.Thread(target=contextvars.copy_context().run, args=(corps,)).start()

    sortie: dict = {}
    appel("a.example", sortie)
    appel("b.example", sortie)
    for _ in range(100):
        if len(sortie) == 2:
            break
        time.sleep(0.02)
    assert sortie == {"a.example": True, "b.example": True}
    assert not {"a.example", "b.example"} & set(http.hotes_contactes)  # rien n'a fui dans le relevé courant


# ---------------------------------------------------------------------------- journal des transactions

def _ecrire(path, *lignes, brut: bytes = b""):
    with path.open("ab") as fh:
        for e in lignes:
            fh.write((json.dumps(e) + "\n").encode())
        fh.write(brut)


def test_journal_incremental_et_champs_lourds(tmp_path, monkeypatch):
    path = tmp_path / "gramps-transactions.jsonl"
    j = JournalTransactions(path)
    assert j.entrees() == ([], [])
    _ecrire(path, {"id": "t1", "type": "transaction", "etat": "intention", "items": [{"x": 1}]},
            {"id": "t1", "etat": "envoyee", "items": [{"x": 2}]}, {"id": "t2", "etat": "intention"})
    entrees, mauvaises = j.entrees(10)
    assert mauvaises == [] and [e["id"] for e in entrees] == ["t1", "t2"]
    assert "items" not in entrees[0] and entrees[0]["etat"] == "envoyee"
    assert j.completer(entrees[0])["items"] == [{"x": 2}]  # la dernière ligne l'emporte
    assert j.completer(entrees[1]) == entrees[1]

    lues = []
    vrai = json.loads
    monkeypatch.setattr(json, "loads", lambda s, *a, **k: lues.append(s) or vrai(s, *a, **k))
    _ecrire(path, {"id": "t2", "etat": "terminee"})
    entrees, _ = j.entrees(10)
    assert len(lues) == 1 and entrees[1]["etat"] == "terminee"  # seule la ligne ajoutée est analysée
    lues.clear()
    j.entrees(10)
    assert lues == []
    monkeypatch.setattr(json, "loads", vrai)

    entrees[1]["etat"] = "modifiee par l'appelant"
    assert j.entrees(10)[0][1]["etat"] == "terminee"  # copies


def test_journal_ligne_partielle_corrompue_et_reecrit(tmp_path):
    path = tmp_path / "gramps-transactions.jsonl"
    j = JournalTransactions(path)
    _ecrire(path, {"id": "t1", "etat": "intention"}, brut=b'{"id": "t2", "eta')
    entrees, mauvaises = j.entrees(10)
    assert [e["id"] for e in entrees] == ["t1"] and mauvaises == [2]
    _ecrire(path, brut=b'\n')
    _ecrire(path, {"id": "t3", "etat": "intention", "items": [1]})
    entrees, mauvaises = j.entrees(10)
    assert [e["id"] for e in entrees] == ["t1", "t3"] and mauvaises == [2]
    assert j.completer(entrees[1])["items"] == [1]
    # dernière ligne complète sans saut de ligne : lue, objets compris, sans être mémorisée
    _ecrire(path, brut=b'{"id": "t4", "etat": "intention", "items": [4]}')
    entrees, _ = j.entrees(10)
    assert entrees[-1] == {"id": "t4", "etat": "intention", "items": [4]}
    # journal réécrit (plus court, puis même taille avec une autre tête) : relu en entier
    path.write_text(json.dumps({"id": "z1", "etat": "terminee"}) + "\n")
    assert [e["id"] for e in j.entrees(10)[0]] == ["z1"]
    path.write_text(json.dumps({"id": "z2", "etat": "terminee"}) + "\n")
    assert [e["id"] for e in j.entrees(10)[0]] == ["z2"]
    path.unlink()
    assert j.entrees(10) == ([], [])


def test_backend_transactions_completes_ou_legeres(gapp):
    p = server.arbre_proposer(CIT_DEATH, "Décès", "Acte lu.")
    server.arbre_appliquer(p["jeton"])
    complet = gapp.backend.transactions(10)
    leger = gapp.backend.transactions(10, complet=False)
    assert complet[-1]["items"] and "items" not in leger[-1]
    assert gapp.backend.transaction(p["jeton"])["items"] == complet[-1]["items"]
    assert gapp.backend.transaction("inconnue") is None
    st = server.arbre_statut_transaction(p["jeton"])
    assert st["etat"] == "appliquee" and st["transaction"]["items"]
    h = gapp.backend.history(5)
    assert h[0]["transaction"] == p["jeton"] and h[0]["objets"]  # résumé calculé sur les objets relus


# ---------------------------------------------------------------------------- instantané

def test_refresh_sans_changement_rend_la_meme_base(gapp, fake):
    db = gapp.backend.snapshot()
    assert gapp.backend.snapshot(fresh=True) is db
    lecture = gapp.backend._lecture()
    assert gapp.backend._lecture() is lecture


def test_refresh_copie_legere_base_d_origine_intacte(gapp, fake):
    db = gapp.backend.snapshot()
    h = fake.find("Person", "I2")["handle"]
    avant = db.get("Person", h)
    autre = next(k for k in db.all("Person") if k != h)
    fake.ui_edit("Person", "I2", lambda o: o["primary_name"].update(first_name="Marie-Anne"))
    neuf = gapp.backend.snapshot(fresh=True)
    assert neuf is not db
    assert db.get("Person", h) is avant and avant["primary_name"]["first_name"] != "Marie-Anne"
    assert neuf.get("Person", h)["primary_name"]["first_name"] == "Marie-Anne"
    assert neuf.get("Person", autre) is db.get("Person", autre)  # objets inchangés partagés
    assert server.arbre_personne("I2")["noms"][0]["prenoms"] == "Marie-Anne"


def test_proposition_une_seule_lecture_par_instantane(gapp, monkeypatch):
    gapp.backend.load()
    appels = []
    vrai = mapping.gramps_to_tree
    monkeypatch.setattr(mapping, "gramps_to_tree", lambda *a, **k: appels.append(1) or vrai(*a, **k))
    import genealogiste_mcp.gramps.backend as be
    monkeypatch.setattr(be, "gramps_to_tree", mapping.gramps_to_tree)
    p = server.arbre_proposer(CIT_DEATH, "Décès", "Acte lu.")
    assert "jeton" in p and appels == []  # writer et diff réutilisent la lecture de l'instantané


def test_copie_json():
    o = {"a": [1, {"b": "c"}, None, True, 1.5], "t": (1, 2)}
    c = mapping.copie_json(o)
    assert c == o and c is not o and c["a"] is not o["a"] and c["a"][1] is not o["a"][1]
