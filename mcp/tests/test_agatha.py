"""Archives de l'État en Belgique (AGATHA, #420) : référentiel, délais belges, liens, pistes, recherche de
registres, fiche et connexion. Réponses synthétiques à la forme relevée le 2 décembre 2026 ; aucun réseau, aucun
compte réel. Images (#422) : test_agatha_images.py."""

from __future__ import annotations

import json
from datetime import date
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from genealogiste_mcp import archives, be_sources, server
from genealogiste_mcp.config import load_config
from genealogiste_mcp.politique_acces import SERVICES
from genealogiste_mcp.sources import agatha, registres

TOURNAI = "Tournai, Hainaut, Belgique"
COMMUNES = [
    {"label": "Tournai", "value": "Tournai", "CURRENT_NAME": "Tournai", "PLACEPOINT_ID": "1817", "PARISHES_ID": 0},
    {"label": "Barry (Tournai)", "value": "Barry (Tournai)", "CURRENT_NAME": "Barry (Tournai)",
     "PLACEPOINT_ID": "1823", "PARISHES_ID": 0},
    {"label": "Barry (Ailleurs)", "value": "Barry (Ailleurs)", "CURRENT_NAME": "Barry (Ailleurs)",
     "PLACEPOINT_ID": "9001", "PARISHES_ID": -1},
    {"label": "Ere (Tournai)", "value": "Ere (Tournai)", "CURRENT_NAME": "Ere (Tournai)", "PLACEPOINT_ID": "1846",
     "PARISHES_ID": -1},
]
PAROISSES = [{"PARISH_ID": "1620", "PLACE_NAME": "Notre-Dame"}, {"PARISH_ID": "1621", "PLACE_NAME": "Saint Brice"}]
NAISSANCES = {"BOOKPARTPLACE_ID": "99821", "NEW_MUNICIPALITIES": "Tournai", "OLD_MUNICIPALITIES": "Tournai",
              "PLACE_NAME": None, "FULL_PARISH_NAME": None, "START_DAY": "1", "START_MONTH": "1",
              "START_YEAR": "1846", "END_DAY": "31", "END_MONTH": "12", "END_YEAR": "1850",
              "BOOK_LAST_MODIF_DATE": "19/01/2022", "DESCRIPTION": "Actes de naissances", "BOOKPART_ID": "213893",
              "FULL_REMARKS": None, "PUBLISH_DATE_REF": "22/04/2026", "EDITORIALFORMBASE_ID": "1", "ISINDEX": "0",
              "NOTES": None, "AVAILABLE": "1"}
BAPTEMES = {**NAISSANCES, "DESCRIPTION": "Actes de baptêmes", "BOOKPART_ID": "300001", "START_DAY": "-1",
            "START_MONTH": "0", "START_YEAR": "1700", "END_DAY": "-1", "END_MONTH": "-1", "END_YEAR": "1712",
            "FULL_PARISH_NAME": "Saint Brice", "AVAILABLE": "0", "NOTES": "<b>Lacune</b> 1705"}
VISIONNEUSE = ('<html><head><title>Mirador Viewer</title><script>var manifest_path = "https://agatha.arch.be/fr//data/'
               'json/527/527_9999_999/527_9999_999_1354277_000/527_9999_999_1354277_000.json";</script></head><body>'
               "{message}</body></html>")
MANIFESTE = ("https://agatha.arch.be/fr//data/json/527/527_9999_999/527_9999_999_1354277_000/"
             "527_9999_999_1354277_000.json")
SERVICE = "https://i3f.arch.be/iiif/527/527_9999_999_1354277_000/527_9999_999_1354277_000_0_0001.jp2"
VUES = {"label": "", "attribution": "AGR Copyright", "sequences": [{"canvases": [{
    "@id": MANIFESTE + "/canvas/1", "label": "p. 1", "images": [{"resource": {
        "@id": SERVICE + "/full/full/0/default.jpg", "@type": "dctypes:Image", "service": {"@id": SERVICE}}}]}]}]}
MOT_DE_PASSE = "S3cret!motdepasse"


def _reponse(docs: list[dict], total: int | None = None) -> dict:
    return {"response": {"docs": docs, "numFound": str(len(docs) if total is None else total)}, "countTypes": []}


