"""#430 : citation de presse à sept éléments (ISO 690 et Evidence Explained), mention Gallica, résultats Gallica
de presse_recherche complétés, import manuel d'une URL collée (presse_importer).

Aucun accès réseau : presse_importer est exécuté sous un routeur respx sans route (toute requête échouerait) et
aucune n'est observée. Adresses RetroNews : exemples fictifs, la forme réelle n'ayant pas été relevée sur le site
(aucune requête, robots.txt). Notice SRU avec ``dc:source`` : données fictives au format oai_dc. Noms fictifs."""

from __future__ import annotations

import json
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest
import respx

from genealogiste_mcp import outils, server
from genealogiste_mcp.contexte import import_presse, services
from genealogiste_mcp.contexte.citation import MENTION_GALLICA, champs_manquants, citer
from genealogiste_mcp.contexte.modeles import Reference, ReferenceInvalide
from genealogiste_mcp.contexte.registre import IMPORT_MANUEL

SRU = "https://gallica.bnf.fr/SRU"
CONTENT_SEARCH = "https://gallica.bnf.fr/services/ContentSearch"
ARK = "ark:/12148/bpt6k1234567x"
SOURCE = "Bibliothèque nationale de France, département Droit, économie, politique, JOD-999"
SRU_AVEC_SOURCE = f"""<?xml version="1.0" encoding="UTF-8"?>
<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/">
<srw:version>1.2</srw:version><srw:numberOfRecords>1</srw:numberOfRecords>
<srw:records><srw:record><srw:recordSchema>oai_dc</srw:recordSchema><srw:recordData>
<oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>L'Écho rochelais</dc:title><dc:date>1885-01-10</dc:date><dc:type xml:lang="fre">fascicule</dc:type>
<dc:source>{SOURCE}</dc:source>
<dc:identifier>https://gallica.bnf.fr/{ARK}</dc:identifier>
</oai_dc:dc></srw:recordData></srw:record></srw:records></srw:searchRetrieveResponse>"""
CONTENT = ("<results><item><p_id>PAG_3</p_id><content>la gr&#232;ve des mineurs de "
           "&lt;span class='highlight'&gt;Courri&#232;res&lt;/span&gt; continue</content></item></results>")
RETRONEWS = "https://www.retronews.fr/journal/le-reveil-du-nord/11-mars-1906/123/4567890/3"
AUJOURD_HUI = date.today().isoformat()


def ref(**kw) -> Reference:
    return Reference.from_dict({"service": "GALLICA", "requete": "q", "consulte_le": "2026-12-07",
                                "nature": "primaire", "type_document": "presse", **kw})


COMPLETE = ref(identifiant={"type": "ark", "valeur": "ark:/12148/bpt6k4659837"},
               titre="La catastrophe de Courrières", publication="Le Grand Écho du Nord de la France",
               date="1906-03-12", numero="71", pages="2", vue=4, lu="oui",
               institution="Bibliothèque nationale de France")


# ------------------------------------------------------------------------------------------------ citation

def test_citation_presse_sept_elements_iso690():
    assert citer(COMPLETE) == (
        "La catastrophe de Courrières. Le Grand Écho du Nord de la France. 12 mars 1906, n° 71, p. 2, vue 4. "
        "Bibliothèque nationale de France. [Consulté le 7 décembre 2026]. ark:/12148/bpt6k4659837. "
        "Source gallica.bnf.fr / BnF.")
    assert champs_manquants(COMPLETE) == []


def test_citation_presse_sept_elements_evidence_explained():
    assert citer(COMPLETE, "evidence_explained") == (
        "« La catastrophe de Courrières », Le Grand Écho du Nord de la France, 12 mars 1906, n° 71, p. 2, vue 4 ; "
        "Bibliothèque nationale de France ; ark:/12148/bpt6k4659837 ; Source gallica.bnf.fr / BnF ; "
        "consulté le 7 décembre 2026.")


@pytest.mark.parametrize("style", ["iso690", "evidence_explained"])
def test_element_absent_signale_jamais_complete(style):
    r = ref(identifiant={"type": "ark", "valeur": "ark:/12148/bpt6k4659837"}, consulte_le="", vue=4)
    texte = citer(r, style)
    assert texte.endswith("[Non renseigné : titre du journal, date, page imprimée, titre de l'article, date de "
                          "consultation, institution de conservation.] [Notice seule, non lu.]")
    assert "vue 4" in texte and "p. " not in texte  # la vue n'est jamais prise pour la page imprimée
    assert "s. d." not in texte and "Bibliothèque" not in texte  # aucune valeur de substitution
    assert champs_manquants(r) == ["titre du journal", "date", "page imprimée", "titre de l'article",
                                   "date de consultation", "institution de conservation"]


