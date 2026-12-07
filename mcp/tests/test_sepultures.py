"""Sépultures (#354) : référentiel, liens pour une personne décédée seulement, pistes, statut de preuve d'une
tombe, nommage d'une photo de tombe. Sans réseau."""

from datetime import date
from pathlib import Path

import pytest

from genealogiste_mcp import fr_sources, outils, pieces, server, sites_tiers
from genealogiste_mcp.evidence import assess_citations
from genealogiste_mcp.models import Citation, Source, Tree
from genealogiste_mcp.sources import liens

RELEVE = "2026-12-07"
SITES_DE_L_ISSUE = ("GENEANET-CIMETIERES", "FINDAGRAVE", "BILLIONGRAVES", "MEMORIALGENWEB", "MDH-SEPULTURES", "CWGC",
                    "VOLKSBUND", "ABMC", "JOWBR", "LANDRU", "APPL")


def _site(code):
    return next(s for s in sites_tiers.sites() if s["code"] == code)


def _codes(r):
    return [x["code"] for x in r["sepultures"]]


# ---------------------------------------------------------------- référentiel

def test_chaque_site_de_l_issue_a_un_etat_d_acces_date():
    assert sites_tiers.validate() == []
    for code in SITES_DE_L_ISSUE:
        s = _site(code)
        assert s["type"] == "cimetieres_monuments" and sites_tiers.THEME_SEPULTURES in s["themes"], code
        assert s["site_repond_le"] == RELEVE and "#354" in s["origine"] and s["verifie_le"] == "", code
        assert s["protection"] in sites_tiers.PROTECTIONS and s["notes"], code


def test_site_protege_ou_interdit_aux_robots_lien_d_accueil_seulement():
    proteges = {c: _site(c)["protection"] for c in SITES_DE_L_ISSUE if _site(c)["protection"] != "aucune"}
    assert proteges == {"GENEANET-CIMETIERES": "cloudflare", "FINDAGRAVE": "robots", "BILLIONGRAVES": "robots",
                        "MEMORIALGENWEB": "captcha", "CWGC": "defi_js", "LANDRU": "robots"}
    for code in proteges:
        s = _site(code)
        assert "recherche" not in s
        assert sites_tiers.lien(s, "DUPONT", "Jean")["url"] == s["url"]  # jamais de nom dans l'URL
    # un modèle de recherche n'existe que là où un formulaire GET a été relevé sur un site sans protection
    assert [c for c in SITES_DE_L_ISSUE if "recherche" in _site(c)] == ["APPL"]


def test_protection_robots_refuse_un_modele_de_recherche(monkeypatch):
    s = dict(_site("APPL"), protection="robots")
    monkeypatch.setattr(sites_tiers, "sites", lambda: (s,))
    assert any("protégé" in e for e in sites_tiers.validate())


def test_sources_catalogue_liste_les_sepultures():
    r = server.sources_catalogue(type="cimetieres_monuments")
    assert set(SITES_DE_L_ISSUE) <= {s["code"] for s in r["sites_tiers"]}
    assert "JOWBR" in {s["code"] for s in server.sources_catalogue(theme="juifs")["sites_tiers"]}


# ---------------------------------------------------------------- liens_recherche

def test_liens_recherche_propose_les_sepultures_d_une_personne_decedee():
    r = server.liens_recherche("DUPONT", "Jean", "1890", "Somain (59)", "1916")
    codes = _codes(r)
    assert codes[0] == "GENEANET-CIMETIERES"
    assert {"MEMORIALGENWEB", "MDH-SEPULTURES", "FINDAGRAVE", "BILLIONGRAVES", "CWGC", "VOLKSBUND", "ABMC"} <= set(codes)
    assert "APPL" not in codes and "AP" not in codes  # Paris seulement
    assert "JOWBR" not in codes and "LIBRA-MEMORIA" not in codes  # confession jamais déduite ; avis de décès récents
    assert codes.index("LANDRU") > codes.index("MDH-SEPULTURES")  # personnalités en dernier des sites nationaux
    assert "ne confirme pas seule une date" in r["sepultures_avertissement"]
    assert "acte de décès" in r["sepultures_avertissement"] and "présumée vivante" in r["sepultures_avertissement"]
    for x in r["sepultures"]:
        assert x["url"].startswith("https://") and "DUPONT" not in x["url"] and "Jean" not in x["url"]
        assert x["avertissement"] == "piste : remonter à l'acte de décès"
    geneanet = r["sepultures"][0]
    assert geneanet["protection"] == "cloudflare" and geneanet["commune"] == "Somain"
    assert "sepultures_omises" not in r