def _corps(requete: httpx.Request) -> dict[str, list[str]]:
    return parse_qs(requete.content.decode(), keep_blank_values=True)


def _ajax(resultats: dict | httpx.Response, communes=COMMUNES, paroisses=PAROISSES):
    """Route ajax.php : une réponse par méthode, comme le site (corps JSON servi en text/html)."""
    def repondre(requete: httpx.Request) -> httpx.Response:
        methode = _corps(requete)["method"][0]
        if methode == "getResults":
            return resultats if isinstance(resultats, httpx.Response) else httpx.Response(
                200, text=json.dumps(resultats), headers={"Content-Type": "text/html; charset=UTF-8"})
        return httpx.Response(200, text=json.dumps({"getMunicipalities": communes,
                                                    "getParishFromMunicipality": paroisses}[methode]))

    return respx.post(agatha.AJAX).mock(side_effect=repondre)


def _formulaire():
    return respx.post(agatha.RESULTATS).respond(200, text="<html>résultats</html>")


def _methodes(route) -> list[str]:
    return [_corps(c.request)["method"][0] for c in route.calls]


# ---------------------------------------------------------------------------- référentiel et politique d'accès

def test_referentiel_belge_valide_et_separe():
    assert archives.validate() == []
    svc = archives.by_code("agatha")
    assert svc["pays"] == "BE" and svc["inscription"] is True and svc["plafond_actes_jour"] == 100
    assert archives.service_du_pays("BE") is svc and archives.service_du_pays("US") is None
    assert all(s["code"] != "AGATHA" and "pays" not in s for s in archives.services())  # liste française inchangée
    assert "agatha.arch.be" in archives.hotes()
    assert svc["communicabilite"]["delais"] == {"deces": 50, "mariage": 75, "naissance": 100,
                                                "registre_population": 120}


def test_validation_refuse_une_entree_etrangere_mal_formee():
    mauvais = {"code": "X", "pays": "FR", "communicabilite": {"delais": {"deces": "50"}},
               "liens": [{"site": "x", "url": "http://x"}], "plafond_actes_jour": 0}
    assert len(archives._valider_etranger(mauvais)) == 5
    assert archives._valider_etranger(archives.by_code("AGATHA")) == []


def test_politique_acces_plafonne_agatha(app):
    pol = app.http.politique.politique("agatha.arch.be")
    assert (pol.categorie, pol.intervalle, pol.plafond_jour) == ("archives", 3.0, 100)
    assert "100 actes par jour" in SERVICES["agatha.arch.be"].limites_documentees
    assert "AGATHA" not in registres.services_registres()  # liste des services Mnesys français inchangée
    assert "Belgique : AGATHA" in server.archives_registres("AD00", "Somain", 1860)["erreur"]


def test_archives_service_lieu_belge(app):
    r = server.archives_service(lieu=TOURNAI, document="naissance", annee=1850)
    assert r["code"] == "AGATHA" and r["pays"]["code"] == "BE" and r["inscription"] is True
    assert r["en_ligne_pour_la_demande"] is True and r["telechargement"]["etat"] == "sur_accord"
    assert "agatha_image" in r["telechargement"]["note"] and "piece_archiver" in r["telechargement"]["note"] and "transcription" in r["piste_francaise"].lower()
    assert r["politique_acces"]["agatha.arch.be"]["plafond_jour"] == 100
    assert r["couverture_technique"]["capacites"]["recherche"] == "implemente_non_eprouve"
    assert r["couverture_technique"]["capacites"]["telechargement"] == "implemente_non_eprouve"
    assert r["couverture_technique"]["capacites"]["navigation"] == "implemente_non_eprouve"
    assert server.archives_service(lieu=TOURNAI, document="naissance", annee=1930)["en_ligne_pour_la_demande"] is None
    assert server.archives_service(lieu=TOURNAI, document="paroissiaux", annee=1750)["en_ligne_pour_la_demande"] is True
    assert server.archives_service(code="AGATHA")["nom"].startswith("Archives de l'État")
    # les autres pays gardent le renvoi générique
    assert "code" not in server.archives_service(lieu="Delémont, Jura, Suisse")
    assert "AGATHA" in [s["code"] for s in server.sources_catalogue()["archives"]]
    assert "AGATHA" not in [s["code"] for s in server.sources_catalogue(departement="59")["archives"]]


