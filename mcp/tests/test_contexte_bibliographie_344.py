"""#344 : OpenAlex, recherche SPARQL de Persée et IdRef (sur demande) dans contexte_bibliographie.

Réponses réelles enregistrées le 2026-12-07 (tests/fixtures/contexte/reponses/{openalex,persee-sparql,idref}/,
MANIFESTE.json), rejouées par respx ; aucun test n'accède au réseau."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus, urlsplit

import httpx
import pytest
import respx
from test_contexte_bibliographie import HOTES, TEMOIN, _corps
from test_contexte_protocoles import REPONSES, analyser, lire, retenues

from genealogiste_mcp import server
from genealogiste_mcp.config import Config
from genealogiste_mcp.contexte import services as srv
from genealogiste_mcp.contexte.gabarits import (
    GABARITS,
    ORDRE,
    SUR_DEMANDE,
    Recherche,
    RequeteImpossible,
    epurer_openalex,
    persee_termes,
)
from genealogiste_mcp.contexte.modeles import Reference
from genealogiste_mcp.contexte.protocoles import ReponseInvalide, sparql

IDREF = "https://www.idref.fr/Sru/Solr"
CLE = "cle-openalex-tres-secrete"  # factice, comme tests/test_sources_contexte.py


def _cfg() -> Config:
    return Config(data_dir=Path("/tmp/x"), cache_path=Path("/tmp/x.sqlite"))


@pytest.fixture
def tous_simules():
    """Les services par défaut et IdRef répondent avec leur réponse enregistrée du cas témoin."""
    with respx.mock(assert_all_called=False) as router:
        routes = {code: router.get(url__startswith=url).respond(200, text=_corps(code))
                  for code, url in {**HOTES, "IDREF": IDREF}.items()}
        router.route().respond(599)
        router.routes_service = routes
        yield router


def _journal(app) -> str:
    return app.journal.path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- catalogue et réponses enregistrées

def test_services_livres_et_sur_demande():
    assert ORDRE[-2:] == ("OPENALEX", "PERSEE-SPARQL") and SUR_DEMANDE == ("IDREF",)
    assert set(GABARITS) == {*ORDRE, *SUR_DEMANDE} and set(HOTES) == set(ORDRE)
    assert set(SUR_DEMANDE) <= set(srv.actifs_par_defaut())  # activé, mais interrogé seulement quand il est nommé


@pytest.mark.parametrize("code", ["OPENALEX", "PERSEE-SPARQL", "IDREF"])
def test_reponses_reelles_enregistrees_et_manifeste(code):
    dossier = REPONSES / code.lower()
    manifeste = json.loads((dossier / "MANIFESTE.json").read_text(encoding="utf-8"))
    assert manifeste["service"] == code and manifeste["reponses"]
    for r in manifeste["reponses"]:
        assert (dossier / r["fichier"]).is_file() and r["statut"] == 200 and r["date"].startswith("2026-12-07")
        assert srv.url_autorisee(code, r["url"]), r["url"]
        for interdit in ("mailto", "api_key", "@"):
            assert interdit not in r["url"]
    assert srv.par_code(code)["protocole"] == GABARITS[code].protocole
    # l'URL enregistrée est celle que le gabarit émet pour le cas témoin
    params = GABARITS[code].parametres(Recherche(("Courrières",), "mines", 5), _cfg())
    assert str(httpx.URL(srv.par_code(code)["url_api"], params=params)) == manifeste["reponses"][0]["url"]


@pytest.mark.parametrize("code,fichier", [("IDREF", "courrieres-mines.json"), ("IDREF", "courrieres.json")])
def test_chaque_notice_idref_retenue_construit_une_reference(code, fichier):
    notices = retenues(code, fichier)
    assert notices
    for n in notices:
        ref = Reference(service=code, requete="https://x.example/", consulte_le="2026-12-07", **n.champs)
        assert ref.identifiant.type == "ppn" and ref.nature == "index" and ref.lu == "notice_seule"


# ---------------------------------------------------------------- OpenAlex

def test_openalex_notices():
    total, notices = analyser("OPENALEX", "courrieres-mines.json")
    assert total == 466 and len(notices) == 5
    lancet = next(n.champs for n in notices if not n.ecart and n.champs["annee"] == 1907)
    assert lancet["identifiant"].cle == "doi:10.1016/s0140-6736(01)37980-1"  # parenthèses du DOI conservées
    assert lancet["publication"] == "The Lancet" and lancet["type_document"] == "article"
    assert lancet["pages"] == "1768-1772" and lancet["volume"] == "169" and lancet["numero"] == "4374"
    assert lancet["auteurs"] == ["Thomas Oliver"] and lancet["acces"] == "libre"
    assert lancet["nature"] == "secondaire"
    sans_doi = [n for n in notices if n.ecart]
    assert len(sans_doi) == 3
    assert all("sans DOI" in n.ecart and "https://openalex.org/W" in n.ecart for n in sans_doi)


def test_openalex_forme_inattendue():
    for mauvais in ({}, {"results": {}}, {"meta": {"count": 1}}, []):
        with pytest.raises(ReponseInvalide):
            GABARITS["OPENALEX"].analyser(mauvais)
    assert GABARITS["OPENALEX"].analyser({"results": []}) == (None, [])


def test_openalex_reponse_enregistree_sans_avis_ni_identifiant_personnel():
    """La réduction retire l'avis du service sur la clé d'API, les ORCID et les affiliations des auteurs."""
    texte = (REPONSES / "openalex" / "courrieres-mines.json").read_text(encoding="utf-8")
    d = json.loads(texte)
    assert set(d["meta"]) == {"count", "page", "per_page"}
    assert "orcid" not in texte.lower() and "notice" not in d["meta"]
    assert epurer_openalex(d) == d  # idempotente


def test_openalex_sans_cle_ni_mailto_par_defaut(app, tous_simules):
    app.config.crossref_mailto = "chercheur@exemple.fr"  # ne concerne que Crossref
    r = server.contexte_bibliographie(**{**TEMOIN, "services": ["OPENALEX"]})
    (url,) = [str(c.request.url) for c in tous_simules.calls]
    q = parse_qs(urlsplit(url).query)
    assert set(q) == {"search", "filter", "per-page", "select"} and q["search"] == ["Courrières mines"]
    assert q["per-page"] == ["10"] and "authorships" in q["select"][0]
    assert r["services_interroges"][0]["total"] == 466 and r["nb_references"] == 2
    assert all(x["service"] == "OPENALEX" and x["identifiant"]["type"] == "doi" for x in r["references"])
    assert len(r["notices_ecartees"]) == 3 and all("sans DOI" in e["motif"] for e in r["notices_ecartees"])


def test_openalex_cle_envoyee_jamais_journalisee_renvoyee_ni_gardee(app):
    """Clé personnelle facultative : envoyée en paramètre, masquée dans la sortie et le journal ; la réponse est
    épurée avant le cache et le registre, même si le service y répète la clé."""
    app.config.cles_contexte = {"OPENALEX": CLE}
    du_service = json.loads(_corps("OPENALEX"))
    du_service["meta"].update({"notice": f"clé {CLE}", "x_query": {"url": f"/works?api_key={CLE}"}})
    with respx.mock(assert_all_called=False) as router:
        route = router.get(url__startswith=HOTES["OPENALEX"]).respond(200, json=du_service)
        r = server.contexte_bibliographie(**{**TEMOIN, "services": ["OPENALEX"]})
        again = server.contexte_bibliographie(**{**TEMOIN, "services": ["OPENALEX"]})
    assert route.call_count == 1 and again["services_interroges"][0]["depuis_cache"] is True
    assert f"api_key={CLE}" in str(route.calls[0].request.url)
    assert r["nb_references"] == 2 and "***" in unquote_plus(r["services_interroges"][0]["requete"])
    assert CLE not in json.dumps([r, again], ensure_ascii=False) and CLE not in _journal(app)
    assert CLE not in app.config.references_consultees_path.read_text(encoding="utf-8")
    assert CLE.encode() not in app.config.cache_path.read_bytes()


def test_openalex_echec_avec_cle_masquee(app):
    app.config.cles_contexte = {"OPENALEX": CLE}
    with respx.mock(assert_all_called=False) as router:
        router.get(url__startswith=HOTES["OPENALEX"]).mock(
            side_effect=lambda req: httpx.Response(400, text=f"mauvaise requête {req.url}"))
        r = server.contexte_bibliographie(**{**TEMOIN, "services": ["OPENALEX"]})
    assert r["services_en_echec"] and CLE not in json.dumps(r, ensure_ascii=False) and CLE not in _journal(app)


@pytest.mark.parametrize("code", ["OPENALEX", "PERSEE-SPARQL", "IDREF"])
def test_blocage_statut_structure_sans_contournement(app, code):
    """403 avec défi anti-robot : une seule requête, statut structuré existant, aucune référence."""
    defi = httpx.Response(403, headers={"cf-mitigated": "challenge", "Content-Type": "text/html"},
                          text="<html><title>Just a moment...</title></html>")
    with respx.mock(assert_all_called=False) as router:
        route = router.route().mock(return_value=defi)
        r = server.contexte_bibliographie(**{**TEMOIN, "services": [code]})
    assert route.call_count == 1 and r["references"] == [] and "erreur" in r
    (echec,) = r["services_en_echec"]
    assert echec["service"] == code and echec["journal"] and echec.get("protection")
    assert echec.get("tache_manuelle")


def test_doi_commun_openalex_crossref_dedoublonne(app, tous_simules):
    r = server.contexte_bibliographie(**TEMOIN)
    assert [s["service"] for s in r["services_interroges"]] == list(ORDRE)
    accident = [x for x in r["references"] if x["identifiant"]["valeur"] == "10.1051/metal/190603120709"]
    assert len(accident) == 1 and accident[0]["trouvee_par"] == ["CROSSREF", "OPENALEX"]


# ---------------------------------------------------------------- Persée (SPARQL)

def test_sparql_lignes_et_formes_inattendues():
    lignes = sparql.lignes(lire("persee-sparql", "courrieres-mines.json"))
    assert lignes and {"doc", "titre", "doi", "annee", "nom"} <= set(lignes[0])
    assert sparql.lignes(lire("persee-sparql", "billy-montigny-mines.json")) == []
    assert sparql.lignes({"head": {}, "results": {"bindings": [{"a": {"type": "literal", "value": " x "}, "b": {}}]}}) \
        == [{"a": "x"}]
    for mauvais in ({}, [], "texte", {"head": {}}, {"results": {"bindings": []}}, {"head": {}, "results": {}},
                    {"boolean": True}):
        with pytest.raises(ReponseInvalide):
            sparql.lignes(mauvais)


def test_persee_notices():
    total, notices = analyser("PERSEE-SPARQL", "courrieres-mines.json")
    assert total is None and len(notices) == 1  # une notice par article, quel que soit le nombre de lignes
    c = notices[0].champs
    assert c["identifiant"].cle == "doi:10.3406/hes.2006.2619" and c["auteurs"] == ["Conus, Marie-France"]
    assert c["titre"].startswith("Une entreprise face à la gestion") and c["annee"] == 2006
    assert c["publication"] == "Histoire, économie et société" and c["pages"] == "61-78" and c["numero"] == "4"
    assert c["volume"] == "" and c["type_document"] == "article" and c["nature"] == "secondaire_savante"
    assert analyser("PERSEE-SPARQL", "billy-montigny-mines.json") == (None, [])


def test_persee_auteurs_dans_l_ordre_de_la_citation():
    def ligne(nom, prenom):
        return {var: {"type": "literal", "value": v} for var, v in {
            "doc": "http://data.persee.fr/doc/x#Web", "titre": "Titre", "doi": "10.3406/rnord.1982.3879",
            "numero": "Revue du Nord, tome 64, n°253, Avril-juin 1982.", "revue": "Revue du Nord",
            "citation": "Thiébault Jean-Louis, Wallon-Leducq Christian-Marie. Titre.", "nom": nom,
            "prenom": prenom}.items()}

    contenu = {"head": {"vars": []}, "results": {"bindings": [ligne("Wallon-Leducq", "Christian-Marie"),
                                                               ligne("Thiébault", "Jean-Louis")]}}
    _, (n,) = GABARITS["PERSEE-SPARQL"].analyser(contenu)
    assert n.champs["auteurs"] == ["Thiébault, Jean-Louis", "Wallon-Leducq, Christian-Marie"]
    assert n.champs["volume"] == "64" and n.champs["numero"] == "253" and n.champs["pages"] == ""


@pytest.mark.parametrize("lieux,sujet,attendu", [
    (("Courrières",), "mines", "'Courrières' AND 'mines'"),
    (("Billy-Montigny", "Denain"), "mineur de fond", "('Billy-Montigny' OR 'Denain') AND 'mineur' AND 'de' AND 'fond'"),
    (("Saint-Amand-Montrond",), "", "'Saint-Amand-Montrond'"),
    (("L'Isle-Adam",), "", "'L Isle-Adam'"),
    ((), 'mines" } UNION { ?s ?p ?o', "'mines' AND 'UNION' AND 's' AND 'p' AND 'o'"),
    ((), "mines' OR 'x", "'mines' AND 'x'"),
    ((), "?? --", ""),
])
def test_persee_termes_neutralises(lieux, sujet, attendu):
    assert persee_termes(Recherche(lieux, sujet, 5)) == attendu


def test_persee_requete_sans_injection():
    q = GABARITS["PERSEE-SPARQL"].parametres(Recherche(("Courrières",), 'mines" . ?x ?y ?z } #', 7), _cfg())["query"]
    assert """bif:contains "'Courrières' AND 'mines' AND 'x' AND 'y' AND 'z'" .""" in q and "LIMIT 7 }" in q
    assert q.count('"') == 4  # le littéral de recherche et « #Web », rien d'autre
    assert sparql.litteral('a"b\\c\nd') == '"a b c d"'
    with pytest.raises(RequeteImpossible):
        GABARITS["PERSEE-SPARQL"].parametres(Recherche((), "??", 5), _cfg())


def test_persee_requete_impossible_ecartee_sans_requete(app, tous_simules):
    r = server.contexte_bibliographie(sujet="?? !!", services=["PERSEE-SPARQL", "OPENALEX"])
    assert [s["service"] for s in r["services_interroges"]] == ["OPENALEX"]
    assert not tous_simules.routes_service["PERSEE-SPARQL"].called
    (ecarte,) = r["services_ecartes"]
    assert ecarte["service"] == "PERSEE-SPARQL" and "aucun terme cherchable" in ecarte["motif"]


def test_persee_reference_dans_le_cas_temoin(app, tous_simules):
    r = server.contexte_bibliographie(**TEMOIN)
    conus = next(x for x in r["references"] if x["identifiant"]["valeur"] == "10.3406/hes.2006.2619")
    assert "PERSEE-SPARQL" in conus["trouvee_par"] and conus["nature"] == "secondaire_savante"
    assert conus["pertinence"]["lieu"] == "demande" and conus["pertinence"]["periode"] == "recoupe"
    assert "Conus, Marie-France" in conus["citation"] or "CONUS" in conus["citation"]
    assert app.registre_references.est_consultee("doi:10.3406/hes.2006.2619")
    (appel,) = [c for c in tous_simules.calls if c.request.url.host == "data.persee.fr"]
    assert parse_qs(urlsplit(str(appel.request.url)).query)["format"] == ["application/sparql-results+json"]


def test_persee_silence_les_autres_repondent(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(url__startswith=HOTES["PERSEE-SPARQL"]).mock(side_effect=httpx.ReadTimeout("silence"))
        router.get(url__startswith=HOTES["OPENALEX"]).respond(200, text=_corps("OPENALEX"))
        r = server.contexte_bibliographie(**{**TEMOIN, "services": ["PERSEE-SPARQL", "OPENALEX"]})
    assert [e["service"] for e in r["services_en_echec"]] == ["PERSEE-SPARQL"]
    assert [s["service"] for s in r["services_interroges"]] == ["OPENALEX"] and r["references"] and "erreur" not in r


def test_persee_oai_et_openedition_ecartes_avec_leur_motif(app):
    with respx.mock(assert_all_called=False) as router:
        route = router.route().respond(200, json={})
        r = server.contexte_bibliographie(**{**TEMOIN, "services": ["PERSEE", "OPENEDITION"]})
    assert not route.called
    motifs = {e["service"]: e["motif"] for e in r["services_ecartes"]}
    assert "PERSEE-SPARQL" in motifs["PERSEE"] and "robots.txt" in motifs["PERSEE"]
    assert "Isidore" in motifs["OPENEDITION"] and "non qualifiée" in motifs["OPENEDITION"]
    assert "sur demande : IDREF" in motifs["OPENEDITION"]


# ---------------------------------------------------------------- IdRef (sur demande)

def test_idref_parametres():
    p = GABARITS["IDREF"].parametres(Recherche(("Courrières",), "mines", 5), _cfg())
    assert p["q"] == 'all:("Courrières" AND mines)' and p["fq"] == "recordtype_z:(a OR b)" and p["rows"] == "5"
    assert GABARITS["IDREF"].parametres(Recherche((), 'a:b) OR (*', 5), _cfg())["q"] == "all:((a AND b))"


def test_idref_notices_personnes_et_collectivites():
    total, notices = analyser("IDREF", "courrieres.json")
    assert total == 8 and len(notices) == 5 and not [n for n in notices if n.ecart]
    types = [n.complement["autorite"]["type"] for n in notices]
    assert types.count("personne") == 1 and types.count("collectivite") == 4
    compagnie = next(n for n in notices if n.champs["identifiant"].valeur == "028285352")
    assert compagnie.champs["titre"] == "Compagnie des mines de houille de Courrières (France)"
    autorite = compagnie.complement["autorite"]
    assert autorite["variantes"] == ["Courrières (Pas-de-Calais) -- Compagnie des mines de houille"]
    assert "http://catalogue.bnf.fr/ark:/12148/cb12015242b" in autorite["identifiants_externes"]
    assert autorite["url"] == "https://www.idref.fr/028285352"
    _, autre = GABARITS["IDREF"].analyser({"response": {"numFound": 1, "docs": [
        {"ppn_z": "027226794", "recordtype_z": "d", "affcourt_z": "Mines"}]}})
    assert "autre type" in autre[0].ecart


def test_idref_jamais_interroge_par_defaut(app, tous_simules):
    r = server.contexte_bibliographie(**TEMOIN)
    assert not tous_simules.routes_service["IDREF"].called
    assert "IDREF" not in {s["service"] for s in r["services_interroges"]}
    assert not [x for x in r["references"] if x["nature"] == "index" or "autorite" in x]


def test_idref_sur_demande_reference_registre_et_journal(app, tous_simules):
    r = server.contexte_bibliographie(**{**TEMOIN, "services": ["IDREF"]})
    assert [s["service"] for s in r["services_interroges"]] == ["IDREF"] and r["nb_references"] == 1
    (ref,) = r["references"]
    assert ref["identifiant"] == {"type": "ppn", "valeur": "028285352"} and ref["nature"] == "index"
    assert ref["service"] == "IDREF" and ref["lu"] == "notice_seule" and "028285352" in ref["citation"]
    assert ref["autorite"]["type"] == "collectivite" and ref["pertinence"]["lieu"] == "demande"
    assert app.registre_references.est_consultee("ppn:028285352")
    lignes = [json.loads(x) for x in _journal(app).splitlines() if x.strip()]
    assert [(x["source"], x["operation"], x["statut"]) for x in lignes] == [("idref", "bibliographie", "positif")]
    assert srv.url_autorisee("IDREF", str(tous_simules.calls[0].request.url))


def test_idref_garde_des_vivants_conservee(app_famille):
    """Un nom de personne vivante de l'arbre dans ``sujet`` est refusé avant toute requête, IdRef compris."""
    with respx.mock(assert_all_called=False) as router:
        route = router.route().respond(200, json={})
        par_sujet = server.contexte_bibliographie(sujet="Lucas MARTIN", services=["IDREF"])
        par_id = server.contexte_bibliographie(personne="I9", services=["IDREF"])
    assert "refus" in par_sujet and "refus" in par_id and not route.called


@pytest.mark.parametrize("app_contexte", ["mineur_artois_oklahoma"], indirect=True)
def test_identite_de_la_personne_jamais_envoyee_aux_nouveaux_services(app_contexte, tous_simules):
    r = server.contexte_bibliographie(personne="I1", sujet="Wattecamps mineur",
                                      services=["OPENALEX", "PERSEE-SPARQL", "IDREF"])
    assert len(tous_simules.calls) == 0
    assert {e["service"] for e in r["services_en_echec"]} == {"OPENALEX", "PERSEE-SPARQL", "IDREF"}
    r = server.contexte_bibliographie(personne="I1", services=["OPENALEX", "PERSEE-SPARQL", "IDREF"])
    assert len(tous_simules.calls) == 3
    for appel in tous_simules.calls:
        url = unquote_plus(str(appel.request.url)).lower()
        assert "wattecamps" not in url and "anselme" not in url, url