def test_liens_recherche_jamais_de_sepultures_pour_un_vivant_possible():
    for args in (("DUPONT", "Jean"), ("DUPONT", "Jean", "1990", "Somain (59)"),
                 ("DUPONT", "Jean", f"{date.today().year - 99}"), ("DUPONT", "Jean", "", "Somain (59)", "illisible")):
        r = server.liens_recherche(*args)
        assert "sepultures" not in r and "sepultures_avertissement" not in r, args
        assert "decede_vers" in r["sepultures_omises"]
        assert not any("cimetieres" in x["url"] or "findagrave" in x["url"] for x in r["liens"])


def test_decede_seuil_des_vivants():
    auj = date(2026, 12, 7)
    assert liens._decede("", 2020, auj) and liens._decede("1990", 2020, auj)
    assert liens._decede("1926", None, auj) and not liens._decede("1927", None, auj)
    assert not liens._decede("ABT 1925", None, auj)  # borne haute 1927 : peut être vivant
    assert not liens._decede("", None, auj) and not liens._decede("illisible", None, auj)


def test_liens_recherche_naissance_ancienne_sans_date_de_deces():
    r = server.liens_recherche("DUPONT", "Jean", "1850", "Somain (59)")
    assert {"GENEANET-CIMETIERES", "MDH-SEPULTURES", "VOLKSBUND", "CWGC"} <= set(_codes(r))  # décès non daté : tout


def test_sepultures_de_guerre_selon_l_annee_du_deces():
    avant = _codes(server.liens_recherche("DUPONT", "Jean", "1800", "Somain (59)", "1860"))
    assert not {"MDH-SEPULTURES", "CWGC", "ABMC", "VOLKSBUND"} & set(avant) and "GENEANET-CIMETIERES" in avant
    en_1900 = _codes(server.liens_recherche("DUPONT", "Jean", "1850", "Somain (59)", "1900"))
    assert "MDH-SEPULTURES" in en_1900 and not {"CWGC", "ABMC", "VOLKSBUND"} & set(en_1900)
    assert "VOLKSBUND" not in _codes(server.liens_recherche("DUPONT", "Jean", "1900", "Somain (59)", "1960"))


def test_paris_registres_d_inhumation_et_pere_lachaise():
    r = server.liens_recherche("DUPONT", "Jean", "1850", "Paris (75)", "1900")
    assert _codes(r)[:2] == ["AP", "APPL"]
    ap, appl = r["sepultures"][:2]
    assert ap["url"] == liens.INHUMATIONS_PARIS_URL and "1804-1975" in ap["note"] and "Source originale" in ap["note"]
    assert appl["url"] == "https://www.appl-lachaise.net/?s=DUPONT"  # construit localement, ouvert par l'utilisateur
    assert "AP" not in _codes(server.liens_recherche("DUPONT", "Jean", "1900", "Paris (75)", "1990"))
    assert "AP" not in _codes(server.liens_recherche("DUPONT", "Jean", "1750", "Paris (75)", "1800"))


def test_lieu_hors_de_france_sites_internationaux_seulement():
    codes = _codes(server.liens_recherche("MARTIN", "Jean", "1881", "Delémont, Jura, Suisse", "1916"))
    assert {"FINDAGRAVE", "BILLIONGRAVES", "VOLKSBUND"} <= set(codes)
    assert not {"GENEANET-CIMETIERES", "MEMORIALGENWEB", "MDH-SEPULTURES", "LANDRU", "APPL", "AP"} & set(codes)