# ---------------------------------------------------------------------------- communicabilité

@pytest.mark.parametrize("document,annee,delai,a_partir_de", [
    ("deces", "1970", 50, 2021), ("mariage", "1950", 75, 2026), ("naissance", "1930", 100, 2031),
    ("registre_population", "1900", 120, 2021), ("registres de population", "1910", 120, 2031)])
def test_communicabilite_delais_belges(app, document, annee, delai, a_partir_de):
    r = server.communicabilite(document, annee, lieu=TOURNAI)
    assert r["pays"]["code"] == "BE" and r["droit"] == "Belgique" and r["delai_annees"] == delai
    assert r["communicable_a_partir_de"] == a_partir_de
    assert r["communicable"] is (date.today().year >= a_partir_de)
    assert "Code du patrimoine" in r["hors_france"] and r["service_archives"]["code"] == "AGATHA"
    assert r["reference"] == "https://agatha.arch.be/fr/help/"
    assert "courrier" not in json.dumps(r, ensure_ascii=False)  # pas de modèle de courrier français


def test_communicabilite_belge_sans_delai_transpose(app):
    r = server.communicabilite("recensement", "1900", lieu=TOURNAI)
    assert r["communicable"] is None and r["delai_annees"] is None and "aucun délai relevé" in r["regle"]
    assert r["communicable_si_transcrit_en_france"] is True  # la règle française ne vaut que pour une transcription
    assert "erreur" in server.communicabilite("inconnu", "1900", lieu=TOURNAI)
    assert server.communicabilite("deces", "", lieu=TOURNAI)["communicable"] is None
    francais = server.communicabilite("deces", "1970", lieu="Somain (59)")
    assert francais["delai_annees"] == 0 and "droit" not in francais


# ---------------------------------------------------------------------------- liens et pistes

def test_liens_recherche_lieu_belge(app):
    liens = server.liens_recherche("DUPONT", "Jean", "1850", TOURNAI)["liens"]
    agathas = [x for x in liens if "AGATHA" in x["site"]]
    assert [x["url"] for x in agathas] == ["https://agatha.arch.be/fr/search/genealogie/",
                                           "https://agatha.arch.be/fr/search/analyses/",
                                           "https://agatha.arch.be/fr/search/ead/"]
    assert agathas[0]["connexion_requise"] is True and agathas[1]["connexion_requise"] is False
    assert not any("Archives départementales" in x["site"] for x in liens)
    assert not any("AGATHA" in x["site"] for x in server.liens_recherche("DUPONT", "Jean", "1850", "Somain (59)")["liens"])


def test_cotes_et_prochaine_source_belges_sans_serie_francaise(app):
    c = server.cotes_a_consulter("BIRT", "1850", TOURNAI)
    assert c["service"].startswith("Archives de l'État") and c["service_archives"]["code"] == "AGATHA"
    assert c["series"] == {} and c["pays"]["code"] == "BE" and "sites_tiers" not in c
    sources = [s["source"] for s in c["sources"]]
    assert sources[0] == "Acte de naissance de Tournai (état civil belge)" and "Tables décennales" in sources[1]
    assert not any("paroissial" in s for s in sources) and any("ranscription" in s for s in sources)
    for fait, annee in (("BIRT", "1750"), ("MARR", "1796"), ("DEAT", ""), ("OCCU", "1900"), ("FILIATION", "1860")):
        r = server.prochaine_source(fait, annee, TOURNAI)
        assert r and all(s["pays"]["code"] == "BE" for s in r)
        for s in r:
            assert not any(x in s["cote_typique"] for x in ("série", "4 E", "3 Q", "sous-série")), s
    assert "Registre paroissial (baptême) de Tournai" == server.prochaine_source("BIRT", "1750", TOURNAI)[0]["source"]
    assert any("population" in s["source"] for s in be_sources.pistes("OCCU", 1900))
    assert not any("population" in s["source"] for s in be_sources.pistes("OCCU", 1800))


# ---------------------------------------------------------------------------- vocabulaire des communes

