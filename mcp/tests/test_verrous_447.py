"""#447 : verrous d'appel distincts — un outil réseau long (archives_planche, pistes_contexte…) ne bloque plus
arbre_proposer / arbre_appliquer ; les écritures restent sérialisées entre elles ; relevé d'hôtes propre à chaque
appel. Données fictives, aucun accès réseau."""

from __future__ import annotations

import asyncio
import json
import shutil
import threading
import time
from datetime import date

import anyio
import pytest

from genealogiste_mcp import exploitation, outils, server
from genealogiste_mcp import http as http_mod
from genealogiste_mcp.config import Config

ARBRE = {"arbre_proposer", "arbre_appliquer", "arbre_annuler_modification", "arbre_importer_gedcom",
         "propositions_reprendre", "propositions_deposer", "gramps_tirer", "gramps_synchroniser",
         "gramps_bascule_appliquer", "pieces_appliquer", "notes_generer", "enquete_noter"}


@pytest.fixture
def napp(tmp_path, fixtures):
    cfg = Config(data_dir=tmp_path / "donnees", cache_path=tmp_path / "cache.sqlite",
                 notes_dir=tmp_path / "vault", sosa_racine="I3")
    a = server.App(cfg, sleeper=lambda s: None)
    server.set_app(a)
    shutil.copy(fixtures / "famille.ged", a.store.path)
    a.store.write(a.store.load())
    a.store.commit("fixture")
    a.notes.today = lambda: date(2026, 11, 4)
    yield a
    a.attendre_notes(30)
    server.set_app(None)


def _proposer() -> str:
    r = server.arbre_proposer([{"op": "modifier_personne", "id": "I1",
                                "noms": [{"prenoms": "Jean-Baptiste", "nom": "MARTIN"}]}], "Prénom", "test", None)
    assert "jeton" in r, r
    return r["jeton"]


def _planche_lente(monkeypatch, duree: float = 2.5) -> threading.Event:
    """archives_planche dont la « requête » dure ``duree`` s (temps réseau simulé) et contacte un hôte fictif."""
    en_cours = threading.Event()

    def lente(ctx, *a, **kw):
        http_mod.noter_hote(ctx.http.hotes_contactes, "archives.exemple.test")
        en_cours.set()
        time.sleep(duree)
        return {"planche": "fictive"}

    monkeypatch.setattr(server.planche, "planche", lente)
    return en_cours


async def _attendre(evt: threading.Event) -> None:
    while not evt.is_set():
        await asyncio.sleep(0.02)


def test_catalogue_des_verrous():
    sources, exclusif = outils.VERROU_SOURCES, outils.VERROU_EXCLUSIF
    assert {"archives_planche", "archive_image", "pistes_contexte", "contexte_local", "gallica_texte",
            "presse_recherche", "archives_registres", "wikitree_recherche"} <= sources
    assert all(outils.OUTILS[n] == (outils.RESEAU, outils.COLLECTE) for n in sources)
    assert not sources & server.mcp.sans_verrou and not sources & exclusif
    assert not sources & ARBRE and not any(n.startswith(("gramps_", "arbre_", "notes_")) for n in sources)
    assert server.mcp.verrou_sources == sources and server.mcp.verrou_exclusif == exclusif
    assert "arbre_appliquer" not in server.mcp.sans_verrou | sources | exclusif  # verrou général seul
    # tout autre utilisateur du client HTTP des sources prend aussi le verrou « sources » (jamais deux requêtes à la
    # fois) ; les outils Gramps Web ont leur propre client
    reseau = {n for n, (effet, _) in outils.OUTILS.items() if effet in (outils.RESEAU, outils.IDENTIFIANTS)}
    assert {n for n in reseau - sources if not n.startswith("gramps_")} <= exclusif
    assert {"cache_purger", "gramps_dater_lieux", "diagnostic", "piece_archiver"} <= exclusif


