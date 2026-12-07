"""#430 : notice Gallica d'après des **réponses réelles** de l'entrepôt OAI-PMH de la BnF, et repli de
``gallica_notice`` sur cet entrepôt quand ``services/OAIRecord`` est bloqué ou injoignable.

Réponses de ``tests/fixtures/gallica-oai/`` : enregistrées le 2026-12-07 sur ``http://oai.bnf.fr/oai2/OAIHandler``
(``GetRecord``, ``oai_dc``), corps conservés tels quels ; le ``MANIFESTE.json`` donne pour chacune l'URL, la date,
le code HTTP et la mention « réponse réelle ». Elles ne sont pas rangées dans ``fixtures/gallica/`` (réponses de
``gallica.bnf.fr``, « forme documentée », rejouées par ``make capture-gallica``) ni dans
``fixtures/contexte/reponses/GALLICA/`` (URL https exigées ; une réponse 2xx y lèverait l'exception du SRU, qui
reste sans réponse réelle). Aucun accès réseau ici."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import httpx
import pytest
import respx

from genealogiste_mcp import server
from genealogiste_mcp.politique_acces import SERVICES
from genealogiste_mcp.sources import gallica

RACINE = Path(__file__).resolve().parents[2]
FIX = Path(__file__).parent / "fixtures"
OAI_FIX = FIX / "gallica-oai"
OAIRECORD = "https://gallica.bnf.fr/services/OAIRecord"
OAI_PMH = "http://oai.bnf.fr/oai2/OAIHandler"
SRU = "https://gallica.bnf.fr/SRU"
CONTENT_SEARCH = "https://gallica.bnf.fr/services/ContentSearch"
PRESSE = "bpt6k9417751z"  # fascicule de presse, bibliothèque partenaire
MONOGRAPHIE = "bpt6k5619759j"


def _fix(ark: str) -> str:
    return (OAI_FIX / f"getrecord-{ark}.xml").read_text(encoding="utf-8")


def _manifeste() -> dict:
    return json.loads((OAI_FIX / "MANIFESTE.json").read_text(encoding="utf-8"))


def _cloudflare() -> httpx.Response:
    page = (FIX / "contexte" / "reponses" / "GALLICA" / "sru-403-cloudflare.html").read_text(encoding="utf-8")
    return httpx.Response(403, text=page, headers={"content-type": "text/html; charset=UTF-8"})


def _journal(app, jid: str) -> dict:
    return next(e for e in app.journal.entries() if e["id"] == jid)


def _notice(ark: str) -> dict:
    rec, _ = gallica._lire_oai_pmh(_fix(ark), ark)
    return rec


# ---------------------------------------------------------------- manifeste des réponses réelles

def test_manifeste_reponses_reelles_datees():
    m = _manifeste()
    assert m["service"] == "GALLICA-OAI" and "réponses réelles" in m["etat"]
    assert m["documentation"].startswith("https://www.bnf.fr/")
    assert {e["fichier"] for e in m["reponses"]} == {p.name for p in OAI_FIX.iterdir()} - {"MANIFESTE.json"}
    for e in m["reponses"]:
        assert e["url"].startswith(f"{OAI_PMH}?verb=GetRecord&metadataPrefix=oai_dc&identifier=oai:bnf.fr:gallica/")
        assert e["methode"] == "GET" and e["statut"] == 200 and e["type"].startswith("text/xml")
        assert re.fullmatch(r"2026-12-07T\d{2}:\d{2}:\d{2}Z", e["date"]), e["date"]
        assert e["resultat"].startswith("réponse réelle") and e["reduction"] == "aucune"
        assert "Genealogiste/" in e["client"] and "mozilla" not in e["client"].lower()
        contenu = (OAI_FIX / e["fichier"]).read_bytes()
        assert e["empreinte"] == "sha256:" + hashlib.sha256(contenu).hexdigest(), e["fichier"]
        assert len(contenu) == e["octets_origine"]
        # la réponse est bien celle de l'URL : l'entrepôt répète l'identifiant demandé
        assert e["url"].rsplit("identifier=", 1)[1] in contenu.decode("utf-8")


# ---------------------------------------------------------------- analyseur sur les formes réelles

def test_fascicule_de_presse_reel():
    n = _notice(PRESSE)
    assert n["id_externe"] == PRESSE and n["titre"].startswith("Kriegszeitung der 1. Armee")
    assert n["date"] == "1918-03-20"
    # numéro lu dans dc:description « 1918/03/20 (N142). »
    assert n["numero"] == "142" and n["numerotation"] == "1918/03/20 (N142)."
    # « [s.n.] » laissé tel quel, sans lieu d'édition inventé
    assert n["editeur"] == "[s.n.]" and n["lieu_edition"] is None
    # institution partenaire et cote, telles quelles : jamais « BnF »
    assert n["conservation"] == "Bibliothèque nationale et universitaire de Strasbourg, D12107"
    # périodique : relation « …/cb…/date », sans « Notice d'ensemble »
    assert n["ark_periodique"] == "ark:/12148/cb43614725c/date" and n["notice_ensemble"] is None
    assert n["notices_catalogue"] == ["ark:/12148/cb43614725c"]  # sans doublon
    assert n["nb_vues"] == 674 and n["langue"] == "ger" and "domaine public" in n["droits"]
    assert n["typedoc"] == "periodiques:fascicules" and "gallica:corpus:BNUStr009" in n["ensembles"]
    assert n["url"] == f"https://gallica.bnf.fr/ark:/12148/{PRESSE}" and n["date_notice"] == "2024-01-03"
    assert n["mention_source"] == "Source gallica.bnf.fr / BnF"
    # un dc:description vide de la réponse réelle n'apparaît pas
    assert " ;  ; " not in n["description"] and not n["description"].endswith(" ; ")
    # ce que l'OAI-PMH ne donne pas reste inconnu
    assert n["qualite_ocr"] is None and n["mode_indexation"] is None and n["ocr_indexe"] is None
    assert n["provenance"] is None


def test_monographie_reelle_notice_d_ensemble_n_est_pas_un_periodique():
    n = _notice(MONOGRAPHIE)
    assert n["editeur"] == "Garnier frères (Paris)" and n["lieu_edition"] == "Paris" and n["date"] == "1867"
    assert n["conservation"] == "Bibliothèque nationale de France, département Littérature et art, YF-3270"
    # « Notice d'ensemble » : l'ensemble des volumes de la publication, rendu à part
    assert n["notice_ensemble"] == "ark:/12148/cb401421367" and n["ark_periodique"] is None
    assert n["notices_catalogue"] == ["ark:/12148/cb401421367"]
    assert n["numero"] is None and n["numerotation"] == "" and n["nb_vues"] is None
    assert n["typedoc"] == "monographies"


def test_fascicules_reels_numero_jamais_devine():
    almanach = _notice("bpt6k9134816r")  # « 1811 (A1812). » : une année, pas de numéro
    assert almanach["numero"] is None and almanach["numerotation"] == "1811 (A1812)."
    assert almanach["lieu_edition"] == "A Niort"  # tel que la notice l'écrit
    assert almanach["conservation"] == "Médiathèque Jacques-Chirac, Troyes Champagne Métropole"
    assert almanach["ark_periodique"] == "ark:/12148/cb32689977k/date"
    bulletin = _notice("bpt6k97328652")  # « 1922/01/01 (A2,N13)-1922/01/31. »
    assert bulletin["numero"] == "13" and bulletin["date"] == "1922-01-01"
    assert bulletin["editeur"] == "[s.n.] (Paris)" and bulletin["lieu_edition"] == "Paris"
    assert bulletin["conservation"] == "CIRAD, 2016-120610"


@pytest.mark.parametrize("descriptions,numero", [
    (["20 mars 1918", "1918/03/20 (N142)."], "142"),
    (["1922/01/01 (A2,N13)-1922/01/31."], "13"),
    (["1906/03/11 (A27,N9902)."], "9902"),
    (["1811 (A1812)."], None),  # année de l'almanach, pas un numéro
    (["20 mars 1918"], None),
    (["1918/03/20."], None),  # date seule : le numéro n'est pas déduit
    (["Numéro 142 du journal", "Appartient à l’ensemble documentaire : BNUStr009"], None),  # autre forme : rien
    ([], None),
])
def test_numero_fascicule(descriptions, numero):
    assert gallica.numero_fascicule(descriptions)[0] == numero


def test_lecture_commune_aux_deux_sources():
    """Le Dublin Core est lu par la même fonction pour OAIRecord (forme documentée) et pour l'OAI-PMH (réel)."""
    doc = gallica._lire_oairecord((FIX / "gallica" / "oairecord-bpt6k5738219s.xml").read_text(encoding="utf-8"),
                                  "bpt6k5738219s")
    reel = _notice(MONOGRAPHIE)
    assert set(reel) - set(doc) == {"date_notice"} and set(doc) <= set(reel)
    assert doc["numero"] is None and doc["notice_ensemble"] is None and doc["ensembles"]