@pytest.mark.parametrize("saisie,attendu", [("Tournai", "1817"), ("tournai", "1817"), ("Barry (Tournai)", "1823"),
                                            ("Ere", "1846"), ("ÈRE (tournai)", "1846")])
def test_choisir_commune(saisie, attendu):
    assert agatha.choisir_commune(COMMUNES, saisie)["PLACEPOINT_ID"] == attendu


def test_choisir_commune_ambigue_ou_inconnue():
    with pytest.raises(ValueError, match=r"ambiguë.*Barry \(Tournai\).*Barry \(Ailleurs\)"):
        agatha.choisir_commune(COMMUNES, "Barry")
    with pytest.raises(ValueError, match="absente du vocabulaire.*Tournai"):
        agatha.choisir_commune(COMMUNES, "Tournay")
    with pytest.raises(ValueError, match="absente du vocabulaire"):
        agatha.choisir_commune([], "Tournai")


def test_identifiant_de_fiche():
    assert agatha.identifiant("https://agatha.arch.be/fr/search/genealogie/213893") == "213893"
    assert agatha.identifiant("https://agatha.arch.be/nl/search/genealogie/213893/") == "213893"
    assert agatha.identifiant("agatha:42") == "42"
    for autre in ("https://agatha.arch.be/fr/search/genealogie/", "https://exemple.org/fr/search/genealogie/1",
                  "ark:/33518/abc", "213893", ""):
        assert agatha.identifiant(autre) is None


# ---------------------------------------------------------------------------- recherche de registres

@respx.mock
def test_recherche_etat_civil(app_famille):
    ajax, formulaire = _ajax(_reponse([NAISSANCES])), _formulaire()
    r = server.archives_registres("agatha", "Tournai", 1850, "N", personne="I1")
    assert _methodes(ajax) == ["getMunicipalities", "getResults"] and formulaire.call_count == 1
    assert _corps(ajax.calls[0].request) == {"method": ["getMunicipalities"], "term": ["Tournai"], "type": ["CS"]}
    assert _corps(formulaire.calls[0].request) == {
        "PLACE_CS": ["Tournai"], "PLACEPOINT_ID_CS": ["1817"], "CURRENT_NAME_CS": ["Tournai"], "WHICH_TAB": ["CS"],
        "TYPEACTES_CS[]": ["1"], "CHOOSE_DATE_PERIODE": ["0"], "exactYear": ["1850"], "SHOW_PERIODE": [""]}
    assert _corps(ajax.calls[1].request) == {
        "method": ["getResults"], "SORT_ON[]": ["SORT_SHOW_ORDER", "SORT_START_YEAR"], "ORDER[]": ["asc", "asc"],
        "ZINDEX[]": ["3", "4"], "pageNumber": ["1"], "pageSize": ["10"]}
    for appel in respx.calls:  # ni identifiant local ni nom de personne, User-Agent du plugin
        assert b"I1" not in appel.request.content and "I1" not in str(appel.request.url)
        assert appel.request.headers["User-Agent"].startswith("genealogiste-mcp/")
    assert r["source"] == "agatha" and r["service"] == "AGATHA" and r["total"] == 1 and r["fin"] is True
    assert r["fonds"] == "état civil" and r["commune_service"] == "Tournai" and "piece_archiver" in r["images"]
    assert r["resultats"] == [{
        "titre": "Actes de naissances — Tournai — 1846-1850", "type_document": "Actes de naissances", "index": False,
        "commune": "Tournai", "commune_actuelle": "Tournai", "bornes": [1846, 1850], "date_debut": "1846-01-01",
        "date_fin": "1850-12-31", "id_externe": "213893", "url": "https://agatha.arch.be/fr/search/genealogie/213893",
        "disponible": True, "modifie_le": "19/01/2022"}]
    entree = next(e for e in app_famille.journal.entries() if e["id"] == r["journal"])
    assert (entree["source"], entree["operation"], entree["personne"]) == ("agatha", "registres", "I1")
    # même demande : servie par le cache, aucune nouvelle requête, tracée quand même
    encore = server.archives_registres("AGATHA", "Tournai", 1850, "N")
    assert encore["depuis_cache"] is True and encore["resultats"] == r["resultats"] and len(respx.calls) == 3
    assert encore["journal"] != r["journal"]