def test_mention_gallica_seulement_pour_gallica():
    autre = ref(identifiant={"type": "url", "valeur": "https://example.org/journal/1"}, service="example.org",
                publication="Le Réveil", date="1906-03-11", pages="3", titre="Avis", institution="AD fictives")
    assert MENTION_GALLICA in citer(COMPLETE) and MENTION_GALLICA in citer(COMPLETE, "evidence_explained")
    assert MENTION_GALLICA not in citer(autre) and MENTION_GALLICA not in citer(autre, "evidence_explained")
    assert "Disponible à l'adresse : https://example.org/journal/1." in citer(autre)


def test_champs_presse_retrocompatibles():
    ancienne = {"identifiant": {"type": "ark", "valeur": ARK}, "nature": "primaire", "type_document": "presse",
                "publication": "L'Écho rochelais", "date": "1885-01-10", "service": "GALLICA", "requete": "q",
                "consulte_le": "2026-11-23"}  # entrée de registre antérieure à #430 : ni vue ni institution
    r = Reference.from_dict(ancienne)
    assert r.vue is None and r.institution == ""
    assert Reference.from_dict(r.to_dict()) == r
    for vue in (0, -1, True, "3"):
        with pytest.raises(ReferenceInvalide):
            Reference.from_dict({**ancienne, "vue": vue})


# ------------------------------------------------------------------------------- presse_recherche (Gallica)

def test_presse_recherche_remplit_vue_institution_et_mention(app):
    with respx.mock(assert_all_called=False) as router:
        router.get(SRU).respond(200, text=SRU_AVEC_SOURCE)
        router.get(CONTENT_SEARCH).respond(200, text=CONTENT)
        res = server.presse_recherche("grève", lieu="Courrières", periode="1885")
    (r,) = res["resultats"]
    assert r["vue"] == 3 and r["institution"] == SOURCE and r["consulte_le"] == AUJOURD_HUI
    assert r["page_imprimee"] == "" and r["pages"] == ""  # non rendue par le client : jamais déduite de la vue
    assert "10 janvier 1885, vue 3." in r["citation"] and SOURCE in r["citation"]
    assert r["citation"].rstrip().endswith("[Notice seule, non lu.]") and MENTION_GALLICA in r["citation"]
    assert "[Non renseigné : page imprimée, titre de l'article.]" in r["citation"]
    au_registre = app.registre_references.lire(ARK)
    assert au_registre.vue == 3 and au_registre.institution == SOURCE


def test_presse_recherche_lit_page_imprimee_si_le_client_la_rend(app, monkeypatch):
    from genealogiste_mcp.sources import gallica

    def avec_page(ctx, ark, texte):
        return {"resultats": [{"page": 3, "page_imprimee": "2", "extrait": "la grève continue",
                               "url": f"https://gallica.bnf.fr/ark:/12148/{ark}/f3.item", "image": ""}]}

    monkeypatch.setattr(gallica, "search_in_document", avec_page)
    with respx.mock(assert_all_called=False) as router:
        router.get(SRU).respond(200, text=SRU_AVEC_SOURCE)
        res = server.presse_recherche("grève", services="GALLICA")
    (r,) = res["resultats"]
    assert r["page_imprimee"] == "2" and r["pages"] == "2" and r["vue"] == 3
    assert "p. 2, vue 3." in r["citation"]
    assert "[Non renseigné : titre de l'article.]" in r["citation"]


def test_presse_recherche_sans_dc_source_institution_non_renseignee(app):
    from pathlib import Path

    sru = (Path(__file__).parent / "fixtures" / "api" / "gallica_sru.xml").read_text(encoding="utf-8")
    with respx.mock(assert_all_called=False) as router:
        router.get(SRU).respond(200, text=sru)
        router.get(CONTENT_SEARCH).respond(200, text="<results></results>")
        res = server.presse_recherche("grève", services="GALLICA")
    (r,) = res["resultats"]
    assert r["institution"] == "" and "institution de conservation" in r["citation"]
    assert "Bibliothèque nationale" not in r["citation"]  # rien n'est supposé, hors la mention de source
    assert MENTION_GALLICA in r["citation"]