def test_notice_d_ensemble_garde_son_sens_hors_monographie():
    # Forme documentée par l'API Document (données fictives) : fascicule dont la notice renvoie à une « Notice
    # d'ensemble ». La relation « …/date » réelle l'emporte quand les deux sont présentes.
    dc = ('<oai_dc:dc xmlns:dc="http://purl.org/dc/elements/1.1/" '
          'xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/">{}</oai_dc:dc>')
    ensemble = "<dc:relation>Notice d'ensemble : http://catalogue.bnf.fr/ark:/12148/cb32798952c</dc:relation>"
    date = "<dc:relation>https://gallica.bnf.fr/ark:/12148/cb43614725c/date</dc:relation>"

    def lire(contenu: str) -> dict:
        return gallica._notice_dc(gallica.ET.fromstring(dc.format(contenu)), "bpt6k1234567x", [])

    assert lire(ensemble)["ark_periodique"] == "ark:/12148/cb32798952c/date"
    assert lire(ensemble + date)["ark_periodique"] == "ark:/12148/cb43614725c/date"
    assert lire("<dc:relation>https://gallica.bnf.fr/ark:/12148/bpt6k1234567x/date</dc:relation>"
                )["ark_periodique"] is None  # pas une notice de titre (cb…)


# ---------------------------------------------------------------- repli de gallica_notice