def test_outil_reseau_long_ne_bloque_pas_arbre_appliquer(napp, monkeypatch):
    jeton = _proposer()
    en_cours = _planche_lente(monkeypatch, 8.0)

    async def scenario():
        with anyio.fail_after(30):
            lecture = asyncio.create_task(server.mcp.call_tool("archives_planche", {"source": "fictive", "de": 1}))
            await _attendre(en_cours)
            debut = time.monotonic()
            prop = await server.mcp.call_tool("arbre_proposer", {
                "operations": [{"op": "modifier_personne", "id": "I2", "noms": [{"prenoms": "Marie-Anne",
                                                                              "nom": "DUPONT"}]}],
                "titre": "Prénom", "justification": "test"})
            ecriture = await server.mcp.call_tool("arbre_appliquer", {"jeton": jeton})
            duree = time.monotonic() - debut
            pendant = not lecture.done()
            planche = await lecture
            return duree, pendant, prop, ecriture, planche

    duree, pendant, prop, ecriture, planche = asyncio.run(scenario())
    assert not prop.is_error and not ecriture.is_error and not planche.is_error
    assert "jeton" in prop.content[0].text
    assert pendant and duree < 7.0  # servis pendant la lecture d'archive (8 s), sans l'attendre
    assert napp.store.load().personnes["I1"].noms[0].prenoms == "Jean-Baptiste"
    # relevé d'hôtes propre à chaque appel (journal d'exploitation), malgré le parallélisme
    lignes = [json.loads(x) for x in exploitation.chemin_journal(napp.config).read_text(encoding="utf-8").splitlines()]
    par_outil = {x["outil"]: x for x in lignes}
    assert par_outil["archives_planche"]["hotes"] == ["archives.exemple.test"]
    assert "hotes" not in par_outil["arbre_appliquer"] and "hotes" not in par_outil["arbre_proposer"]


def test_outils_reseau_serialises_entre_eux(napp, monkeypatch):
    en_cours = _planche_lente(monkeypatch, 1.0)

    async def scenario():
        with anyio.fail_after(30):
            premiere = asyncio.create_task(server.mcp.call_tool("archives_planche", {"source": "a", "de": 1}))
            await _attendre(en_cours)
            debut = time.monotonic()
            await server.mcp.call_tool("archives_planche", {"source": "b", "de": 1})
            await premiere
            return time.monotonic() - debut

    assert asyncio.run(scenario()) >= 1.5  # la seconde a attendu la première (≈ 1 s) puis duré ≈ 1 s


def test_ecritures_toujours_serialisees_entre_elles(napp, monkeypatch):
    jeton = _proposer()
    vrai = napp.backend.apply
    en_cours = threading.Event()

    def lent(j):
        en_cours.set()
        time.sleep(1.0)
        return vrai(j)

    monkeypatch.setattr(napp.backend, "apply", lent)

    async def scenario():
        with anyio.fail_after(30):
            ecriture = asyncio.create_task(server.mcp.call_tool("arbre_appliquer", {"jeton": jeton}))
            await _attendre(en_cours)
            debut = time.monotonic()
            await server.mcp.call_tool("arbre_proposer", {
                "operations": [{"op": "modifier_personne", "id": "I2", "noms": [{"prenoms": "Marie-Anne",
                                                                              "nom": "DUPONT"}]}],
                "titre": "Prénom", "justification": "test"})
            fini_avant = ecriture.done()
            await ecriture
            return time.monotonic() - debut, fini_avant

    duree, fini_avant = asyncio.run(scenario())
    assert fini_avant and duree >= 0.7  # la proposition a attendu la fin de l'écriture


def test_outil_exclusif_attend_les_outils_reseau(napp, monkeypatch):
    en_cours = _planche_lente(monkeypatch, 1.0)

    async def scenario():
        with anyio.fail_after(30):
            lecture = asyncio.create_task(server.mcp.call_tool("archives_planche", {"source": "a", "de": 1}))
            await _attendre(en_cours)
            await server.mcp.call_tool("cache_purger", {})
            return lecture.done()

    assert asyncio.run(scenario())  # la purge du cache a attendu la fin de la lecture d'archive