@respx.mock
def test_recherche_paroissiaux_envoie_toutes_les_paroisses(app):
    ajax, formulaire = _ajax(_reponse([BAPTEMES], total=11)), _formulaire()
    r = server.archives_registres("AGATHA", "Tournai", 1700, "", annee_fin=1800)
    assert _methodes(ajax) == ["getMunicipalities", "getParishFromMunicipality", "getResults"]
    assert _corps(ajax.calls[0].request)["type"] == ["PR"]
    corps = _corps(formulaire.calls[0].request)
    assert corps["PARISH_ID[]"] == ["1620", "1621"] and corps["TYPEACTES_PR[]"] == ["1", "2", "3"]
    assert (corps["CHOOSE_DATE_PERIODE"], corps["exactYear"], corps["SHOW_PERIODE"]) == (["1"], ["1700"], ["1796"])
    assert r["fonds"] == "registres paroissiaux" and r["paroisses"] == ["Notre-Dame", "Saint Brice"]
    assert r["periode"] == [1700, 1796] and "annee=1796" in r["periode_tronquee"]
    assert r["total"] == 11 and r["page_suivante"] == 2 and r["fin"] is False
    registre = r["resultats"][0]
    assert registre["paroisse"] == "Saint Brice" and registre["disponible"] is False
    assert registre["remarques"] == "Lacune 1705" and (registre["date_debut"], registre["date_fin"]) == ("1700", "1712")


@respx.mock
def test_recherche_tables_et_resultat_vide(app):
    _ajax(_reponse([])), _formulaire()
    r = server.archives_registres("AGATHA", "Barry (Tournai)", 1843, "TD", annee_fin=1852)
    corps = _corps(respx.calls[1].request)
    assert corps["TYPEINDEX_CS[]"] == ["1", "2", "3"] and "TYPEACTES_CS[]" not in corps
    assert corps["PLACEPOINT_ID_CS"] == ["1823"] and _corps(respx.calls[0].request)["term"] == ["Barry"]
    assert r["resultats"] == [] and "ne prouve" in r["recherche_negative"] and "Barry (Tournai)" in r["recherche_negative"]
    assert app.journal.entries(source="agatha")[-1]["statut"] == "negatif"


@respx.mock
def test_recherche_erreurs_sans_requete_inutile(app):
    ajax, formulaire = _ajax(_reponse([])), _formulaire()
    for kwargs, motif in (({"commune": "Tournai", "annee": 1400}, "1500 à 1949"),
                          ({"commune": "Tournai", "annee": 1960}, "1500 à 1949"),
                          ({"commune": "Tournai", "annee": 1850, "type_acte": "RM"}, "type_acte"),
                          ({"commune": "T", "annee": 1850}, "commune"),
                          ({"commune": "Tournai", "annee": 1850, "page": 0}, "page"),
                          ({"commune": "Tournai", "annee": 1850, "annee_fin": 1800}, "annee_fin")):
        r = server.archives_registres("AGATHA", **kwargs)
        assert motif in r["erreur"], r
    assert not respx.calls
    r = server.archives_registres("AGATHA", "Barry", 1850)
    assert "ambiguë" in r["erreur"] and "Barry (Tournai)" in r["erreur"]
    r = server.archives_registres("AGATHA", "Ere", 1750)
    assert "aucune paroisse" in r["erreur"]
    assert _methodes(ajax) == ["getMunicipalities", "getMunicipalities"] and not formulaire.called
    assert all(e["statut"] == "erreur" for e in app.journal.entries(source="agatha"))


@respx.mock
@pytest.mark.parametrize("reponse,motif", [
    (httpx.Response(500, text="Internal Server Error"), "HTTP 500"),
    (httpx.Response(200, text=json.dumps({"response": {"docs": "?"}})), "résultats inattendus"),
    (httpx.Response(200, text=json.dumps(_reponse([{"DESCRIPTION": "x"}]))), "sans identifiant"),
    (httpx.Response(200, text="<html>session expirée</html>"), "non JSON")])
def test_recherche_reponse_inattendue_est_une_erreur(app, reponse, motif):
    ajax = _ajax(reponse)
    _formulaire()
    r = server.archives_registres("AGATHA", "Tournai", 1850)
    assert motif in r["erreur"] and "resultats" not in r
    assert _methodes(ajax).count("getResults") == 1  # aucune reprise automatique
    assert app.journal.entries(source="agatha")[-1]["statut"] == "erreur"