def test_repli_oai_pmh_quand_oairecord_est_bloque(app):
    with respx.mock(assert_all_called=False) as router:
        oairecord = router.get(OAIRECORD).mock(return_value=_cloudflare())
        oai = router.get(OAI_PMH).respond(200, text=_fix(PRESSE))
        r = server.gallica_notice(f"https://gallica.bnf.fr/ark:/12148/{PRESSE}/f3.item")
        second = server.gallica_notice(PRESSE)
    assert oairecord.call_count == 1  # aucun contournement : le coupe-circuit répond ensuite pour gallica.bnf.fr
    assert oai.call_count == 1 and second["depuis_cache"] is True
    requete = oai.calls[0].request
    assert requete.url.scheme == "http" and requete.url.host == "oai.bnf.fr"
    assert dict(requete.url.params) == {"verb": "GetRecord", "metadataPrefix": "oai_dc",
                                        "identifier": f"oai:bnf.fr:gallica/ark:/12148/{PRESSE}"}
    ua = requete.headers["user-agent"].lower()
    assert not any(m in ua for m in ("mozilla", "chrome", "safari", "firefox"))
    for res in (r, second):
        assert res["service"] == "oai-pmh" and res["entrepot"] == OAI_PMH and "erreur" not in res
        assert res["champs_indisponibles"] == ["qualite_ocr", "mode_indexation", "ocr_indexe", "provenance"]
        assert res["date_reponse"] == "2026-12-07T20:59:53Z"
        (n,) = res["resultats"]
        assert n["numero"] == "142" and n["conservation"].startswith("Bibliothèque nationale et universitaire")
        assert n["qualite_ocr"] is None and n["mode_indexation"] is None
        # les deux requêtes sont au journal : l'échec du premier service, puis le repli
        repli = res["repli"]
        assert repli["de"] == "oairecord" and repli["statut_oairecord"] == "bloque_antirobot" and repli["motif"]
        premier = _journal(app, repli["journal_oairecord"])
        assert premier["operation"] == "oairecord" and premier["statut"] == "bloque_antirobot"
        e = _journal(app, res["journal"])
        assert e["operation"] == "oai-pmh" and e["statut"] == "positif" and e["source"] == "gallica"
    operations = [e["operation"] for e in app.journal.entries(source="gallica")]
    assert sorted(operations) == ["oai-pmh", "oai-pmh", "oairecord", "oairecord"]


