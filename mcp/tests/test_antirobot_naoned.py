"""#489 : vérification de navigateur de la plateforme Naoned / Mnesys (preuve de travail, cookie js_challenge_pow)
et 403 à corps vide qui l'accompagne, reconnus comme blocages anti-robot : arrêt à la première réponse, coupe-circuit,
exclusion en cas de récidive, suite pour l'utilisateur, plafond journalier préservé. Le plugin ne résout rien.
Page relevée le 2026-12-26 (jeton neutralisé) ; aucun réseau."""

from __future__ import annotations

import importlib.util
import time
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx

from genealogiste_mcp import acces_archives, archives, server
from genealogiste_mcp.http import NAONED, HttpClient, SourceError, _protection
from genealogiste_mcp.politique_acces import PolitiqueAcces

PAGE = (Path(__file__).parent / "fixtures" / "naoned_defi" / "verification.html").read_text(encoding="utf-8")
HOTE = "archivesdepartementales.lenord.fr"
API = f"https://{HOTE}/visualizer/api"
SOURCE = "ark:/33518/registre"
ONZE = ("AD14", "AD19", "AD39", "AD51", "AD55", "AD58", "AD59", "AD69", "AD90", "AD91", "AD972")
AILLEURS = "https://archives.exemple.fr/visualizer/api"  # hôte absent du référentiel


def _page(statut: int = 200, corps: str = PAGE, ctype: str = "text/html; charset=utf-8") -> httpx.Response:
    return httpx.Response(statut, text=corps, headers={"Content-Type": ctype})


def _vide() -> httpx.Response:
    return httpx.Response(403, content=b"")


def _refus(client, url) -> SourceError:
    with pytest.raises(SourceError) as exc:
        client.get(url, use_cache=False)
    return exc.value


# ---------------------------------------------------------------- détection de la page

@pytest.mark.parametrize("statut", [200, 403, 503])
def test_page_de_verification_reconnue(statut):
    assert _protection(_page(statut)) == NAONED == "preuve de travail Naoned"


@pytest.mark.parametrize("statut", [404, 500])
def test_page_de_verification_hors_statuts_de_defi(statut):
    assert _protection(_page(statut)) is None


@pytest.mark.parametrize(("ctype", "corps"), [
    # Texte qui cite les noms sans script.
    ("text/html", "<html><p>Le cookie js_challenge_pow= et le compteur js_challenge_tries protègent le site ; "
                  "document.cookie n'est lu que par le script.</p></html>"),
    # Extrait de code affiché dans une page de documentation, hors de tout script.
    ("text/html", '<html><pre>var K = "js_challenge_tries"; document.cookie = "js_challenge_pow=" + v;</pre></html>'),
    # Marqueurs répartis dans des scripts distincts, ou incomplets.
    ("text/html", '<html><script>var K = "js_challenge_tries";</script>'
                  '<script>document.cookie = "js_challenge_pow=1";</script></html>'),
    ("text/html", '<html><script>document.cookie = "js_challenge_pow=1";</script></html>'),
    # Réponse d'API ou texte brut qui contient la page.
    ("application/json", '{"extrait": ' + '"<script>js_challenge_tries js_challenge_pow= document.cookie</script>"}'),
    ("text/plain", PAGE),
])
def test_page_qui_cite_les_marqueurs_n_est_pas_un_defi(ctype, corps):
    assert _protection(_page(200, corps, ctype)) is None


def test_reponse_ordinaire_de_l_api_naoned_inchangee():
    # Signature de l'API encore servie par AD25 et AD27 le 2026-12-26.
    assert _protection(httpx.Response(400, json={"message": "Unable to handle this request"})) is None


def test_aucun_calcul_ni_cookie_rejoue(app):
    with respx.mock as routes:
        route = routes.get(API).mock(return_value=_page())
        exc = _refus(app.http, API)
    assert exc.bloque_antirobot and exc.protection == NAONED and exc.status == 200
    assert "aucune tentative de contournement" in str(exc)
    assert route.call_count == 1  # la page n'est ni rechargée ni résolue
    assert "cookie" not in {k.lower() for k in route.calls[0].request.headers}
    assert not app.http.client.cookies


# ---------------------------------------------------------------- parcours outils, coupe-circuit, plafond