@respx.mock
def test_vocabulaire_inattendu(app):
    _ajax(_reponse([]), communes={"erreur": "x"})
    assert "liste des communes inattendue" in server.archives_registres("AGATHA", "Tournai", 1850)["erreur"]


def test_nom_de_vivant_refuse_avant_toute_requete(app_famille):
    with respx.mock(assert_all_called=False) as routes:
        route = routes.route().respond(200, text="aucune requête attendue")
        assert "refus" in server.archives_registres("AGATHA", "Lucas MARTIN", 1850)
        assert "refus" in server.archives_registres("AGATHA", "Tournai", 1850, personne="I9")
    assert not route.called


# ---------------------------------------------------------------------------- fiche et connexion facultative

@respx.mock
def test_fiche_sans_compte(app):
    fiche = respx.get(agatha.RECHERCHE + "213893").respond(
        200, text=VISIONNEUSE.format(message="Veuillez vous connecter afin de visualiser les images."))
    manifeste = respx.get(MANIFESTE).respond(200, json=VUES)
    connexion = respx.post(agatha.CONNEXION).respond(200, text="1")
    images = respx.get(url__startswith="https://i3f.arch.be/").respond(403)
    r = server.archives_naviguer("https://agatha.arch.be/fr/search/genealogie/213893")
    assert fiche.call_count == 1 and manifeste.call_count == 1 and not connexion.called and not images.called
    assert r["mode"] == "agatha:manifeste" and r["connexion_requise"] is True and r["nb_vues"] == 1
    assert r["vues"][0]["service_iiif"] == SERVICE and r["vues"][0]["canvas"] == MANIFESTE + "/canvas/1"
    assert r["registre"]["numerisation"] == "527_9999_999_1354277_000"
    assert r["registre"]["titre"] == "Registre AGATHA 213893"  # manifeste réel sans titre
    assert r["compte"]["connecte"] is False and "piece_archiver" in r["images"]
    entree = next(e for e in app.journal.entries() if e["id"] == r["journal"])
    assert (entree["source"], entree["operation"]) == ("agatha", "naviguer")


@pytest.fixture
def app_compte(config):
    config.arch_be_user, config.arch_be_password = "genealogiste-test", MOT_DE_PASSE
    a = server.App(config, sleeper=lambda _: None)
    server.set_app(a)
    yield a
    server.set_app(None)


def _sans_secret(a, *sorties) -> None:
    """Le mot de passe n'est ni renvoyé, ni journalisé, ni mis en cache ; l'identifiant non plus."""
    for secret in (MOT_DE_PASSE, "genealogiste-test"):
        assert secret not in json.dumps(sorties, ensure_ascii=False)
        assert secret not in a.config.journal_path.read_text(encoding="utf-8")
        assert secret.encode() not in a.config.cache_path.read_bytes()


@respx.mock
def test_connexion_reussie_une_seule_fois(app_compte):
    fiche = respx.get(url__startswith=agatha.RECHERCHE).respond(200, text=VISIONNEUSE.format(message="Mirador"))
    respx.get(MANIFESTE).respond(200, json=VUES)
    connexion = respx.post(agatha.CONNEXION).respond(200, text="1\n")
    avant = server.archives_naviguer("AGATHA:213893")
    assert not connexion.called and avant["compte"]["connecte"] is False  # une fiche ne se connecte jamais
    assert "agatha_connexion" in avant["compte"]["message"]
    r1, r2 = server.agatha_connexion(), server.agatha_connexion()
    apres = server.archives_naviguer("AGATHA:213894")
    assert connexion.call_count == 1 and fiche.call_count == 2
    assert _corps(connexion.calls[0].request) == {"username": ["genealogiste-test"], "password": [MOT_DE_PASSE],
                                                  "app": ["/fr/search/genealogie"]}
    assert r1["connecte"] is True and r2 == r1 and r1["service"] == "AGATHA"
    assert apres["compte"] == {"connecte": True, "message": "Session AGATHA ouverte."}
    assert apres["connexion_requise"] is False
    assert "agatha_image" in r1["images"] and r1["images_du_jour"]["reste"] == 100  # la connexion ne télécharge rien
    journal = app_compte.journal.entries(source="agatha")
    assert [e["operation"] for e in journal] == ["naviguer", "connexion", "naviguer"]
    assert journal[1]["parametres"] == {"compte": "configuré"} and journal[1]["statut"] == "positif"
    assert journal[1]["id"] == r1["journal"]
    _sans_secret(app_compte, r1, r2, avant, apres)