def test_repli_oai_pmh_sur_erreur_reseau(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(OAIRECORD).mock(side_effect=httpx.ConnectError("connexion refusée"))
        oai = router.get(OAI_PMH).respond(200, text=_fix(MONOGRAPHIE))
        r = server.gallica_notice(MONOGRAPHIE)
    assert oai.call_count == 1 and r["service"] == "oai-pmh" and r["repli"]["statut_oairecord"] == "erreur"
    assert r["resultats"][0]["lieu_edition"] == "Paris"
    assert _journal(app, r["repli"]["journal_oairecord"])["statut"] == "erreur"


def test_oairecord_qui_repond_n_appelle_pas_l_entrepot(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(OAIRECORD).respond(200, text=(FIX / "gallica" / "oairecord-bpt6k5738219s.xml").read_text("utf-8"))
        oai = router.get(OAI_PMH).respond(200, text=_fix(MONOGRAPHIE))
        r = server.gallica_notice("bpt6k5738219s")
    assert not oai.called and r["service"] == "oairecord" and "repli" not in r
    assert r["resultats"][0]["qualite_ocr"] == 92.57


@pytest.mark.parametrize("statut", [400, 404])
def test_reponse_du_service_sans_repli(app, statut):
    """OAIRecord a répondu (document non indexé, requête refusée) : ce n'est pas un problème d'accès."""
    with respx.mock(assert_all_called=False) as router:
        router.get(OAIRECORD).respond(statut, text="introuvable")
        oai = router.get(OAI_PMH).respond(200, text=_fix(PRESSE))
        r = server.gallica_notice(PRESSE)
    assert "erreur" in r and not oai.called and "repli" not in r


def test_repli_notice_inconnue_de_l_entrepot_recherche_negative(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(OAIRECORD).mock(return_value=_cloudflare())
        router.get(OAI_PMH).respond(200, text=_fix("inconnu"))
        r = server.gallica_notice("bpt6k0000000x")
    assert r["resultats"] == [] and r["recherche_negative"] and r["service"] == "oai-pmh"
    assert r["erreur_oai"]["code"] == "idDoesNotExist" and r["repli"]["statut_oairecord"] == "bloque_antirobot"
    assert _journal(app, r["journal"])["statut"] == "negatif"


def test_les_deux_services_en_echec_le_blocage_est_rendu_tel_quel(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(OAIRECORD).mock(return_value=_cloudflare())
        oai = router.get(OAI_PMH).respond(404, text="introuvable")
        r = server.gallica_notice(PRESSE)
    assert oai.call_count == 1 and "resultats" not in r
    assert r["statut"] == "bloque_antirobot" and r["protection"] == "Cloudflare"
    assert r["suite"]["relancer"] is False and r["tache_manuelle"]["statut"] == "a_faire"
    assert r["repli"]["service"] == "oai-pmh" and r["repli"]["statut"] == "erreur" and r["repli"]["motif"]
    assert _journal(app, r["journal"])["statut"] == "bloque_antirobot"
    assert _journal(app, r["repli"]["journal"])["operation"] == "oai-pmh"


def test_reponse_oai_inattendue_est_une_erreur(app):
    autre = ('<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><error code="badArgument">argument</error>'
             "</OAI-PMH>")
    for corps in ("<html><body>maintenance</body></html>", autre):
        with pytest.raises(ValueError):
            gallica._lire_oai_pmh(corps, PRESSE)


def test_ark_invalide_aucune_requete(app):
    with respx.mock(assert_all_called=False) as router:
        route = router.route().respond(200, text=_fix(PRESSE))
        r = server.gallica_notice("pas un ark")
    assert "erreur" in r and r["journal"] and not route.called


# ---------------------------------------------------------------- hôte déclaré

def test_hote_de_l_entrepot_declare_avec_une_limite_prudente(app):
    hote = httpx.URL(gallica.OAI_PMH).host
    assert hote == "oai.bnf.fr" and hote in SERVICES
    e = SERVICES[hote]
    assert e.intervalle >= 1.0 and e.reference.startswith("https://www.bnf.fr/") and e.releve_le == "2026-12-07"
    assert app.http.intervalle(hote) >= 1.0


# ---------------------------------------------------------------- presse_recherche : institution et numéro

def test_presse_recherche_cite_l_institution_et_le_numero_de_la_notice(app):
    # Enveloppe SRU au format du client (fixture api/gallica_sru.xml) autour du Dublin Core réel du fascicule.
    dc = re.search(r"<oai_dc:dc.*</oai_dc:dc>", _fix(PRESSE), re.S).group(0)
    sru = ('<?xml version="1.0" encoding="UTF-8"?><srw:searchRetrieveResponse '
           'xmlns:srw="http://www.loc.gov/zing/srw/"><srw:version>1.2</srw:version>'
           "<srw:numberOfRecords>1</srw:numberOfRecords><srw:records><srw:record><srw:recordData>"
           f"{dc}</srw:recordData></srw:record></srw:records></srw:searchRetrieveResponse>")
    with respx.mock(assert_all_called=False) as router:
        router.get(SRU).respond(200, text=sru)
        router.get(CONTENT_SEARCH).respond(200, text="<results></results>")
        res = server.presse_recherche("Kriegszeitung", periode="1918", services="GALLICA")
    (r,) = res["resultats"]
    assert r["numero"] == "142" and r["date"] == "1918-03-20"
    assert r["institution"] == "Bibliothèque nationale et universitaire de Strasbourg, D12107"
    assert "n° 142" in r["citation"] and "Bibliothèque nationale et universitaire de Strasbourg" in r["citation"]


# ---------------------------------------------------------------- documentation

def test_documentation_dit_la_source_et_le_http_en_clair():
    doc = (RACINE / "docs" / "presse-ancienne.md").read_text(encoding="utf-8")
    assert "non utilisé par le plugin" not in doc.split("OAI-PMH (OAI-NUM)", 1)[1].split("\n", 1)[0]
    section = doc.split("### Repli OAI-PMH de gallica_notice", 1)[1].split("\n### ", 1)[0]
    for attendu in (gallica.OAI_PMH, "moissonnage", "HTTP en clair", "contournement", "`oairecord`", "`oai-pmh`",
                    "nqamoyen", "2026-12-07"):
        assert attendu in section, attendu
    securite = (RACINE / "docs" / "securite.md").read_text(encoding="utf-8")
    assert "`oai.bnf.fr`" in securite and "HTTP en clair" in securite