# ---------------------------------------------------------------------------------------- presse_importer

def _sans_reseau():
    """Routeur respx sans route : toute requête HTTP lèverait ; ``calls`` doit rester vide."""
    return respx.mock(assert_all_mocked=True, assert_all_called=False)


def _journal(app, jid: str) -> dict:
    return next(e for e in app.journal.entries() if e["id"] == jid)


def test_import_retronews_reference_citations_registre_journal_sans_requete(app):
    colle = RETRONEWS + "?from=%2Fsearch%23allTerms%3DDupont&index=2#page"
    with _sans_reseau() as router:
        res = server.presse_importer(colle, titre_journal="Le Réveil du Nord", page="3",
                                     titre_article="La catastrophe de Courrières",
                                     extrait="  Les sauveteurs ont remonté douze corps.  ",
                                     institution="Bibliothèque nationale de France")
        assert len(router.calls) == 0
    assert res["requetes_emises"] == 0 and res["service"] == "RETRONEWS" and res["au_registre"] is True
    r = res["reference"]
    assert r["identifiant"] == {"type": "url", "valeur": RETRONEWS}  # ni paramètres ni ancre (termes cherchés)
    assert "Dupont" not in json.dumps(res, ensure_ascii=False)
    assert r["nature"] == "primaire" and r["type_document"] == "presse" and r["lu"] == "oui"
    assert r["date"] == "1906-03-11" and res["champs_deduits_url"] == ["date"] and "date" in res["a_verifier"]
    assert r["requete"] == IMPORT_MANUEL and r["consulte_le"] == AUJOURD_HUI and r["service"] == "RETRONEWS"
    iso = res["citations"]["iso690"]
    assert iso == (f"La catastrophe de Courrières. Le Réveil du Nord. 11 mars 1906, p. 3. Bibliothèque nationale de "
                   f"France. [Consulté le {import_presse.date_fr(AUJOURD_HUI)}]. Disponible à l'adresse : "
                   f"{RETRONEWS}.")
    assert res["citations"]["evidence_explained"].startswith(
        "« La catastrophe de Courrières », Le Réveil du Nord, 11 mars 1906, p. 3 ; Bibliothèque nationale de France ;")
    assert r["citation"] == iso and MENTION_GALLICA not in iso
    assert res["extrait"] == "Les sauveteurs ont remonté douze corps."
    assert res["mention"] == "transcription utilisateur, non vérifiée"
    assert "abonnement" in res["conditions"] and "robots.txt" in res["conditions"] and "CGU" in res["conditions"]
    # indices de l'adresse rendus sans interprétation
    analyse = res["analyse_url"]
    assert analyse["deduit"] == {"date": "1906-03-11"}
    assert analyse["indices"] == {"libelle_adresse": "le-reveil-du-nord", "segments_numeriques": ["123", "4567890", "3"]}
    assert "titre du journal" in analyse["non_deduit"] and "page imprimée" in analyse["non_deduit"]
    # registre : import manuel, sans statut HTTP
    au_registre = app.registre_references.lire(RETRONEWS)
    assert au_registre is not None and au_registre.requete == IMPORT_MANUEL
    (ligne,) = [json.loads(x) for x in app.registre_references.path.read_text(encoding="utf-8").splitlines()]
    assert ligne["origine"] == "import_manuel" and ligne["statut"] is None
    # journal : trace manuelle, comme source_collee
    e = _journal(app, res["journal"])
    assert e["source"] == "retronews" and e["operation"] == "import_presse" and e["statut"] == "manuel"
    assert e["resume"] == "Les sauveteurs ont remonté douze corps." and e["references"] == [RETRONEWS]
    assert e["note"] == "transcription utilisateur, non vérifiée" and e["parametres"]["requetes_emises"] == 0
    # renvoi vers Gallica : lien construit localement, rien d'affirmé
    renvoi = res["renvoi_gallica"]
    q = parse_qs(urlsplit(renvoi["url"]).query)["query"][0]
    assert urlsplit(renvoi["url"]).hostname == "gallica.bnf.fr" and renvoi["forme"] == "recherche"
    assert 'dc.title all "Le Réveil du Nord"' in q and 'gallicapublication_date>="1906"' in q
    assert "non vérifié" in renvoi["consigne"] and "11 mars 1906" in renvoi["a_saisir"]