@respx.mock
@pytest.mark.parametrize("reponse", [
    httpx.Response(200, text=f"<p>Mot de passe incorrect pour genealogiste-test ({MOT_DE_PASSE})</p>"),
    httpx.Response(500, text=f"erreur password={MOT_DE_PASSE}")])
def test_connexion_refusee_sans_nouvel_essai_ni_fuite(app_compte, reponse):
    connexion = respx.post(agatha.CONNEXION).mock(return_value=reponse)
    r1, r2 = server.agatha_connexion(), server.agatha_connexion()
    assert connexion.call_count == 1  # jamais d'essai répété de mot de passe
    assert r1["connecte"] is False and r2 == r1
    assert "Connexion AGATHA" in r1["message"] and "***" in r1["message"]
    assert app_compte.journal.entries(source="agatha")[0]["statut"] == "erreur"
    _sans_secret(app_compte, r1, r2)


@respx.mock
def test_recherche_ne_se_connecte_jamais(app_compte):
    _ajax(_reponse([NAISSANCES])), _formulaire()
    connexion = respx.post(agatha.CONNEXION).respond(200, text="1")
    assert server.archives_registres("AGATHA", "Tournai", 1850)["total"] == 1
    assert not connexion.called
    _sans_secret(app_compte)


def test_connexion_sans_compte_ou_incomplet_sans_requete(app, config):
    with respx.mock(assert_all_called=False) as routes:
        connexion = routes.post(agatha.CONNEXION).respond(200, text="1")
        absent = server.agatha_connexion()
        config.arch_be_user = "seul"
        incomplet = server.agatha_connexion()
    assert absent["connecte"] is False and "Aucun compte" in absent["message"]
    assert incomplet["connecte"] is False and "incomplet" in incomplet["message"] and not connexion.called


def test_connexion_est_une_ecriture_sur_accord():
    from genealogiste_mcp import outils

    assert outils.OUTILS["agatha_connexion"] == (outils.IDENTIFIANTS, outils.ECRITURE)
    assert outils.decision("agatha_connexion") == outils.ASK and outils.decision("archives_registres") == outils.ALLOW
    assert outils.branche_ecriture("agatha_connexion", {})
    assert "agatha_connexion" not in outils.BUDGET_ENQUETE | outils.GARDE_VIVANTS


@respx.mock
def test_fiche_inattendue_ou_introuvable(app):
    respx.get(agatha.RECHERCHE + "1").respond(200, text="<html>Accueil</html>")
    respx.get(agatha.RECHERCHE + "2").respond(404, text="introuvable")
    assert "fiche 1 inattendue" in server.archives_naviguer("AGATHA:1")["erreur"]
    assert "404" in server.archives_naviguer("AGATHA:2")["erreur"]


def test_configuration_et_diagnostic_sans_secret(monkeypatch, tmp_path):
    from genealogiste_mcp import diagnostic

    monkeypatch.setenv("GENEALOGISTE_DATA_DIR", str(tmp_path / "donnees"))
    assert (load_config().arch_be_user, load_config().arch_be_password) == ("", "")
    monkeypatch.setenv("GENEALOGISTE_ARCH_BE_USER", " genealogiste-test ")
    monkeypatch.setenv("GENEALOGISTE_ARCH_BE_PASSWORD", MOT_DE_PASSE)
    cfg = load_config()
    assert (cfg.arch_be_user, cfg.arch_be_password) == ("genealogiste-test", MOT_DE_PASSE)
    rapport = json.dumps(diagnostic.executer(server.App(cfg, sleeper=lambda _: None), None, False),
                         ensure_ascii=False, default=str)
    assert MOT_DE_PASSE not in rapport and "genealogiste-test" not in rapport
    assert '"arch_be_password": "défini"' in rapport and '"arch_be_user": "défini"' in rapport
