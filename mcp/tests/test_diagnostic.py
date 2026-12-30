"""#147 : outil diagnostic (contrôle, état, remède), aucun secret dans la sortie, /health sans authentification."""

from __future__ import annotations

import asyncio
import json
import sys

import httpx
import respx
import uvicorn

from genealogiste_mcp import diagnostic, outils, server, vivants_reglages

SECRETS = ("mdp-gramps-tres-secret", "jeton-matchid-secret", "jeton-mcp-secret", "appid-wikitree-secret",
           "identifiant-cache")


def _controle(res: dict, nom: str) -> dict:
    return next(c for c in res["controles"] if c["controle"] == nom)


def test_catalogue_et_hook():
    assert outils.OUTILS["diagnostic"] == (outils.RESEAU, outils.COLLECTE)


def test_diagnostic_hors_reseau(app):
    res = server.diagnostic(reseau=False)
    noms = {c["controle"] for c in res["controles"]}
    assert {"version", "configuration", "git", "uv", "droits", "espace_disque", "caches", "ocr",
            "propositions"} <= noms
    for c in res["controles"]:
        assert c["etat"] in ("ok", "attention", "erreur")
        if c["etat"] != "ok":
            assert c.get("remede"), c
    assert res["etat"] in ("ok", "attention", "erreur")
    assert _controle(res, "configuration")["etat"] == "ok"


@respx.mock
def test_simple_sync_depuis_env_sans_changer_le_coffre_local(tmp_path, monkeypatch, app_factory):
    from genealogiste_mcp.config import load_config

    env_file = tmp_path / "simple-sync.env"
    env_file.write_text(
        "GENEALOGISTE_SIMPLE_SYNC_URL=https://sync.example/mcp\n"
        "GENEALOGISTE_SIMPLE_SYNC_JETON=jeton-test-confidentiel\n"
        "GENEALOGISTE_SIMPLE_SYNC_COFFRE=coffre-prive\n"
        "GENEALOGISTE_SIMPLE_SYNC_PREFIXE=genealogie\n"
        "GENEALOGISTE_HOTES_AUTORISES=sync.example\n", encoding="utf-8")
    monkeypatch.setenv("GENEALOGISTE_ENV_FILE", str(env_file))
    cfg = load_config()
    app_factory(hotes_autorises=cfg.hotes_autorises)
    res = server.diagnostic(reseau=False)
    ctl = _controle(res, "simple_sync")
    assert ctl["backend_distant"] is False
    assert ctl["reseau_effectue"] is False
    assert ctl["reglages"] == {"url": True, "jeton": True, "coffre": True, "prefixe": True}
    texte = json.dumps(res)
    assert "jeton-test-confidentiel" not in texte
    assert "coffre-prive" not in texte
    assert "jeton-test-confidentiel" not in repr(cfg)
    assert not respx.calls
    assert _controle(res, "configuration")["valeurs"]["backend"] == "fichier"


