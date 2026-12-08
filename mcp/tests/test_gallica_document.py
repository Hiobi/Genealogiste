"""#430 (volet Gallica) : API Document (Issues, Pagination, OAIRecord), page imprimée à côté de la vue, recherche
patronyme + lieu + période en une requête SRU, et script de capture des réponses réelles.

Réponses de ``tests/fixtures/gallica/`` : **forme documentée, non rejouée** (exemples de la documentation
officielle api.bnf.fr ; gallica.bnf.fr répond 403 Cloudflare depuis le poste de développement, relevé du
2026-12-07). ``make capture-gallica`` les remplace par des réponses réelles depuis une connexion non bloquée ; un
test qui échoue alors signale un écart entre la documentation et le service. Aucun accès réseau ici."""

from __future__ import annotations

import hashlib
import json
import runpy
import shutil
from pathlib import Path

import httpx
import pytest
import respx

from genealogiste_mcp import outils, server
from genealogiste_mcp.sources import gallica

RACINE = Path(__file__).resolve().parents[2]
FIX = Path(__file__).parent / "fixtures"
GALLICA = FIX / "gallica"
SRU = "https://gallica.bnf.fr/SRU"
ISSUES = "https://gallica.bnf.fr/services/Issues"
PAGINATION = "https://gallica.bnf.fr/services/Pagination"
OAIRECORD = "https://gallica.bnf.fr/services/OAIRecord"
CONTENT_SEARCH = "https://gallica.bnf.fr/services/ContentSearch"
FORME_DOCUMENTEE = "forme documentée, non rejouée"
CAPTURE_REELLE = "capture réelle"
CAPTURE_MANUELLE = "capture manuelle"

# Pagination au format décrit par la documentation (numero, ordre, pagination_type N / A / R, legend) ; données
# fictives pour les vues paginées, que l'exemple de la documentation (deux vues « NP ») ne montre pas.
PAGINATION_FICTIVE = """<?xml version="1.0" encoding="UTF-8"?>
<livre><structure><firstDisplayedPage>1</firstDisplayedPage><hasToc>false</hasToc><hasContent>true</hasContent>
<idUPN>NUMP-0000000</idUPN><nbVueImages>4</nbVueImages></structure><pages>
<page><numero>NP</numero><ordre>1</ordre><pagination_type>N</pagination_type></page>
<page><numero>IV</numero><ordre>2</ordre><pagination_type>R</pagination_type></page>
<page><numero>2</numero><ordre>3</ordre><pagination_type>A</pagination_type><legend>Supplément</legend></page>
<page><numero></numero><ordre>4</ordre><pagination_type>A</pagination_type></page>
</pages></livre>"""
# Pagination fictive couvrant les vues citées par l'exemple ContentSearch de la documentation.
PAGINATION_HUGO = ("<livre><structure><nbVueImages>400</nbVueImages></structure><pages>"
                   "<page><numero>NP</numero><ordre>10</ordre><pagination_type>N</pagination_type></page>"
                   "<page><numero>161</numero><ordre>173</ordre><pagination_type>A</pagination_type></page>"
                   "<page><numero>345</numero><ordre>357</ordre><pagination_type>A</pagination_type></page>"
                   "</pages></livre>")


def _fix(nom: str) -> str:
    return (GALLICA / nom).read_text(encoding="utf-8")


def _manifeste() -> dict:
    return json.loads((GALLICA / "MANIFESTE.json").read_text(encoding="utf-8"))


def _cloudflare() -> httpx.Response:
    page = (FIX / "contexte" / "reponses" / "GALLICA" / "sru-403-cloudflare.html").read_text(encoding="utf-8")
    return httpx.Response(403, text=page, headers={"content-type": "text/html; charset=UTF-8"})


def _journal(app, jid: str) -> dict:
    return next(e for e in app.journal.entries() if e["id"] == jid)


# ---------------------------------------------------------------- manifeste des réponses