def test_import_retronews_url_seule_rien_devine(app):
    with _sans_reseau() as router:
        res = server.presse_importer(RETRONEWS)
        assert len(router.calls) == 0
    r = res["reference"]
    assert r["publication"] == "" and r["pages"] == "" and r["titre"] == "" and r["vue"] is None
    assert r["lu"] == "notice_seule" and "mention" not in res and "extrait" not in res
    for style in ("iso690", "evidence_explained"):
        c = res["citations"][style]
        assert "[Non renseigné : titre du journal, page imprimée, titre de l'article, institution de conservation.]" in c
        assert "reveil" not in c.replace(RETRONEWS, "").lower()  # le libellé d'adresse n'est pas un titre
        assert "p. 3" not in c and "vue" not in c  # un segment numérique n'est ni une page ni une vue
    assert res["renvoi_gallica"]["forme"] == "accueil" and "titre du journal" in res["renvoi_gallica"]["a_saisir"]
    assert _journal(app, res["journal"])["note"] == "référence seule, sans extrait"


def test_import_retronews_adresse_sans_date_lisible(app):
    with _sans_reseau():
        res = server.presse_importer("https://www.retronews.fr/ark:/12148/cb00000000x/notice", personne="I1")
    assert res["reference"]["date"] == "" and res["champs_deduits_url"] == [] and "a_verifier" not in res
    assert res["analyse_url"]["indices"] == {"ark": "ark:/12148/cb00000000x/notice"}
    assert res["reference"]["identifiant"]["type"] == "url"  # ARK de notice du titre : indice, pas le fascicule
    assert "date" in res["analyse_url"]["non_deduit"] and "avertissement_vivants" in res  # date inconnue
    assert _journal(app, res["journal"])["personne"] == "I1"


def test_date_utilisateur_prime_sur_l_adresse(app):
    with _sans_reseau():
        res = server.presse_importer(RETRONEWS, date="12 mars 1906", titre_journal="Le Réveil du Nord")
    assert res["reference"]["date"] == "1906-03-12" and res["champs_deduits_url"] == []
    assert "avertissement_vivants" not in res


def test_import_gallica_ark_et_vue_lus_dans_l_adresse(app):
    url = "https://gallica.bnf.fr/ark:/12148/bpt6k4659837/f2.item.r=Courri%C3%A8res.zoom"
    with _sans_reseau() as router:
        res = server.presse_importer(url, titre_journal="Le Grand Écho du Nord de la France", date="1906-03-12",
                                     page="2", titre_article="La catastrophe")
        assert len(router.calls) == 0
    r = res["reference"]
    assert r["identifiant"] == {"type": "ark", "valeur": "ark:/12148/bpt6k4659837"} and r["vue"] == 2
    assert res["url"] == "https://gallica.bnf.fr/ark:/12148/bpt6k4659837/f2" and res["service"] == "GALLICA"
    assert res["champs_deduits_url"] == ["vue"] and "renvoi_gallica" not in res
    assert "p. 2, vue 2." in res["citations"]["iso690"]
    for style in ("iso690", "evidence_explained"):
        assert MENTION_GALLICA in res["citations"][style]
        assert "[Non renseigné : institution de conservation.]" in res["citations"][style]
    assert "non commerciale" in res["conditions"] and "licence" in res["conditions"]
    assert app.registre_references.est_consultee("ark:/12148/bpt6k4659837")


def test_import_autre_site_url_citee_telle_quelle(app):
    url = "https://presse.example.org/vue?id=42"
    with _sans_reseau():
        res = server.presse_importer(url, titre_journal="Le Courrier", date="1950", page="p. 4", extrait="Avis.")
    assert res["service"] == "AUTRE" and res["reference"]["service"] == "presse.example.org"
    assert res["reference"]["identifiant"] == {"type": "url", "valeur": url} and res["reference"]["annee"] == 1950
    assert "avertissement_vivants" in res and "droit-communicabilite" in res["avertissement_vivants"]
    assert _journal(app, res["journal"])["source"] == "presse.example.org"