def test_defi_arrete_les_requetes_sans_entamer_le_plafond(app):
    jour = date.today().isoformat()
    with respx.mock as routes:
        route = routes.route(host=HOTE).mock(return_value=_page())
        premier = server.archives_naviguer(SOURCE, page=1, pas=3)
        suivants = [server.archives_naviguer(SOURCE, page=n, pas=3) for n in (4, 7)]
        suivants.append(server.archive_image(SOURCE, page=1))
        suivants.append(server.archives_naviguer(SOURCE, page=1, pas=3))  # même appel : échec mémorisé
    assert route.call_count == 1  # une seule requête émise, tous outils confondus
    assert app.cache.compteurs_jour(jour) == {HOTE: 1}  # plafond journalier : une unité, pas cinq
    assert app.http.plafond.limite(HOTE)[0] > 0
    for r in (premier, *suivants):
        assert r["statut"] == "bloque_antirobot" and r["protection"] == NAONED and r["service"] == "AD59"
        assert r["suite"]["relancer"] is False and r["suite"]["navigateur_serveur"] is False
        assert {"source_collee", "piece_archiver", "media_enregistrer"} <= set(r["suite"]["reprise"])
        assert r["tache_manuelle"]["statut"] == "a_faire"
    assert premier["suite"]["ouvrir"].startswith(API)
    assert all(r.get("coupe_circuit") or r.get("echec_memorise") for r in suivants)
    obs = server.archives_service(code="AD59")["defi_observe"]
    assert obs["protection"] == NAONED and obs["detections"] == 1 and obs["statut_http"] == 200


@respx.mock
def test_recidive_exclut_l_hote(app):
    route = respx.get(API).mock(return_value=_page())
    client = HttpClient(app.cache, "tests", sleeper=lambda s: None, exclusion_ttl=7 * 86400)
    assert not _refus(client, API).exclusion
    app.cache.purge("coupe_circuit")  # nouvel essai explicite de l'utilisateur
    recidive = _refus(client, API + "?vue=2")
    assert recidive.bloque_antirobot and recidive.exclusion and recidive.reessayer_apres > 6 * 86400
    exclu = _refus(client, API + "?vue=3")
    assert exclu.exclusion and exclu.coupe_circuit and route.call_count == 2


# ---------------------------------------------------------------- 403 à corps vide

def test_403_vide_sur_hote_declare_par_le_referentiel(app):
    assert app.http.politique.protection_declaree(HOTE) == "preuve_de_travail"
    with respx.mock as routes:
        route = routes.route(host=HOTE).mock(return_value=_vide())
        premier = server.archives_naviguer(SOURCE, page=1, pas=3)
        second = server.archive_image(SOURCE, page=1)
    assert route.call_count == 1
    assert app.cache.compteurs_jour(date.today().isoformat()) == {HOTE: 1}
    for r in (premier, second):
        assert r["statut"] == "bloque_antirobot" and r["protection"] == NAONED and r["service"] == "AD59"
        assert r["suite"]["relancer"] is False
    assert "refus sans corps" in premier["erreur"]


@respx.mock
def test_403_vide_sur_hote_inconnu_reste_un_refus_ordinaire(app):
    respx.get(AILLEURS).mock(return_value=_vide())
    exc = _refus(app.http, AILLEURS)
    assert exc.status == 403 and not exc.bloque_antirobot and "accès refusé" in str(exc)
    assert app.cache.defi_antirobot("archives.exemple.fr") is None


@respx.mock
def test_403_vide_sur_service_naoned_sans_defi_releve(app):
    # AD25 répond encore normalement : son 403 éventuel n'est pas attribué à la vérification.
    url = "https://archives.doubs.fr/visualizer/api"
    respx.get(url).mock(return_value=_vide())
    assert not _refus(app.http, url).bloque_antirobot


@respx.mock
def test_403_avec_corps_sur_hote_declare_reste_ordinaire(app):
    respx.get(API).mock(return_value=httpx.Response(403, text="<html><title>Forbidden</title></html>",
                                                    headers={"Content-Type": "text/html"}))
    assert not _refus(app.http, API).bloque_antirobot


@respx.mock
def test_403_vide_apres_un_defi_observe_recemment(app):
    # Hôte hors référentiel : la page de vérification vient d'y être vue, le 403 muet qui suit lui est rattaché.
    route = respx.get(AILLEURS).mock(side_effect=[_page(), _vide(), _vide()])
    horloge = [time.time()]
    client = HttpClient(app.cache, "tests", sleeper=lambda s: None, horloge_murale=lambda: horloge[0])
    assert _refus(client, AILLEURS).protection == NAONED
    app.cache.purge("coupe_circuit")
    muet = _refus(client, AILLEURS + "?vue=2")
    assert muet.bloque_antirobot and muet.protection == NAONED and muet.status == 403
    # Passé la fenêtre de récidive, l'observation ne vaut plus : refus ordinaire.
    app.cache.purge("coupe_circuit")
    horloge[0] += 31 * 86400
    assert not _refus(client, AILLEURS + "?vue=3").bloque_antirobot
    assert route.call_count == 3