def test_manifeste_marque_chaque_reponse_et_son_origine():
    m = _manifeste()
    assert m["service"] == "GALLICA" and m["reponses"]
    fichiers = {p.name for p in GALLICA.iterdir()} - {"MANIFESTE.json"}
    assert {e["fichier"] for e in m["reponses"]} == fichiers
    for e in m["reponses"]:
        assert e["origine"] in (FORME_DOCUMENTEE, CAPTURE_REELLE, CAPTURE_MANUELLE), e["fichier"]
        assert e["url"].startswith("https://gallica.bnf.fr/") and e["methode"] == "GET"
        assert e["documentation"].startswith("https://api.bnf.fr/fr/")
        contenu = (GALLICA / e["fichier"]).read_bytes()
        assert e["empreinte"] == "sha256:" + hashlib.sha256(contenu).hexdigest(), e["fichier"]
        if e["origine"] == FORME_DOCUMENTEE:
            assert e["statut"] is None and e["exemple"], "une forme documentée n'a pas de statut HTTP"
        else:
            assert e["statut"] == 200
    if any(e["origine"] == FORME_DOCUMENTEE for e in m["reponses"]):
        assert FORME_DOCUMENTEE in m["etat"]


# ---------------------------------------------------------------- Issues

def test_fascicules_annees_du_periodique(app):
    with respx.mock(assert_all_called=False) as router:
        route = router.get(ISSUES).respond(200, text=_fix("issues-annees.xml"))
        r = server.gallica_fascicules("https://gallica.bnf.fr/ark:/12148/cb32798952c/date")
    assert dict(route.calls[0].request.url.params) == {"ark": "ark:/12148/cb32798952c/date"}
    assert r["liste"] == "annees" and r["ark_periodique"] == "ark:/12148/cb32798952c/date"
    annees = [x["annee"] for x in r["resultats"]]
    assert annees == sorted(annees) and 1937 in annees
    assert r["total_fascicules"] is None or r["total_fascicules"] >= len(annees)
    e = _journal(app, r["journal"])
    assert e["source"] == "gallica" and e["operation"] == "issues" and e["statut"] == "positif"


def test_fascicules_d_une_annee_ark_date_et_precision(app):
    with respx.mock(assert_all_called=False) as router:
        route = router.get(ISSUES).respond(200, text=_fix("issues-1937.xml"))
        r = server.gallica_fascicules("cb32798952c", annee=1937)
    assert dict(route.calls[0].request.url.params) == {"ark": "ark:/12148/cb32798952c/date", "date": "1937"}
    assert r["liste"] == "fascicules" and r["annee"] == 1937 and r["total"] == len(r["resultats"]) >= 1
    premier = r["resultats"][0]
    assert premier["id_externe"] == "bpt6k5505325m" and premier["url"].endswith("/ark:/12148/bpt6k5505325m")
    # date calculée du jour de parution dans l'année (dayOfYear=77), pas du texte libre
    assert premier["jour_annee"] == 77 and premier["date"] == "1937-03-18"
    assert premier["precision"].startswith("1937/03/18")
    dates = [x["date"] for x in r["resultats"]]
    assert dates == sorted(dates) and all(d.startswith("1937-") for d in dates)
    assert all(x["iiif_manifest"].endswith("/manifest.json") for x in r["resultats"])