@pytest.mark.parametrize("kwargs, motif", [
    ({"url": "le réveil du nord"}, "adresse http(s)"),
    ({"url": "ftp://www.retronews.fr/journal/x"}, "adresse http(s)"),
    ({"url": "https://www.retronews.fr/search?page=1&q=abc"}, "recherche"),
    ({"url": "https://www.retronews.fr/"}, "accueil"),
    ({"url": "https://gallica.bnf.fr/services/engine/search/sru?query=x"}, "sans ARK"),
    ({"url": RETRONEWS, "date": "mars 06"}, "date="),
    ({"url": RETRONEWS, "date": "1906-02-30"}, "date="),
    ({"url": RETRONEWS, "vue": -1}, "vue="),
])
def test_import_refuse_sans_rien_ecrire(app, kwargs, motif):
    with _sans_reseau() as router:
        res = server.presse_importer(**kwargs)
        assert len(router.calls) == 0
    assert motif in res["erreur"] and res["requetes_emises"] == 0
    assert app.registre_references.lister() == [] and list(app.journal.entries()) == []


def test_registre_import_manuel_exige_la_marque(app):
    r = ref(identifiant={"type": "url", "valeur": RETRONEWS}, service="RETRONEWS", requete="https://www.retronews.fr/")
    with pytest.raises(ReferenceInvalide, match="import manuel"):
        app.registre_references.enregistrer_import_manuel(r)
    assert app.registre_references.lister() == []


def test_lire_date():
    assert import_presse.lire_date("1er-aout-1914") == ("1914-08-01", 1914)
    assert import_presse.lire_date("3 Février 1899") == ("1899-02-03", 1899)
    assert import_presse.lire_date("11/03/1906") == ("1906-03-11", 1906)
    assert import_presse.lire_date("1906") == ("", 1906)
    for illisible in ("", "31-fevrier-1906", "11-brumaire-1906", "hier"):
        assert import_presse.lire_date(illisible) == ("", None)


# ------------------------------------------------------------------------------------- catalogue, référentiel

def test_import_soumis_a_l_accord_de_l_utilisateur():
    """L'import manuel rend une référence « consultée » sans réponse HTTP : classe écriture, accord à chaque appel
    (hook « ask »), refus quand l'écriture est interdite, deny dans le profil de campagne."""
    assert outils.OUTILS["presse_importer"] == (outils.ECRITURE, outils.ECRITURE)
    assert outils.decision("presse_importer") == "ask" and "presse_importer" not in outils.CONDITIONS
    from pathlib import Path

    fichier = json.loads((Path(__file__).parents[2] / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    assert fichier == outils.hooks_json()  # hooks.json régénéré (make hooks)
    concernes = [h for h in fichier["hooks"]["PreToolUse"] if "presse_importer" in h["matcher"]]
    assert len(concernes) == 1  # un seul hook le couvre : celui de la classe écriture
    commande = concernes[0]["hooks"][0]["command"]
    assert '"permissionDecision": "ask"' in commande and "allow" not in commande
    assert commande.startswith("printf")  # sans condition : accord demandé à chaque appel
    permissions = outils.profil_sans_surveillance()["permissions"]
    assert any(x.endswith("presse_importer") for x in permissions["deny"])
    assert not any(x.endswith("presse_importer") for x in permissions["allow"])


def test_import_refuse_quand_l_ecriture_est_interdite(app):
    app.config.ecriture = "interdite"
    with _sans_reseau():
        res = server.presse_importer(RETRONEWS, titre_journal="Le Réveil du Nord")
    assert "erreur" in res and app.registre_references.lister() == [] and list(app.journal.entries()) == []


def test_catalogue_import_sans_reseau_et_retronews_reste_lien_seulement():
    assert outils.OUTILS["presse_importer"][0] != outils.RESEAU
    assert "presse_importer" not in outils.BUDGET_ENQUETE and "presse_importer" not in outils.GARDE_VIVANTS
    s = services.par_code("RETRONEWS")
    assert s["mode"] == "lien_seulement" and s["url_api"] == "" and "2026-12-07" in s["notes"]
    assert "ClaudeBot" in s["notes"] and "presse_importer" in s["notes"]
    assert not services.url_autorisee("RETRONEWS", RETRONEWS)


def test_module_d_import_sans_client_http():
    """Garantie structurelle : le module d'import ne reçoit ni n'importe aucun client HTTP."""
    import inspect

    source = inspect.getsource(import_presse)
    assert "HttpClient" not in source and "httpx" not in source and "SourceContext" not in source
    assert "ctx" not in inspect.signature(import_presse.importer).parameters