def test_memoire_des_hommes_domaine_qui_repond():
    r = server.liens_recherche("DUPONT", "Jean", "1890", "Somain (59)", "1916")
    mdh = next(x for x in r["liens"] if x["site"].startswith("Mémoire des hommes"))
    assert mdh["url"] == "https://www.memoiredeshommes.defense.gouv.fr/"


def test_liens_recherche_reste_une_lecture_locale():
    # aucun appel réseau : pas de garde des vivants à inscrire, mais les sépultures suivent la règle des vivants
    assert outils.OUTILS["liens_recherche"] == (outils.LECTURE, outils.LECTURE)
    assert "liens_recherche" not in outils.GARDE_VIVANTS


# ---------------------------------------------------------------- prochaine_source, cotes_a_consulter

def test_prochaine_source_deces_la_sepulture_oriente_vers_l_acte():
    pistes = server.prochaine_source("DEAT", "1916", "Somain (59)")
    noms = [p["source"] for p in pistes]
    assert noms[0].startswith("Acte de décès")  # l'acte reste la première source
    assert noms[-3:] == ["Registre d'inhumation et acte de concession du cimetière de Somain (59)",
                         "Sépultures de guerre (Mémoire des hommes)", "Tombe et relevé du cimetière de Somain (59)"]
    concession, _, tombe = pistes[-3:]
    assert concession["cote_typique"] == fr_sources.CONCESSIONS_CIMETIERE
    assert concession["cote_typique"].startswith("mairie") and "E-dépôt" in concession["cote_typique"]
    assert "ne confirme pas seule une date" in tombe["avertissement"] and "survivant" in tombe["avertissement"]
    assert "liens_recherche" in tombe["cote_typique"]


def test_prochaine_source_sepultures_selon_la_date():
    def noms(fait, annee, lieu="Somain (59)"):
        return [p["source"] for p in server.prochaine_source(fait, annee, lieu)]

    assert not any("Sépultures de guerre" in n for n in noms("DEAT", "1900"))
    assert any("Sépultures de guerre" in n for n in noms("DEAT", "1870"))
    assert any("Sépultures de guerre" in n for n in noms("BURI", "1943"))
    ancien = noms("BURI", "1750")
    assert not any("concession" in n for n in ancien) and ancien[-1].startswith("Tombe et relevé")
    for fait in ("BIRT", "MARR", "OCCU"):
        assert not any("Tombe" in n or "concession" in n for n in noms(fait, "1900")), fait


def test_prochaine_source_sepultures_hors_de_france_et_pays_inconnu():
    belge = server.prochaine_source("DEAT", "1900", "Tournai, Belgique")
    assert not any("concession" in p["source"] for p in belge)  # fonds communaux français : sans objet
    assert belge[-1]["source"] == "Tombe et relevé du cimetière de Tournai"
    inconnu = next(p for p in server.prochaine_source("DEAT", "1900", "Charleroi") if "concession" in p["source"])
    assert inconnu["condition"] == fr_sources.SI_FRANCE and inconnu["cote_typique"].endswith(fr_sources.SI_FRANCE)


def test_cotes_a_consulter_porte_les_pistes_de_sepulture():
    r = server.cotes_a_consulter("DEAT", "1916", "Somain (59)")
    assert [p["source"] for p in r["sources"]][-1] == "Tombe et relevé du cimetière de Somain (59)"


# ---------------------------------------------------------------- statut de preuve (docs/gedcom-extensions.md)

def _arbre():
    t = Tree()
    t.sources["S1"] = Source("S1", titre="Somain, registre des décès 1916", type_source="originale")
    t.sources["S2"] = Source("S2", titre="Tombe DUPONT, cimetière de Somain", type_source="derivee")
    t.sources["S3"] = Source("S3", titre="Relevé du cimetière de Somain (en ligne)", type_source="derivee",
                             original="S2")
    t.sources["S4"] = Source("S4", titre="Relevé du cimetière de Somain (non rattaché)", type_source="derivee")
    return t