def test_fascicules_annee_sans_fascicule_recherche_negative(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(ISSUES).respond(200, text='<issues date="1850" list_type="issue" parent_ark="cb32798952c/date"/>')
        r = server.gallica_fascicules("cb32798952c", annee=1850)
    assert r["resultats"] == [] and r["recherche_negative"]
    assert _journal(app, r["journal"])["statut"] == "negatif"


@pytest.mark.parametrize("ark,annee", [("ark:/12148/bpt6k5505325m", 1937), ("cb32798952c", 37), ("", 0)])
def test_fascicules_parametres_invalides_aucune_requete(app, ark, annee):
    with respx.mock(assert_all_called=False) as router:
        route = router.route().respond(200, text="<issues/>")
        r = server.gallica_fascicules(ark, annee=annee)
    assert "erreur" in r and r["journal"] and not route.called


# ---------------------------------------------------------------- Pagination

def test_pagination_exemple_de_la_documentation(app):
    with respx.mock(assert_all_called=False) as router:
        route = router.get(PAGINATION).respond(200, text=_fix("pagination-bpt6k5738219s.xml"))
        r = server.gallica_pagination("ark:/12148/bpt6k5738219s/f12.item")
    assert dict(route.calls[0].request.url.params) == {"ark": "bpt6k5738219s"}
    assert r["ark"] == "bpt6k5738219s" and r["nb_vues"] == 374 and r["premiere_vue_affichee"] == 12
    assert r["table_des_matieres"] is True and r["cote_numerique"] == "NUMM-5738219"
    une, deux = r["resultats"][:2]
    assert (une["vue"], une["numero"], une["pagination_type"], une["page_imprimee"]) == (1, "NP", "N", None)
    assert deux["vue"] == 2 and deux["page_imprimee"] is None
    assert une["url"] == "https://gallica.bnf.fr/ark:/12148/bpt6k5738219s/f1.item"
    assert _journal(app, r["journal"])["operation"] == "pagination"


def test_pagination_page_imprimee_jamais_devinee(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(PAGINATION).respond(200, text=PAGINATION_FICTIVE)
        r = server.gallica_pagination("bpt6k1234567x")
    pages = {p["vue"]: p for p in r["resultats"]}
    assert pages[1]["page_imprimee"] is None  # non paginée
    assert pages[2]["page_imprimee"] == "IV" and pages[2]["pagination_type"] == "R"  # romain, tel que relevé
    assert pages[3]["page_imprimee"] == "2" and pages[3]["legende"] == "Supplément"  # vue 3 = page 2
    assert pages[4]["page_imprimee"] is None  # numéro vide : inconnue, pas « 4 »
    assert r["nb_vues"] == 4 and r["tronque"] is False


def test_pagination_reponse_inattendue_est_une_erreur(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(PAGINATION).respond(200, text="<html><body>maintenance</body></html>")
        r = server.gallica_pagination("bpt6k1234567x")
    assert "erreur" in r and _journal(app, r["journal"])["statut"] == "erreur"


# ---------------------------------------------------------------- OAIRecord

def test_notice_exemple_de_la_documentation(app):
    with respx.mock(assert_all_called=False) as router:
        route = router.get(OAIRECORD).respond(200, text=_fix("oairecord-bpt6k5738219s.xml"))
        r = server.gallica_notice("bpt6k5738219s")
    assert dict(route.calls[0].request.url.params) == {"ark": "bpt6k5738219s"}
    (n,) = r["resultats"]
    assert n["id_externe"] == "bpt6k5738219s" and n["titre"].startswith("La plage d'Etretat")
    assert n["date"] == "1868" and n["editeur"] == "Michel Levy (Paris)" and n["lieu_edition"] == "Paris"
    assert n["conservation"] == "Bibliothèque nationale de France, département Littérature et art, Y2-59413"
    assert n["provenance"] == "bnf.fr" and n["typedoc"] == "monographies" and "domaine public" in n["droits"]
    assert n["qualite_ocr"] == 92.57 and n["ocr_indexe"] is True and n["mode_indexation"] == "text"
    assert n["notices_catalogue"] == ["ark:/12148/cb33539190h"] and n["ark_periodique"] is None
    assert n["url"] == "https://gallica.bnf.fr/ark:/12148/bpt6k5738219s"
    assert n["mention_source"] == "Source gallica.bnf.fr / BnF"
    e = _journal(app, r["journal"])
    assert e["operation"] == "oairecord" and e["statut"] == "positif"


def test_notice_fascicule_ark_du_periodique_et_champs_absents(app):
    # Forme documentée (dc:relation « Notice d'ensemble », dc:publisher « Paris () ») ; données fictives.
    xml = ('<results><notice><record xmlns="http://www.openarchives.org/OAI/2.0/"><metadata>'
           '<oai_dc:dc xmlns:dc="http://purl.org/dc/elements/1.1/" '
           'xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/">'
           "<dc:identifier>https://gallica.bnf.fr/ark:/12148/bpt6k1234567x</dc:identifier>"
           "<dc:title>L'Écho fictif</dc:title><dc:date>1906-03-12</dc:date><dc:publisher>Paris ()</dc:publisher>"
           "<dc:relation>Notice d'ensemble : http://catalogue.bnf.fr/ark:/12148/cb32798952c</dc:relation>"
           "</oai_dc:dc></metadata></record></notice><typedoc>fascicules</typedoc></results>")
    with respx.mock(assert_all_called=False) as router:
        router.get(OAIRECORD).respond(200, text=xml)
        r = server.gallica_notice("bpt6k1234567x")
    (n,) = r["resultats"]
    assert n["ark_periodique"] == "ark:/12148/cb32798952c/date" and n["date"] == "1906-03-12"
    assert n["lieu_edition"] is None and n["conservation"] == "" and n["provenance"] == ""  # rien de complété
    assert n["qualite_ocr"] is None and n["ocr_indexe"] is False


def test_notice_introuvable_erreur_journalisee(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(OAIRECORD).respond(404, text="introuvable")
        r = server.gallica_notice("bpt6k1234567x")
    assert "erreur" in r and _journal(app, r["journal"])["statut"] == "erreur"


# ---------------------------------------------------------------- blocage anti-robot : statut structuré

@pytest.mark.parametrize("outil,url,kwargs", [
    ("gallica_fascicules", ISSUES, {"ark": "cb32798952c", "annee": 1937}),
    ("gallica_pagination", PAGINATION, {"ark": "bpt6k5738219s"}),
    ("gallica_notice", OAIRECORD, {"ark": "bpt6k5738219s"}),
])
def test_blocage_cloudflare_rendu_tel_quel_puis_coupe_circuit(app, outil, url, kwargs):
    with respx.mock(assert_all_called=False) as router:
        route = router.get(url).mock(return_value=_cloudflare())
        premier = getattr(server, outil)(**kwargs)
        second = getattr(server, outil)(**kwargs)
    assert route.call_count == 1  # aucune relance : le coupe-circuit répond à la place du service
    for r in (premier, second):
        assert r["statut"] == "bloque_antirobot" and r["protection"] == "Cloudflare"
        assert r["suite"]["relancer"] is False and r["suite"]["navigateur_serveur"] is False
        assert r["tache_manuelle"]["statut"] == "a_faire" and "resultats" not in r
        assert _journal(app, r["journal"])["statut"] == "bloque_antirobot"
    assert second.get("coupe_circuit") is True


# ---------------------------------------------------------------- page imprimée à côté de la vue

def test_recherche_document_rend_vue_et_page_imprimee(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(CONTENT_SEARCH).respond(200, text=_fix("contentsearch-bpt6k5460422k-hugo.xml"))
        pagination = router.get(PAGINATION).respond(200, text=PAGINATION_HUGO)
        r = server.gallica_recherche_document("bpt6k5460422k", "hugo")
    assert pagination.call_count == 1  # une seule requête Pagination pour tout le document
    assert r["nb_renvoyes"] == len(r["resultats"]) >= 1 and r["pagination_document"]["statut"] == "lue"
    for h in r["resultats"]:
        assert h["page"] == h["vue"] and h["url"].endswith(f"/f{h['vue']}.item")  # champ historique conservé
        assert "<span" not in h["extrait"]
    par_vue = {h["vue"]: h["page_imprimee"] for h in r["resultats"]}
    connues = {357: "345", 173: "161", 10: None}  # 10 : non paginée
    assert {v: p for v, p in par_vue.items() if v in connues} == {v: connues[v] for v in par_vue if v in connues}
    assert all(p is None for v, p in par_vue.items() if v not in connues)  # absente de Pagination : inconnue
    assert {e["operation"] for e in app.journal.entries(source="gallica")} == {"contentsearch", "pagination"}


def test_recherche_document_pagination_bloquee_page_inconnue(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(CONTENT_SEARCH).respond(200, text=_fix("contentsearch-bpt6k5460422k-hugo.xml"))
        router.get(PAGINATION).mock(return_value=_cloudflare())
        r = server.gallica_recherche_document("bpt6k5460422k", "hugo")
    assert "erreur" not in r and r["resultats"]
    assert all(h["page_imprimee"] is None and h["vue"] for h in r["resultats"])
    assert r["pagination_document"]["statut"] == "indisponible" and r["pagination_document"]["motif"]
    statuts = {e["operation"]: e["statut"] for e in app.journal.entries(source="gallica")}
    assert statuts == {"contentsearch": "positif", "pagination": "bloque_antirobot"}


def test_recherche_document_sans_occurrence_aucune_requete_pagination(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(CONTENT_SEARCH).respond(200, text="<results countResults='0'><items/></results>")
        pagination = router.get(PAGINATION).respond(200, text=PAGINATION_FICTIVE)
        r = server.gallica_recherche_document("bpt6k5460422k", "hugo")
    assert r["resultats"] == [] and not pagination.called and "pagination_document" not in r


def _sru_presse() -> str:
    return (FIX / "api" / "gallica_sru.xml").read_text(encoding="utf-8")


CONTENT_PRESSE = ("<results><items><item><p_id>PAG_3</p_id><content>la gr&#232;ve des mineurs de "
                  "&lt;span class='highlight'&gt;Courri&#232;res&lt;/span&gt; continue</content></item></items></results>")


def test_presse_recherche_page_imprimee_a_cote_de_la_vue(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(SRU).respond(200, text=_sru_presse())
        router.get(CONTENT_SEARCH).respond(200, text=CONTENT_PRESSE)
        router.get(PAGINATION).respond(200, text=PAGINATION_FICTIVE)
        res = server.presse_recherche("grève", lieu="Courrières", periode="1906", services="GALLICA")
    (r,) = res["resultats"]
    assert r["vue"] == 3 and r["page_imprimee"] == "2" and r["url"].endswith("/f3.item")
    assert "page_imprimee" in r["suite"] and "pagination" not in res["services"][0]


def test_presse_recherche_pagination_absente_page_null_et_motif(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(SRU).respond(200, text=_sru_presse())
        router.get(CONTENT_SEARCH).respond(200, text=CONTENT_PRESSE)
        router.get(PAGINATION).respond(500, text="erreur")
        res = server.presse_recherche("grève", lieu="Courrières", periode="1906", services="GALLICA")
    (r,) = res["resultats"]
    assert r["vue"] == 3 and r["page_imprimee"] is None and r["ocr"] is True  # l'extrait reste rendu
    assert res["statut"] == "resultats" and "page imprimée non relevée" in res["services"][0]["pagination"]


# ---------------------------------------------------------------- patronyme + lieu + période

def test_requete_patronyme_lieu_periode_en_une_requete(app):
    with respx.mock(assert_all_called=False) as router:
        route = router.get(SRU).respond(200, text=_fix("sru-patronyme-lieu-periode.xml"))
        r = server.gallica_recherche("Jaurès", type_doc="presse", debut="1892", fin="1893", lieu="Carmaux",
                                     nombre=3, depart=1)
    assert route.call_count == 1
    envoye = dict(route.calls[0].request.url.params)
    assert envoye["query"] == ('gallica adj "Jaurès" and gallica all "Carmaux" and dc.type all "fascicule" '
                               'and gallicapublication_date>="1892" and gallicapublication_date<="1893"')
    assert envoye["maximumRecords"] == "3" and envoye["startRecord"] == "1"
    # la requête envoyée est celle que le script de capture rejouera (manifeste)
    capture = next(e for e in _manifeste()["reponses"] if e["fichier"] == "sru-patronyme-lieu-periode.xml")
    assert dict(httpx.URL(capture["url"]).params) == envoye
    assert r["total"] >= r["nb_renvoyes"] >= 1 and all(x["id_externe"] and x["url"] for x in r["resultats"])
    p = r["pagination"]
    assert (p["depart"], p["nombre"], p["total"]) == (1, 3, r["total"])
    assert p["suivant"] == (1 + r["nb_renvoyes"] if 1 + r["nb_renvoyes"] <= r["total"] else None)


def test_pagination_des_resultats_derniere_page_et_bornes(app):
    with respx.mock(assert_all_called=False) as router:
        route = router.get(SRU).respond(200, text=_sru_presse())  # un seul résultat au total
        r = server.gallica_recherche("grève", lieu="Courrières", nombre=500, depart=0)
    envoye = dict(route.calls[0].request.url.params)
    assert envoye["maximumRecords"] == "50" and envoye["startRecord"] == "1"  # bornes de la documentation SRU
    assert r["pagination"] == {"depart": 1, "nombre": 50, "total": 1, "suivant": None}


def test_sans_lieu_la_requete_est_inchangee():
    assert gallica.build_query("jean martin", "presse", "", "1880", "1890") == (
        'gallica adj "jean martin" and dc.type all "fascicule" and gallicapublication_date>="1880" '
        'and gallicapublication_date<="1890"')
    assert '"Lille"' in gallica.build_query("Dupont", lieu='Li"lle')  # guillemets retirés


def test_lieu_garde_des_vivants_aucune_requete(app_famille):
    with respx.mock(assert_all_called=False) as router:
        route = router.route().respond(200, text=_sru_presse())
        r = server.gallica_recherche("registre", lieu="Lucas MARTIN")
    assert "refus" in r and not route.called
    assert outils.GARDE_AVANT_BUDGET["gallica_recherche"] == ({"personne": "personne", "texte": "texte"},
                                                              {"texte": "lieu"})


# ---------------------------------------------------------------- catalogue

def test_nouveaux_outils_au_catalogue():
    for nom in ("gallica_fascicules", "gallica_pagination", "gallica_notice"):
        assert outils.OUTILS[nom] == (outils.RESEAU, outils.COLLECTE)
        assert nom in outils.BUDGET_ENQUETE and nom in outils.IDENTITE_REQUETE
        assert nom not in outils.GARDE_VIVANTS  # un ARK seulement : aucun paramètre de personne


# ---------------------------------------------------------------- script de capture

@pytest.fixture
def script():
    return runpy.run_path(str(RACINE / "scripts" / "capturer_gallica.py"))


@pytest.fixture
def copie(tmp_path):
    dossier = tmp_path / "gallica"
    shutil.copytree(GALLICA, dossier)
    return dossier


def test_capture_agent_utilisateur_honnete_et_intervalle(script, copie):
    ua = script["UA"]
    assert "genealogiste" in ua and not any(m in ua.lower() for m in ("mozilla", "chrome", "safari", "firefox"))
    assert script["INTERVALLE"] >= script["INTERVALLE_MIN"] >= 1.0
    with pytest.raises(ValueError, match="intervalle"):
        script["capturer"](copie, lambda url: pytest.fail("aucune requête attendue"), intervalle=0.5)


def test_capture_remplace_les_reponses_et_met_a_jour_le_manifeste(script, copie):
    reelles = {e["url"]: (GALLICA / e["fichier"]).read_bytes() + b"<!-- reponse reelle -->"
               for e in _manifeste()["reponses"]}
    appels, pauses, lignes = [], [], []

    def obtenir(url):
        appels.append(url)
        return httpx.Response(200, content=reelles[url], headers={"content-type": "text/xml;charset=UTF-8"})

    code = script["capturer"](copie, obtenir, dormir=pauses.append, sortie=lignes.append)
    assert code == 0 and appels == list(reelles)  # une requête par URL, dans l'ordre du manifeste
    assert pauses == [script["INTERVALLE"]] * (len(appels) - 1)
    m = json.loads((copie / "MANIFESTE.json").read_text(encoding="utf-8"))
    assert m["etat"].startswith(CAPTURE_REELLE)
    for e in m["reponses"]:
        contenu = (copie / e["fichier"]).read_bytes()
        assert contenu == reelles[e["url"]]
        assert e["origine"] == CAPTURE_REELLE and e["statut"] == 200 and e["type"].startswith("text/xml")
        assert e["empreinte"] == "sha256:" + hashlib.sha256(contenu).hexdigest()
        assert e["date"].endswith("Z") and "derniere_tentative" not in e


def test_capture_bloquee_n_ecrit_rien_et_s_arrete(script, copie):
    avant = {p.name: p.read_bytes() for p in copie.iterdir() if p.name != "MANIFESTE.json"}
    appels, lignes = [], []

    def obtenir(url):
        appels.append(url)
        return _cloudflare()

    code = script["capturer"](copie, obtenir, dormir=lambda s: None, sortie=lignes.append)
    assert code == 2 and len(appels) == 1  # arrêt au premier blocage : aucune autre URL tentée
    assert {p.name: p.read_bytes() for p in copie.iterdir() if p.name != "MANIFESTE.json"} == avant
    m = json.loads((copie / "MANIFESTE.json").read_text(encoding="utf-8"))
    assert all(e["origine"] == FORME_DOCUMENTEE for e in m["reponses"])
    tentative = m["reponses"][0]["derniere_tentative"]
    assert tentative["statut"] == 403 and "403" in tentative["motif"]
    assert any(ligne.startswith("BLOQUE") and "aucun contournement" in ligne for ligne in lignes)


def test_capture_reponse_inattendue_laissee_de_cote(script, copie):
    avant = (copie / "issues-1937.xml").read_bytes()
    code = script["capturer"](copie, lambda url: httpx.Response(200, text="<autre/>"), fichiers=["issues-1937.xml"],
                              dormir=lambda s: None, sortie=lambda s: None)
    assert code == 2 and (copie / "issues-1937.xml").read_bytes() == avant
    with pytest.raises(ValueError, match="absent"):
        script["capturer"](copie, lambda url: pytest.fail("aucune requête"), fichiers=["inconnu.xml"])


def test_capture_refuse_une_url_hors_de_gallica(script, copie):
    m = json.loads((copie / "MANIFESTE.json").read_text(encoding="utf-8"))
    m["reponses"][0]["url"] = "https://exemple.org/SRU"
    (copie / "MANIFESTE.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(ValueError, match="hors de"):
        script["capturer"](copie, lambda url: pytest.fail("aucune requête"))


# ---------------------------------------------------------------- import manuel (--depuis), sans requête

@pytest.fixture
def enregistres(tmp_path):
    dossier = tmp_path / "navigateur"
    dossier.mkdir()
    return dossier


def test_import_manuel_copie_et_marque_sans_requete(script, copie, enregistres, monkeypatch):
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **k: pytest.fail("aucune requête attendue"))
    e = _manifeste()["reponses"][0]
    contenu = (GALLICA / e["fichier"]).read_bytes() + b"<!-- enregistre dans le navigateur -->"
    (enregistres / e["fichier"]).write_bytes(contenu)
    lignes = []
    code = script["importer"](copie, enregistres, sortie=lignes.append)
    assert code == 0 and (copie / e["fichier"]).read_bytes() == contenu
    m = json.loads((copie / "MANIFESTE.json").read_text(encoding="utf-8"))
    importe = next(x for x in m["reponses"] if x["fichier"] == e["fichier"])
    assert importe["origine"] == CAPTURE_MANUELLE and importe["statut"] == 200
    assert importe["empreinte"] == "sha256:" + hashlib.sha256(contenu).hexdigest()
    assert "aucune requête" in importe["client"]
    autres = [x for x in m["reponses"] if x["fichier"] != e["fichier"]]
    assert all(x["origine"] == FORME_DOCUMENTEE for x in autres)
    assert FORME_DOCUMENTEE in m["etat"]  # import partiel : l'état n'annonce pas une capture complète
    assert sum(ligne.startswith("ABSENT") for ligne in lignes) == len(autres)


def test_import_manuel_refuse_page_anti_robot_et_racine_inattendue(script, copie, enregistres):
    fichiers = [e["fichier"] for e in _manifeste()["reponses"]][:2]
    avant = {f: (copie / f).read_bytes() for f in fichiers}
    (enregistres / fichiers[0]).write_text(_cloudflare().text, encoding="utf-8")
    (enregistres / fichiers[1]).write_text("<autre/>", encoding="utf-8")
    lignes = []
    code = script["importer"](copie, enregistres, fichiers=fichiers, sortie=lignes.append)
    assert code == 2 and {f: (copie / f).read_bytes() for f in fichiers} == avant
    m = json.loads((copie / "MANIFESTE.json").read_text(encoding="utf-8"))
    assert all(e["origine"] == FORME_DOCUMENTEE for e in m["reponses"])
    assert sum(ligne.startswith("ECART") for ligne in lignes) == 2


def test_import_manuel_complet_et_dossier_vide(script, copie, enregistres):
    assert script["importer"](copie, enregistres, sortie=lambda s: None) == 2  # rien trouvé : pas un succès
    for e in _manifeste()["reponses"]:
        (enregistres / e["fichier"]).write_bytes((GALLICA / e["fichier"]).read_bytes())
    assert script["importer"](copie, enregistres, sortie=lambda s: None) == 0
    m = json.loads((copie / "MANIFESTE.json").read_text(encoding="utf-8"))
    assert m["etat"].startswith(CAPTURE_REELLE)
    with pytest.raises(ValueError, match="introuvable"):
        script["importer"](copie, enregistres / "absent", sortie=lambda s: None)