@respx.mock
def test_403_vide_apres_un_defi_d_une_autre_nature(app):
    respx.get(AILLEURS).mock(side_effect=[httpx.Response(503, headers={"cf-mitigated": "challenge"}, text="Défi"),
                                          _vide()])
    client = HttpClient(app.cache, "tests", sleeper=lambda s: None)
    assert _refus(client, AILLEURS).protection == "Cloudflare"
    app.cache.purge("coupe_circuit")
    assert not _refus(client, AILLEURS + "?vue=2").bloque_antirobot


def test_403_sans_longueur_en_mode_statut_reste_ordinaire(app):
    # parse="status" ne lit pas le corps : sans Content-Length: 0, le refus ne peut pas être qualifié.
    with respx.mock as routes:
        routes.get(API).mock(return_value=httpx.Response(403, text="refus"))
        with pytest.raises(SourceError) as exc:
            app.http.get(API, parse="status", use_cache=False)
    assert not exc.value.bloque_antirobot


# ---------------------------------------------------------------- référentiel, politique

def test_referentiel_declare_la_verification_des_onze_services():
    assert "preuve_de_travail" in acces_archives.PROTECTIONS
    assert archives.validate() == []
    declares = archives.protections()
    for code in ONZE:
        s = archives.by_code(code)
        acces = s["visionneuse_acces"]
        assert acces["protection"] == "preuve_de_travail" and acces["protection_releve_le"] == "2026-12-26"
        assert acces["protection_reference"].endswith("/visualizer/api") and "#489" in acces["protection_note"]
        hote = httpx.URL(s["site"]).host
        assert declares[hote] == "preuve_de_travail"
        vue = archives.service(code=code)
        assert vue["consultation_manuelle"]["protection"] == "preuve_de_travail"
        assert vue["acces_vps"]["verdict"] == "defi" and vue["acces_vps"]["date_mesure"].startswith("2026-12-26")
    assert "Cloudflare" in archives.by_code("AD59")["visionneuse_acces"]["protection_note"]
    for code in ("AD25", "AD27"):  # encore servis normalement le 2026-12-26
        assert archives.by_code(code)["visionneuse_acces"]["protection"] is None
        assert "consultation_manuelle" not in archives.service(code=code)


def test_politique_protection_declaree_par_hote_exact():
    politique = PolitiqueAcces(services={}, protections={"www.archives.exemple.fr": "preuve_de_travail"})
    assert politique.protection_declaree("archives.exemple.fr") == "preuve_de_travail"
    assert politique.protection_declaree("WWW.archives.exemple.fr:443") == "preuve_de_travail"
    assert politique.protection_declaree("forum.archives.exemple.fr") is None  # pas les sous-domaines
    assert PolitiqueAcces(services={}).protection_declaree("archives.exemple.fr") is None


def test_recherche_de_registres_bloquee_rend_la_main(app):
    with respx.mock as routes:
        route = routes.route(host=HOTE).mock(return_value=_page())
        res = server.archives_registres(service="AD59", commune="Somain", annee=1860, type_acte="N")
        encore = server.archives_registres(service="AD59", commune="Douai", annee=1860, type_acte="N")
    assert route.call_count == 1
    for r in (res, encore):
        assert r["statut"] == "bloque_antirobot" and r["protection"] == NAONED
        assert r["suite"]["relancer"] is False and r["suite"]["ouvrir"]


# ---------------------------------------------------------------- recette planifiée (#446)

def _recette_live():
    chemin = Path(__file__).parent / "test_archives_live.py"
    spec = importlib.util.spec_from_file_location("recette_archives_live", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("code", ["AD59", "AD14"])
@pytest.mark.parametrize("reponse", [_page, _vide], ids=["page", "403_vide"])
def test_recette_planifiee_rend_le_verdict_defi(tmp_path, monkeypatch, code, reponse):
    """La recette d'un service en vérification s'arrête sur « protection » (verdict defi) : ni échec de contrat
    ni réessai. Le corps de la recette réelle est exécuté tel quel, réseau simulé."""
    recette = _recette_live()
    monkeypatch.setattr(recette, "ECRIRE", True)
    monkeypatch.setattr(recette, "ENVIRONNEMENT", "vps")
    monkeypatch.setattr(archives, "RECETTES", tmp_path / "recettes.json")
    service = archives.by_code(code)
    hote = httpx.URL(service["site"]).host
    with respx.mock as routes:
        route = routes.route(host=hote).mock(return_value=reponse())
        with pytest.raises(pytest.skip.Exception, match="protection à l'étape archives_naviguer"):
            recette.test_recette_reelle(service, tmp_path, "")
    assert route.call_count == 1
    resultat = archives.recette(code)
    assert resultat["resultat"] == "protection" and NAONED in resultat["detail"]
    assert resultat["mesures"]["vps"]["verdict"] == "defi"