ACTE = dict(source="S1", page="vue 12, acte n°4", type_source="originale", information="primaire",
            consultation="image")
TOMBE = dict(source="S2", type_source="derivee", information="secondaire", consultation="image")
RELEVE_LIE = dict(source="S3", type_source="derivee", information="secondaire", consultation="transcription")


def test_une_tombe_seule_ne_confirme_pas_une_date():
    r = assess_citations([Citation(**TOMBE)], _arbre())
    assert (r["statut"], r["points"], r["sources_independantes"]) == ("hypothese", 1.0, 1)


def test_tombe_et_son_releve_rattache_comptent_une_fois():
    r = assess_citations([Citation(**TOMBE), Citation(**RELEVE_LIE)], _arbre())
    assert (r["statut"], r["points"], r["sources_independantes"]) == ("hypothese", 1.0, 1)
    # non rattaché à la tombe (_ORIG absent), le relevé compterait à tort comme une seconde source : d'où la règle
    isole = Citation(**{**RELEVE_LIE, "source": "S4"})
    assert assess_citations([Citation(**TOMBE), isole], _arbre())["sources_independantes"] == 2


@pytest.mark.parametrize("vu", ["original", "image", "transcription", "index"])
def test_une_tombe_ne_vaut_jamais_deux_points(vu):
    # classification documentée (dérivée, information secondaire) : poids 1 quelle que soit la façon de la voir
    r = assess_citations([Citation(**{**TOMBE, "consultation": vu})], _arbre())
    assert r["points"] == 1.0 and r["statut"] == "hypothese"
    assert assess_citations([Citation(**{**TOMBE, "consultation": vu})], _arbre(), strict=True)["statut"] == "hypothese"


def test_l_acte_de_deces_et_la_tombe_confirment():
    r = assess_citations([Citation(**ACTE), Citation(**TOMBE), Citation(**RELEVE_LIE)], _arbre())
    assert (r["statut"], r["points"], r["sources_independantes"]) == ("confirme", 3.0, 2)
    assert assess_citations([Citation(**ACTE)], _arbre())["statut"] == "probable"  # l'acte seul reste devant la tombe


# ---------------------------------------------------------------- pièces : photo de tombe (docs/pieces.md)

@pytest.mark.parametrize("nom", [
    "pierre tombale FAURE.jpg", "caveau FAURE Somain.jpg", "FAURE tombeau.jpg", "billiongraves FAURE 2019.jpg",
    "FAURE headstone.jpg", "stèle funéraire FAURE.jpg", "carré militaire FAURE Louis.jpg", "columbarium FAURE.jpg",
    "cimetières FAURE.jpg",
])
def test_detection_d_une_photo_de_tombe(nom):
    info = pieces.detecter(Path(nom))
    assert (info["type"], info["patronyme"]) == ("TOMBE", "FAURE")
    assert pieces.destination(info) == "photographies/Sépultures/FAURE"


def test_piece_nommer_photo_de_tombe_selon_la_convention(app):
    r = server.piece_nommer(["DUPONT Jean", "MARTIN Marie"], "Somain", "Cimetière communal", "TOMBE", "1923-1961",
                            cote="carré 4 allée B n°12")
    assert r["nom"] == "DUPONT Jean + MARTIN Marie -- SOMAIN - Cimetière communal - TOMBE [1923-1961] - carré 4 allée B n°12.jpg"
    assert r["dossier_convention"] == "photographies/Sépultures/DUPONT"
    assert r["lecture"]["type"] == "TOMBE" and "archives" not in r
    # photo venue d'un site : le site est le dépôt, sans identifiant de mémorial inventé
    r = server.piece_nommer(["DUPONT Jean"], "Somain", "Geneanet", "TOMBE", "1923")
    assert r["nom"] == "DUPONT Jean -- SOMAIN - Geneanet - TOMBE [1923].jpg"
    assert r["dossier_convention"] == "photographies/Sépultures/DUPONT"
