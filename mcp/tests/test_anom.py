"""#429 : état civil des Archives nationales d'outre-mer (ANOM) par le moteur Ligeo de la rediffusion.

Réponses de ``tests/fixtures/anom/`` : **captures réelles** du 7 décembre 2026 depuis le VPS du projet (lecture
seule, User-Agent du plugin, une tentative par URL ; ``MANIFESTE.json`` : URL, date, statut, empreinte). Les noms
qu'elles contiennent sont ceux de l'index public de l'état civil d'Algérie (actes de 1834 à 1858). Une réponse
qu'il faut fabriquer (facette d'une commune non relevée, refus 403) est construite dans le test et dite telle.
Aucun accès réseau."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest
import respx

from genealogiste_mcp import archives, outils, server
from genealogiste_mcp.politique_acces import PolitiqueAcces
from genealogiste_mcp.sources import anom

ANOM = Path(__file__).parent / "fixtures" / "anom"
MANIFESTE_REGISTRE = ("https://recherche-bases-anom.culture.gouv.fr/rediffusion/search/manifest/"
                      "ark--61561-c929168f7f261c22e933ed9ff2f465b8/manifest")


def _fix(nom: str) -> str:
    return (ANOM / nom).read_text(encoding="utf-8")


def _json(nom: str, statut: int = 200) -> httpx.Response:
    return httpx.Response(statut, text=_fix(nom), headers={"Content-Type": "application/json"})


def _params(route, i: int = -1) -> dict[str, list[str]]:
    return parse_qs(urlsplit(str(route.calls[i].request.url)).query, keep_blank_values=True)


def _journal(app, jid: str) -> dict:
    return next(e for e in app.journal.entries() if e["id"] == jid)


# ---------------------------------------------------------------- réponses enregistrées et relevé

def test_manifeste_decrit_chaque_reponse_reelle():
    m = json.loads(_fix("MANIFESTE.json"))
    assert m["service"] == "ANOM" and m["releve_le"] == anom.RELEVE
    assert {e["fichier"] for e in m["reponses"]} == {p.name for p in ANOM.iterdir()} - {"MANIFESTE.json"}
    for e in m["reponses"]:
        assert e["origine"] == "capture réelle" and e["methode"] == "GET", e["fichier"]
        assert e["date"].startswith("2026-12-07T") and isinstance(e["statut"], int), e["fichier"]
        assert e["empreinte"] == "sha256:" + hashlib.sha256((ANOM / e["fichier"]).read_bytes()).hexdigest()
        assert urlsplit(e["url"]).hostname in {"search.rediffusion.anom.ligeo-archives.com",
                                               "recherche-bases-anom.culture.gouv.fr",
                                               "recherche-anom.culture.gouv.fr"}, e["fichier"]


def test_constantes_conformes_au_formulaire_releve():
    conf = json.loads(_fix("formulaire-searchconf.json"))
    assert conf["url"] == anom.MOTEUR and conf["index"] == anom.INDEX
    assert {c for f in conf["fields"] for c in f["fields"]} >= {"territoire", "commune", "noms", "prenoms",
                                                                 "typeacte", "date_text"}
    periodes: dict[str, tuple[int, int]] = {}
    for facette in conf["facets"]:
        for valeur in facette.get("help-values", []):
            m = re.search(r"Période de la recherche :\s*<strong>(\d{4}) à (\d{4})</strong>", valeur["help"]["text"])
            t, (a, b) = unquote(valeur["value"]), (int(m[1]), int(m[2]))
            ancien = periodes.get(t, (a, b))
            periodes[t] = (min(a, ancien[0]), max(b, ancien[1]))
    assert periodes == anom.TERRITOIRES
    aide = next(f for f in conf["fields"] if f["code"] == "noms")["help"]["text"]
    assert "1830-1904" in aide and "Algérie" in aide  # index nominatif : anom.INDEX_NOMINATIF


def test_referentiel_et_politique_d_acces(app):
    s = next(x for x in archives.services() if x["code"] == "ANOM")
    assert s["releve_le"] == "2026-12-07" and s["recherche"] == "anom" and s["ark_naan"] == anom.NAAN
    assert "caomec2" in s["notes"] and "anom_recherche" in s["notes"]
    assert s["visionneuse_acces"]["iiif"] is True and s["visionneuse_acces"]["protection"] is None
    assert not archives.validate()
    p = PolitiqueAcces.depuis_config(app.config)
    assert p.politique("search.rediffusion.anom.ligeo-archives.com").intervalle == 5.0
    assert p.politique("recherche-bases-anom.culture.gouv.fr").intervalle == 5.0  # Crawl-delay: 5
    assert p.politique("search.rediffusion.anom.ligeo-archives.com").categorie == "archives"


def test_catalogue_garde_et_budget():
    assert outils.OUTILS["anom_recherche"] == (outils.RESEAU, outils.COLLECTE)
    assert "anom_recherche" in outils.GARDE_VIVANTS and "anom_recherche" in outils.BUDGET_ENQUETE


# ---------------------------------------------------------------- recherche nominative (Algérie)

@respx.mock
def test_recherche_nominative_algerie(app):
    route = respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-nom-dupont.json"))
    r = server.anom_recherche(nom="Dupont")
    assert route.call_count == 1
    assert _params(route) == {"facet[territoire][0]": ["ALGERIE"], "query[noms]": ["Dupont"], "page": ["1"],
                              "size": ["20"]}
    assert r["total"] == 450 and r["nb_renvoyes"] == 5 and r["page_suivante"] == 2 and r["service"] == "ANOM"
    premier = r["resultats"][0]
    assert premier["type_acte"] == "Mariage" and premier["commune"] == "ALGER" and premier["annee"] == "1834"
    assert premier["principal"] == {"nom": "DUPONT", "prenoms": "FRANCOIS"}
    assert premier["secondaire"] == {"nom": "[SANS]", "prenoms": "LUCIE"}  # tel qu'indexé
    nom_ark = "54ce58d4eb7ad56132d79dcef878f684"
    assert premier["ark"] == f"ark:/61561/{nom_ark}" and premier["id_externe"] == nom_ark
    assert premier["url"] == f"https://recherche-bases-anom.culture.gouv.fr/ark:/61561/{nom_ark}"
    assert premier["manifeste"].endswith(f"/manifest/ark--61561-{nom_ark}/manifest")
    assert premier["numerise"] is True and premier["nb_vues"] == 1
    assert premier["premiere_vue_iiif"] == ("https://recherche-bases-anom.culture.gouv.fr/iiif/ETAT_CIVIL/ETAT_CIVIL/"
                                            "ALGERIE/000094/DAFANCAOM02_ALGEC000094_0160.jpg/info.json")
    assert premier["communicable"] is True and premier["registre"] == "ETAT_CIVIL_ALGERIE_000094"
    # nom composé lu dans les données d'origine, pas dans la liste affichée
    assert r["resultats"][1]["principal"]["nom"] == "DUPONT DU CHAMBON DE MESILLIAC"
    assert "<mark" not in json.dumps(r, ensure_ascii=False)
    sur_trois_vues = r["resultats"][2]  # acte sur plusieurs vues : dao vide, une vignette par vue
    assert sur_trois_vues["nb_vues"] == 3 and sur_trois_vues["premiere_vue_iiif"].endswith("_0120.jpg/info.json")
    assert {"valeur": "ALGER", "nombre": 117} in r["repartition"]["commune"]
    assert "1830-1904" in r["couverture"] and "caomec2" in r["ancien_domaine"] and "archives_naviguer" in r["vues"]
    entree = _journal(app, r["journal"])
    assert (entree["source"], entree["operation"], entree["statut"]) == ("anom", "recherche", "positif")


@respx.mock
def test_nom_exact_ajoute_une_espace(app):
    route = respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-nom-dupont-exact.json"))
    r = server.anom_recherche(territoire="Algérie", nom="DUPONT", nom_exact=True)
    assert _params(route)["query[noms]"] == ["DUPONT "] and r["total"] == 447
    assert all(x["principal"]["nom"] == "DUPONT" for x in r["resultats"])


@respx.mock
def test_recherche_negative_tracee(app):
    respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-negative.json"))
    r = server.anom_recherche(nom="ZQXWJKV", nom_exact=True)
    assert r["resultats"] == [] and r["total"] == 0 and r["fin"] is True
    assert "ne prouve pas l'absence" in r["recherche_negative"]
    assert _journal(app, r["journal"])["statut"] == "negatif"


# ---------------------------------------------------------------- commune, type, période

@respx.mock
def test_commune_prise_dans_le_vocabulaire(app):
    facette = respx.get(anom.FACETTE_COMMUNE).mock(return_value=_json("facette-commune-saint.json"))
    route = respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-blida-naissance-1850-1851.json"))
    r = server.anom_recherche(commune="Saint-Denis-du-Sig", type_acte="N", annee=1850, annee_fin=1851)
    assert _params(facette) == {"query[commune]": ["Saint-Denis-du-Sig"], "query[territoire]": ["ALGERIE"],
                                "size": ["10"]}
    assert r["commune_service"] == "SAINT DENIS DU SIG"  # ni « … CM » ni « … CPE »
    p = _params(route)
    assert p["facet[commune][0]"] == ["SAINT DENIS DU SIG"] and p["facet[typeacte][0]"] == ["Naissance"]
    assert p["query[date_integer_range][0]"] == ["1850"] and p["query[date_integer_range][1]"] == ["1851"]
    assert "query[noms]" not in p
    assert r["resultats"][0]["principal"] == {"nom": "BOURNOT", "prenoms": "HONORINE"}
    assert "secondaire" not in r["resultats"][0]  # naissance : une seule personne indexée


@respx.mock
def test_commune_ambigue_liste_les_valeurs(app):
    respx.get(anom.FACETTE_COMMUNE).mock(return_value=_json("facette-commune-saint.json"))
    route = respx.get(anom.RECHERCHE)
    r = server.anom_recherche(commune="Saint", annee=1850)
    assert "erreur" in r and "SAINT CLOUD" in r["erreur"] and not route.called


@respx.mock
def test_territoire_sans_index_nominatif_registres(app):
    route = respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-guadeloupe-1850.json"))
    refus = server.anom_recherche(territoire="Guadeloupe", nom="Dupont")
    assert "Index nominatif seulement pour l'Algérie" in refus["erreur"] and not route.called
    r = server.anom_recherche(territoire="guadeloupe", annee=1850)
    assert _params(route)["facet[territoire][0]"] == ["GUADELOUPE"] and r["territoire"] == "GUADELOUPE"
    registre = r["resultats"][0]
    assert registre["type_acte"] == "Décès" and registre["commune"] == "ANSE-BERTRAND"
    assert "principal" not in registre and registre["nb_vues"] == 23 and registre["communicable"] is True
    assert registre["manifeste"] == MANIFESTE_REGISTRE
    table = r["resultats"][2]
    assert table["type_acte"] == "Table annuelle des naissances" and "communicable" not in table


@respx.mock
def test_territoire_par_facette_valeur_exacte(app):
    route = respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-iles-du-vent-1890.json"))
    r = server.anom_recherche(territoire="Îles du Vent", annee=1890, type_acte="Tous actes")
    assert _params(route)["facet[territoire][0]"] == ["ILES DU VENT"]
    assert _params(route)["facet[typeacte][0]"] == ["Tous actes"]
    assert {x["territoire"] for x in r["resultats"]} == {"ILES DU VENT"}


@pytest.mark.parametrize("kwargs,message", [
    ({"territoire": "Atlantide", "annee": 1850}, "inconnu du moteur"),
    ({}, "Préciser au moins"),
    ({"nom": "Dupont", "annee": 1851, "annee_fin": 1850}, "annee_fin"),
    ({"nom": "Dupont", "page": 0}, "page"),
])
def test_validation_sans_requete(app, kwargs, message):
    with respx.mock(assert_all_called=False) as m:
        route = m.route()
        r = server.anom_recherche(**kwargs)
    assert message in r["erreur"] and not route.called


@respx.mock
def test_avertissements_de_periode(app):
    respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-negative.json"))
    r = server.anom_recherche(nom="Dupont", annee=1910)
    assert "plus nominatif" in r["avertissement_index"]
    r = server.anom_recherche(territoire="LOUISIANE", annee=1850)
    assert "1720-1734" in r["hors_periode"]


# ---------------------------------------------------------------- communicabilité

@respx.mock
def test_acte_non_communicable_ecarte_sans_nom(app):
    respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-blida-naissance-1850-1851.json"))
    r = anom.rechercher(app.sctx, annee=1850, annee_fin=1851, type_acte="N", aujourdhui=date(1900, 1, 1))
    assert r["resultats"] == [] and "5 acte(s)" in r["ecartes_communicabilite"]
    assert "BOURNOT" not in json.dumps(r, ensure_ascii=False)
    assert "BOURNOT" not in app.config.journal_path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- erreurs, blocages

@respx.mock
def test_taille_refusee_erreur_explicite(app):
    respx.get(anom.RECHERCHE).mock(return_value=_json("recherche-taille-100.json", 400))
    r = server.anom_recherche(nom="Dupont")
    assert "size must be greater than 0 and less than 100" in r["erreur"]


@respx.mock
def test_format_inattendu_erreur_explicite(app):
    respx.get(anom.RECHERCHE).respond(200, json={"hits": "?"})
    r = server.anom_recherche(nom="Dupont")
    assert "relevé du 2026-12-07 à refaire" in r["erreur"]


@respx.mock
def test_defi_anubis_bloque_sans_contournement(app):
    """Page de défi Anubis réelle (portail recherche-anom) servie, pour le test, par le moteur."""
    route = respx.get(anom.RECHERCHE).respond(200, text=_fix("anubis-recherche-anom.html"),
                                              headers={"Content-Type": "text/html; charset=utf-8"})
    r = server.anom_recherche(nom="Dupont")
    assert route.call_count == 1  # aucun nouvel essai, aucun pass-challenge
    assert r["statut"] == "bloque_antirobot" and r["protection"] == "Anubis" and r["service"] == "ANOM"
    assert r["suite"]["ouvrir"] == anom.FORMULAIRE and r["suite"]["relancer"] is False
    assert _journal(app, r["journal"])["statut"] == "bloque_antirobot"


@respx.mock
def test_refus_403_traite_comme_blocage(app):
    """Réponse fabriquée : le 403 « Request forbidden by administrative rules » relevé le 2026-12-05 (#429)."""
    route = respx.get(anom.RECHERCHE).respond(403, text="Request forbidden by administrative rules.")
    r = server.anom_recherche(nom="Dupont")
    assert route.call_count == 1
    assert r["statut"] == "bloque_antirobot" and r["protection"] == "refus HTTP 403"
    assert r["tache_manuelle"]["statut"] == "a_faire" and r["url_formulaire"] == anom.FORMULAIRE


# ---------------------------------------------------------------- vues : manifeste IIIF public

@respx.mock
def test_manifeste_du_resultat_lu_par_archives_naviguer(app):
    respx.get(MANIFESTE_REGISTRE).mock(return_value=_json("manifeste-anse-bertrand-deces-1850.json"))
    r = server.archives_naviguer(MANIFESTE_REGISTRE, page=1, pas=3)
    assert r["nb_vues"] == 23 and len(r["vues"]) == 3, r
    assert r["vues"][0]["service_iiif"] == ("https://recherche-bases-anom.culture.gouv.fr/iiif/ETAT_CIVIL/ETAT_CIVIL/"
                                            "GUADELOUPE/850115/DAFCAOM04_DPPCEC_850115_0364.jpg")