@respx.mock
def test_simple_sync_diagnostic_reseau_trace_sans_lire_les_notes(tmp_path, monkeypatch, app_factory):
    coffre = tmp_path / "coffre"
    coffre.mkdir()
    note = coffre / "Note manuelle.md"
    note.write_text("Texte privé à ne pas envoyer.", encoding="utf-8")
    a = app_factory(notes_dir=coffre, hotes_autorises=["sync.example"])
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_URL", "https://sync.example/mcp")
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_JETON", "jeton-prive-test")
    monkeypatch.setattr(diagnostic, "SOURCES", {})
    methodes = []

    def repondre(request):
        appel = json.loads(request.content)
        methodes.append(appel["method"])
        assert "Texte privé" not in request.content.decode()
        if appel["method"] == "notifications/initialized":
            return httpx.Response(202)
        if appel["method"] == "initialize":
            resultat = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "obsisync", "version": "0.9.0"},
                        "capabilities": {"tools": {}}}
        else:
            assert appel["method"] == "tools/list"
            resultat = {"tools": [{"name": n} for n in
                                   ("list_vaults", "list_notes", "read_note", "search_notes", "recent_changes")]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": appel["id"], "result": resultat})

    respx.post("https://sync.example/mcp").mock(side_effect=repondre)
    res = server.diagnostic()
    ctl = _controle(res, "simple_sync")
    assert ctl["connexion"] == "ok" and ctl["backend_distant"] is False
    assert methodes == ["initialize", "notifications/initialized", "tools/list"]
    assert note.read_text(encoding="utf-8") == "Texte privé à ne pas envoyer."
    entrees = a.journal.entries(source="simple_sync")
    assert entrees and entrees[0]["statut"] == "positif"
    texte = json.dumps({"diagnostic": res, "journal": entrees})
    assert "jeton-prive-test" not in texte and "Texte privé" not in texte


def test_propositions_expirees_signalees(app):
    jeton = app.tokens.create({"type": "modification", "resume": ["x"]})
    path = app.tokens._path(jeton)
    rec = json.loads(path.read_text(encoding="utf-8"))
    rec["cree"] -= 7 * 3600
    path.write_text(json.dumps(rec), encoding="utf-8")
    c = _controle(server.diagnostic(reseau=False), "propositions")
    assert c["etat"] == "attention" and "expir" in c["detail"] and c["remede"]


def test_aucun_secret(app, monkeypatch):
    app.config.gramps_password = SECRETS[0]
    app.config.matchid_token = SECRETS[1]
    app.config.wikitree_app_id = SECRETS[3]
    app.config.gramps_url = f"https://{SECRETS[4]}:{SECRETS[0]}@gramps.example"
    monkeypatch.setenv("MCP_TOKEN", SECRETS[2])
    monkeypatch.setenv("GENEALOGISTE_GRAMPS_PASSWORD", SECRETS[0])
    texte = json.dumps(server.diagnostic(reseau=False), ensure_ascii=False)
    for s in SECRETS:
        assert s not in texte
    conf = _controle(server.diagnostic(reseau=False), "configuration")["valeurs"]
    assert conf["gramps_password"] == "défini" and conf["matchid_token"] == "défini"
    assert conf["gramps_url"] == "https://gramps.example"


@respx.mock
def test_sources_et_protection(app, monkeypatch):
    monkeypatch.setattr(diagnostic, "SOURCES", {"api_ok": "https://api.exemple.fr/",
                                                "archives_cf": "https://archives.exemple.fr/"})
    respx.get("https://api.exemple.fr/").mock(return_value=httpx.Response(200, text="ok"))
    respx.get("https://archives.exemple.fr/").mock(
        return_value=httpx.Response(403, headers={"cf-mitigated": "challenge"},
                                   text="<title>Just a moment...</title> cloudflare"))
    res = server.diagnostic()
    assert _controle(res, "source:api_ok")["etat"] == "ok"
    cf = _controle(res, "source:archives_cf")
    assert cf["etat"] == "attention" and cf["verdict"] == "protection" and cf["remede"]
    assert app.journal.entries(source="diagnostic")  # requêtes tracées


def test_diagnostic_quand_l_initialisation_echoue(tmp_path, monkeypatch):
    monkeypatch.setenv("GENEALOGISTE_DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("GENEALOGISTE_CACHE", str(tmp_path / "c.sqlite"))
    monkeypatch.setenv("GENEALOGISTE_BACKEND", "mauvais")
    server.set_app(None)
    try:
        res = server.diagnostic(reseau=False)
    finally:
        server.set_app(None)
    c = _controle(res, "configuration")
    assert c["etat"] == "erreur" and "GENEALOGISTE_BACKEND" in c["detail"] and c["remede"]
    assert res["etat"] == "erreur"


def test_health_sans_authentification(monkeypatch, tmp_path):
    lancements = []
    monkeypatch.setenv("GENEALOGISTE_DATA_DIR", str(tmp_path / "d"))
    monkeypatch.setenv("GENEALOGISTE_CACHE", str(tmp_path / "c.sqlite"))
    monkeypatch.setenv("MCP_TOKEN", "jeton-sante")
    monkeypatch.setattr(sys, "argv", ["genealogiste-mcp", "--transport", "streamable-http", "--port", "9877"])
    monkeypatch.setattr(uvicorn, "run", lambda asgi, **kw: lancements.append(asgi))
    server.main()
    asgi = lancements[0]

    async def requetes():
        transport = httpx.ASGITransport(app=asgi, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:9877") as client:
            r = await client.get("/health")
            assert r.status_code == 200
            corps = r.json()
            assert corps["statut"] == "ok" and corps["version"]
            assert set(corps) <= {"statut", "version"}
            assert (await client.get("/mcp")).status_code == 401  # le reste reste protégé
    asyncio.run(requetes())


def test_dockerfile_utilise_health():
    from pathlib import Path
    docker = (Path(server.__file__).resolve().parents[2] / "Dockerfile").read_text(encoding="utf-8")
    assert "/health" in docker


def test_diagnostic_n_utilise_que_la_config_de_l_app(app, monkeypatch):
    """Le diagnostic d'une App en place ne relit pas l'environnement (ni le .env du répertoire par défaut)."""
    import os

    import genealogiste_mcp.server as srv

    monkeypatch.setattr(srv, "load_config", lambda: (_ for _ in ()).throw(AssertionError("load_config appelé")))
    avant = dict(os.environ)
    server.diagnostic(reseau=False)
    assert dict(os.environ) == avant


# ------------------------------------------------------------------- recherche de personnes vivantes (lot 1)


def test_etat_ferme_par_defaut(app):
    e = vivants_reglages.etat(app.config)
    assert e == {"recherche": "non", "contact": "non", "recherche_effective": False, "mises_en_garde": []}


def test_recherche_sans_effet_en_ecriture_interdite(config_factory):
    assert vivants_reglages.recherche_ouverte(config_factory(vivants_recherche="oui", ecriture="interdite")) is False
    assert vivants_reglages.recherche_ouverte(config_factory(vivants_recherche="oui+autonome",
                                                             ecriture="interdite")) is True


def test_recherche_ouverte_selon_reglage(config_factory):
    assert vivants_reglages.recherche_ouverte(config_factory()) is False
    assert vivants_reglages.recherche_ouverte(config_factory(vivants_recherche="oui")) is True
    assert vivants_reglages.recherche_ouverte(config_factory(vivants_recherche="oui+autonome")) is True


def test_etat_mises_en_garde(config_factory):
    e = vivants_reglages.etat(config_factory(vivants_recherche="oui"))
    assert e == {"recherche": "oui", "contact": "non", "recherche_effective": True,
                 "mises_en_garde": [vivants_reglages.MISE_EN_GARDE_RECHERCHE]}
    e = vivants_reglages.etat(config_factory(vivants_recherche="oui", vivants_contact="oui", ecriture="interdite"))
    assert e["recherche_effective"] is False  # le réglage reste ouvert : la mise en garde est due
    assert e["mises_en_garde"] == [vivants_reglages.MISE_EN_GARDE_RECHERCHE, vivants_reglages.MISE_EN_GARDE_CONTACT]


def test_mises_en_garde_texte():
    """Texte arrêté avec le mainteneur (plan du lot 1, tâche 3), copie fixe : toute retouche du module doit être
    voulue et relue, d'où l'égalité sur le texte entier."""
    assert vivants_reglages.MISE_EN_GARDE_RECHERCHE == (
        "Recherche de personnes vivantes ouverte (GENEALOGISTE_VIVANTS_RECHERCHE). Les nom, prénoms, date et lieu de "
        "naissance de personnes vivantes partent vers des services tiers et sont inscrits au journal de recherche, "
        "qui peut être poussé vers un dépôt distant. Deux cadres prévus : usage personnel sur un arbre privé, ou "
        "usage professionnel dans le cadre d'un mandat ; dans le second le RGPD s'applique en entier et le "
        "professionnel en répond. Rien de ce qui concerne un vivant ne doit être publié : exports publics et billets "
        "restent masqués. Une personne peut être exclue de toute recherche (marquer_exclu).")
    # la parenthèse dit ce que le réglage fait aujourd'hui (borne du courrier), sans rien annoncer d'un lot futur
    assert vivants_reglages.MISE_EN_GARDE_CONTACT == (
        "Contact de personnes vivantes ouvert (GENEALOGISTE_VIVANTS_CONTACT). Le répertoire et le courrier "
        "s'ouvrent aux particuliers vivants (réglage fermé : un courrier qui nomme un vivant ne part que vers une "
        "mairie, un service d'archives ou une paroisse du répertoire ; ouvert : il peut partir vers un "
        "particulier). Une adresse n'est jamais devinée : elle vient de l'utilisateur ou d'une source qu'il a "
        "validée. Chaque envoi demande un accord explicite. La personne contactée peut s'opposer à tout échange : "
        "elle est alors exclue de toute recherche (marquer_exclu). L'utilisateur répond de ce qui est envoyé.")
    assert "ultérieur" not in vivants_reglages.MISE_EN_GARDE_CONTACT


def test_diagnostic_reglages_fermes(app):
    c = _controle(server.diagnostic(reseau=False), "vivants_reglages")
    assert c["etat"] == "ok" and "remede" not in c
    assert c["reglages"] == vivants_reglages.etat(app.config)
    assert vivants_reglages.MISE_EN_GARDE_RECHERCHE not in c["detail"]


def test_diagnostic_montre_reglages(app_recherche_ouverte):
    res = server.diagnostic(reseau=False)
    c = _controle(res, "vivants_reglages")
    assert c["etat"] == "attention"
    assert vivants_reglages.MISE_EN_GARDE_RECHERCHE in c["detail"]
    assert vivants_reglages.MISE_EN_GARDE_CONTACT not in c["detail"]
    assert "GENEALOGISTE_VIVANTS_RECHERCHE=non" in c["remede"]
    assert "GENEALOGISTE_GIT_REMOTE" not in c["detail"]
    assert res["etat"] == "attention"


def test_diagnostic_reglages_depot_distant_et_contact(app_factory):
    depot = "https://utilisateur:secret-depot@git.example/arbre.git"
    app_factory(vivants_recherche="oui+autonome", vivants_contact="oui", git_remote=depot)
    c = _controle(server.diagnostic(reseau=False), "vivants_reglages")
    assert c["etat"] == "attention"
    assert "GENEALOGISTE_GIT_REMOTE" in c["detail"] and "git.example" not in json.dumps(c, ensure_ascii=False)
    assert vivants_reglages.MISE_EN_GARDE_CONTACT in c["detail"]


def test_diagnostic_reglages_sans_effet(app_factory):
    app_factory(vivants_recherche="oui", ecriture="interdite")
    c = _controle(server.diagnostic(reseau=False), "vivants_reglages")
    assert c["etat"] == "attention" and "sans effet" in c["detail"] and "oui+autonome" in c["detail"]
    assert c["reglages"]["recherche_effective"] is False


def test_diagnostic_depot_distant_sans_recherche(app_factory):
    app_factory(git_remote="https://git.example/arbre.git")
    assert _controle(server.diagnostic(reseau=False), "vivants_reglages")["etat"] == "ok"


def test_check_affiche_les_reglages(app_recherche_ouverte, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["genealogiste-mcp", "--check"])
    monkeypatch.setattr(server, "verifier_demarrage", lambda: None)
    server.main()
    sortie = capsys.readouterr().out
    assert "Recherche de personnes vivantes : oui (effective) ; contact : non" in sortie
    assert vivants_reglages.MISE_EN_GARDE_RECHERCHE in sortie


def test_check_reglages_fermes(app, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["genealogiste-mcp", "--check"])
    monkeypatch.setattr(server, "verifier_demarrage", lambda: None)
    server.main()
    sortie = capsys.readouterr().out
    assert "Recherche de personnes vivantes : non ; contact : non" in sortie
    assert vivants_reglages.MISE_EN_GARDE_RECHERCHE not in sortie
