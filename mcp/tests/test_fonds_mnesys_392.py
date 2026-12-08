"""Fonds dédiés des services Mnesys autres qu'AD59, relevé du 7 décembre 2026 (#392) : hypothèques d'AD91,
cadastre napoléonien d'AD51, matricules d'AD37 et d'AD80 ; état consigné des fonds non ouverts
(``mnesys_fonds.json``) ; veille des formulaires déclarés (``veille_mnesys``).

Fixtures ``ad91-hypotheques-*``, ``ad51-cadastre-*``, ``ad37-matricules-*``, ``ad80-matricules-*`` : pages
publiques réelles, réduites des scripts, styles et pieds de page (lecture identique contrôlée au relevé). Aucun
réseau : respx, DNS simulé."""

import json
import runpy
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import respx

from genealogiste_mcp import archives, capacites_archives, mnesys_fonds, server
from genealogiste_mcp.sources import mnesys, registres, veille_mnesys

ROOT = Path(__file__).resolve().parents[2]
RELEVE = "2026-12-07"
ESSONNE = "https://archives.essonne.fr"
HYP91 = {"indicateur": "76d35c11-33df-4b60-bfa6-3528d7858e48", "tables": "86093cfa-d254-4991-8a9c-71065195842a",
         "repertoires": "13777902-4747-4b46-be16-a508c6e4000e"}
FONDS_MNESYS = ("AD14", "AD19", "AD25", "AD27", "AD37", "AD39", "AD51", "AD55", "AD58", "AD69", "AD73", "AD80",
                "AD90", "AD91", "AD972")


def _params(route, i: int = -1) -> dict:
    return parse_qs(urlsplit(str(route.calls[i].request.url)).query)


def _hyp91(fixtures, categories=("indicateur", "tables", "repertoires")):
    """Formulaires et pages de résultats réels d'AD91 : une route de résultats par formulaire (formUuid)."""
    routes = {}
    for cat in categories:
        respx.get(f"{ESSONNE}/search/form/{HYP91[cat]}").respond(
            200, text=(fixtures / f"ad91-hypotheques-formulaire-{cat}.html").read_text())
        routes[cat] = respx.get(f"{ESSONNE}/search/results", params={"formUuid": HYP91[cat]}).respond(
            200, text=(fixtures / f"ad91-hypotheques-{cat}-etampes.html").read_text())
    return routes


# ---------------------------------------------------------------------------- référentiel

def test_referentiel_declare_les_fonds_releves():
    rr = {c: archives.by_code(c)["recherche_registres"] for c in ("AD37", "AD51", "AD80", "AD91")}
    assert {k: rr["AD91"]["formulaires"][f"hypotheques_{k}"] for k in HYP91} == HYP91
    assert all(rr["AD91"]["releves"][f"hypotheques_{k}"] == RELEVE for k in HYP91)
    assert rr["AD51"]["formulaires"]["cadastre"] == "f3530583-c23e-4b18-9497-6fd477446b28"
    assert rr["AD37"]["formulaires"]["matricules"] == "c1e3ff9e-0e88-4855-90f2-e744749ef1eb"
    assert rr["AD80"]["formulaires"]["matricules"] == "41bd9a7a-0c7d-4ace-896b-0994849154df"
    assert rr["AD51"]["releves"]["cadastre"] == rr["AD37"]["releves"]["matricules"] == RELEVE
    assert rr["AD80"]["releves"]["matricules"] == RELEVE
    # services qui déclarent les hypothèques : AD91 seul au relevé
    assert [s["code"] for s in archives.services() if s.get("recherche_registres") and registres.hyp_mnesys(s)] == [
        "AD91"]
    assert archives.validate() == []


def test_hypotheques_se_declarent_ensemble(monkeypatch):
    reels = archives.services()
    svc = archives.by_code("AD58")
    rr = svc["recherche_registres"]
    faux = {**svc, "recherche_registres": {**rr, "formulaires": {**rr["formulaires"],
                                                                  "hypotheques_tables": HYP91["tables"]}}}
    monkeypatch.setattr(archives, "services", lambda: tuple(faux if s["code"] == "AD58" else s for s in reels))
    assert any("se déclarent ensemble" in e for e in archives.validate())


# ---------------------------------------------------------------------------- état des fonds non ouverts

def test_chaque_fonds_de_chaque_service_mnesys_a_un_etat_date():
    """Tableau d'avancement exhaustif : aucun fonds « inconnu » pour les services Mnesys hors AD59."""
    assert mnesys_fonds.valider(archives.services()) == []
    for code in FONDS_MNESYS:
        for fonds in mnesys_fonds.FONDS:
            e = mnesys_fonds.etat(archives.by_code(code), fonds)
            assert e["etat"] in ("ouvert", *mnesys_fonds.STATUTS), (code, fonds, e)
            assert e["releve_le"], (code, fonds)
    lignes = mnesys_fonds.tableau(archives.services())
    assert [ligne.split(" | ")[0][2:] for ligne in lignes[2:]] == list(FONDS_MNESYS)
    assert not any("inconnu" in ligne for ligne in lignes)


def test_etats_consignes_et_ouverts():
    e = mnesys_fonds.etat
    assert e(archives.by_code("AD91"), "hypotheques") == {"etat": "ouvert", "releve_le": RELEVE}
    assert e(archives.by_code("AD14"), "matricules")["etat"] == "nominatif"  # décision du 28 novembre 2026
    assert e(archives.by_code("AD51"), "matricules")["etat"] == "nominatif"
    assert e(archives.by_code("AD27"), "hypotheques")["etat"] == "non_etabli"
    assert "Visuel non disponible" in e(archives.by_code("AD27"), "hypotheques")["motif"]
    assert {e(archives.by_code("AD73"), f)["etat"] for f in mnesys_fonds.FONDS} == {"bloque"}
    assert all(e(archives.by_code(c), "fiches_deces")["etat"] != "ouvert" for c in FONDS_MNESYS)


def test_etat_contradictoire_refuse(monkeypatch):
    data = json.loads(json.dumps(mnesys_fonds.referentiel()))
    data["non_ouverts"]["AD91"]["hypotheques"] = {"statut": "absent", "releve_le": RELEVE, "motif": "x" * 20}
    data["non_ouverts"]["AD99"] = {"cadastre": {"statut": "absent", "releve_le": RELEVE, "motif": "x" * 20}}
    data["non_ouverts"]["AD58"]["fiches_deces"]["statut"] = "ferme"
    monkeypatch.setattr(mnesys_fonds, "referentiel", lambda: data)
    errs = mnesys_fonds.valider(archives.services())
    assert any("AD91.hypotheques" in x and "déclaré" in x for x in errs)
    assert any("AD99" in x for x in errs) and any("AD58.fiches_deces : statut" in x for x in errs)


@respx.mock
def test_refus_cite_l_etat_consigne_sans_requete(app):
    r = server.archives_registres("AD27", "Évreux", 1850, "HYP")
    assert "disponible pour AD59 et les services Mnesys qui le déclarent (AD91)" in r["erreur"]
    assert "(non_etabli)" in r["erreur"] and "Visuel non disponible" in r["erreur"]
    r = server.archives_registres("AD51", "Reims", 1890, "RM")
    assert "Aucun formulaire « matricules » relevé pour AD51" in r["erreur"] and "(nominatif)" in r["erreur"]
    r = server.archives_registres("AD91", "Étampes", 1970, "FD")
    assert "disponible pour AD59 seulement" in r["erreur"] and "(absent)" in r["erreur"]
    assert "https://archives.essonne.fr/page/par-thematique" in r["erreur"]
    r = server.archives_registres("AD37", "Tours", 1850, "CAD")
    assert "Aucun formulaire « cadastre »" in r["erreur"] and "(absent)" in r["erreur"]
    assert len(respx.calls) == 0


# ---------------------------------------------------------------------------- hypothèques d'AD91

@pytest.mark.parametrize("titre,texte,debut,fin", [
    ("Volume 2 : Caldero à Deslandes.", "Caldero à Deslandes", "CALDERO", "DESLANDES"),
    ("Volume 1: Abbaret à Berruée.", "Abbaret à Berruée", "ABBARET", "BERRUEE"),
    ("Volume 2 : Jeanneau à Zyskind-Wolberg.", "Jeanneau à Zyskind-Wolberg", "JEANNEAU", "ZYSKINDWOLBERG"),
    ("Volume 20 : Nouveaux noms de A à Z.", "Nouveaux noms de A à Z", None, None),
])
def test_titre_de_volume_et_plage(titre, texte, debut, fin):
    lu = registres.titre_volume_hypotheques(titre)
    assert lu["bureau_titre"] is None and lu["periode_titre"] is None
    assert lu["plage_alphabetique"] == {"texte": texte, "debut": debut, "fin": fin}


@pytest.mark.parametrize("titre", ["Volume 1.", "", "Sans deux-points"])
def test_titre_sans_plage(titre):
    assert registres.titre_volume_hypotheques(titre)["plage_alphabetique"] is None


@respx.mock
def test_hyp_ad91_trois_etapes_bureau_cote_et_ark_reels(app, fixtures):
    routes = _hyp91(fixtures)
    r = server.archives_registres("AD91", "Étampes", 1850, "HYP")
    assert "erreur" not in r, r
    assert r["commune_service"] == "ETAMPES Commune" and r["total"] == 5 + 66 + 275
    assert [x["categorie"] for x in r["resultats"]] == ["indicateur"] * 5 + ["tables"] * 20 + ["repertoires"] * 20
    for cat, route in routes.items():
        q = _params(route)
        champ = "1-controlledAccessGeographicName[]" if cat == "indicateur" else "0-controlledAccessGeographicName[]"
        assert q[champ] == ["ETAMPES Commune"] and q["sort"] == ["referencecode_asc"]
        assert q["facet_media"] == ["image"] and q["page"] == ["1"]
        assert not any("date" in k or k.startswith("period") for k in q)  # aucune date envoyée
    ind = r["resultats"][0]
    assert ind["cote"] == "4Q2/2085" and ind["ark"] == "ark:/28047/26t7gn3mx50b" and ind["bornes"] == [1799, 1955]
    assert ind["contexte"] == "4Q2 Bureau des Hypothèques d'ETAMPES (1799-1955)"
    assert ind["plage_alphabetique"]["debut"] == "ABADIE" and ind["couvre_periode"] is True
    assert ind["communicable_a_partir_de"]  # règle « hypotheques » sur la dernière année affichée
    table = next(x for x in r["resultats"] if x["cote"] == "4Q2/1552")
    assert table["plage_alphabetique"] == {"texte": "Berrurier à Brassier", "debut": "BERRURIER", "fin": "BRASSIER"}
    assert all(x["plage_alphabetique"] is None for x in r["resultats"] if x["categorie"] == "repertoires")
    h = r["hypotheques"]
    assert h["releve_le"] == RELEVE and h["periode_annoncee"] is None and "étape 4" in h["methode"]
    assert h["reference"] == f"{ESSONNE}/search/form/{HYP91['indicateur']}"
    assert h["tables"]["bureau"] == "ETAMPES Commune" and h["tables"]["page_suivante"] == 2
    assert h["communicabilite"]["type_document"] == "hypotheques" and h["communicabilite"]["non_verifie"]
    assert r["page_suivante"] == 2 and app.journal.entries()[-1]["statut"] == "positif"
    # le nom cherché ne s'envoie jamais : comparaison locale de l'initiale aux plages
    couvrant = registres.volumes_couvrant(r["resultats"], "Br")
    assert [x["cote"] for x in couvrant if x["categorie"] == "tables"] == ["4Q2/1552", "4Q2/1553"]
    assert [x["cote"] for x in couvrant if x["categorie"] == "indicateur"] == ["4Q2/2085", "4Q2/2091"]


@respx.mock
def test_hypt_une_seule_etape_sans_requete_inutile(app, fixtures):
    routes = _hyp91(fixtures, ("tables",))
    r = server.archives_registres("AD91", "Etampes", 1850, "HYPT")
    assert "erreur" not in r, r
    assert {x["categorie"] for x in r["resultats"]} == {"tables"} and routes["tables"].call_count == 1
    assert len(respx.calls) == 2  # formulaire, puis une page de résultats


@respx.mock
def test_hyp_ad91_periode_hors_des_dates_affichees(app, fixtures):
    _hyp91(fixtures)
    r = server.archives_registres("AD91", "Étampes", 1700, "HYP")
    # seuls les deux volumes de l'indicateur sans date affichée restent (rien n'est conclu pour eux)
    assert [x["cote"] for x in r["resultats"]] == ["4Q2/2091", "4Q2/2092"]
    assert all(x["couvre_periode"] is None for x in r["resultats"]) and r["registres_hors_periode"] == 43


@respx.mock
def test_hyp_ad91_bureau_inconnu_refuse_avant_toute_recherche(app, fixtures):
    for cat in HYP91:
        respx.get(f"{ESSONNE}/search/form/{HYP91[cat]}").respond(
            200, text=(fixtures / f"ad91-hypotheques-formulaire-{cat}.html").read_text())
    resultats = respx.get(f"{ESSONNE}/search/results")
    r = server.archives_registres("AD91", "Évry", 1850, "HYP")
    assert "Bureau des hypothèques « Évry »" in r["erreur"]
    assert "CORBEIL-ESSONNES Commune, ETAMPES Commune" in r["erreur"] and "Lille" not in r["erreur"]
    assert not resultats.called


@respx.mock
def test_hyp_ad91_negatif_non_concluant(app, fixtures):
    for cat in HYP91:
        respx.get(f"{ESSONNE}/search/form/{HYP91[cat]}").respond(
            200, text=(fixtures / f"ad91-hypotheques-formulaire-{cat}.html").read_text())
    respx.get(f"{ESSONNE}/search/results").respond(  # page négative réelle d'un service Mnesys
        200, text=(fixtures / "ad58-recensements-negative.html").read_text())
    r = server.archives_registres("AD91", "Corbeil-Essonnes", 1850, "HYP")
    assert r["resultats"] == [] and "ne prouve ni l'absence du registre" in r["recherche_negative"]
    assert f"(relevé du {RELEVE})" in r["recherche_negative"]


def test_garde_des_vivants_avant_toute_requete(app_famille):
    # un nom de personne vivante glissé dans le champ du bureau est refusé localement, comme pour les autres types
    for service, type_acte in (("AD91", "HYP"), ("AD37", "RM"), ("AD51", "CAD")):
        with respx.mock(assert_all_called=False) as routes:
            route = routes.route().respond(200, text="aucune requête attendue")
            res = server.archives_registres(service, "Lucas MARTIN", 1950, type_acte)
        assert "refus" in res and not route.called


# ---------------------------------------------------------------------------- cadastre d'AD51, matricules AD37/AD80

@respx.mock
def test_cadastre_napoleonien_ad51(app, fixtures):
    host, uuid = "https://archives.marne.fr", "f3530583-c23e-4b18-9497-6fd477446b28"
    respx.get(f"{host}/search/form/{uuid}").respond(200, text=(fixtures / "ad51-cadastre-formulaire.html").read_text())
    route = respx.get(f"{host}/search/results").respond(200, text=(fixtures / "ad51-cadastre-positive.html").read_text())
    r = server.archives_registres("AD51", "Épernay", 1850, "CAD")
    assert "erreur" not in r, r
    q = _params(route)
    assert q["0-controlledAccessGeographicName[]"] == ["Épernay (Marne, France)"] and q["formUuid"] == [uuid]
    assert not any("date" in k for k in q) and not any("Physical" in k for k in q)  # ni date, ni typologie
    assert r["total"] == 19 and len(r["resultats"]) == 19
    assert {x["cote"] for x in r["resultats"]} >= {"3 P 939/1", "3 P 939/19"}
    assert {x["position_periode"] for x in r["resultats"]} == {"anterieur"}  # plans de 1831
    assert r["cadastre"]["releve_le"] == RELEVE and r["cadastre"]["typologie_envoyee"] is None


@respx.mock
def test_matricules_ad37_classe_departage_la_subdivision(app, fixtures):
    host, uuid = "https://archives.touraine.fr", "c1e3ff9e-0e88-4855-90f2-e744749ef1eb"
    respx.get(f"{host}/search/form/{uuid}").respond(200, text=(fixtures / "ad37-matricules-formulaire.html").read_text())
    route = respx.get(f"{host}/search/results").respond(
        200, text=(fixtures / "ad37-matricules-positive.html").read_text())
    r = server.archives_registres("AD37", "Tours", 1890, "RM")
    assert "erreur" not in r, r
    q = _params(route)
    assert q["0-title[]"] == ["Subdivision de Tours (1867-1901)"] and q["1-date[]"] == ["1890"]
    assert q["3-controlledAccessPhysicalCharacteristic[]"] == ["registre matricule"]  # pas la table alphabétique
    assert [x["cote"] for x in r["resultats"]] == ["1R653", "1R652", "1R651", "1R650"]
    # une autre classe choisit la subdivision de sa période
    server.archives_registres("AD37", "Tours", 1910, "RM")
    assert _params(route)["0-title[]"] == ["Subdivision de Tours (1902-1929)"]
    # sans bureau : la classe seule
    server.archives_registres("AD37", "", 1890, "RM")
    assert "0-title[]" not in _params(route)


def test_choisir_commune_sans_annee_reste_ambigu():
    options = ["Subdivision de Tours (1867-1901)", "Subdivision de Tours (1902-1929)", "Garde nationale mobile"]
    with pytest.raises(ValueError, match="ambiguë"):
        mnesys.choisir_commune(options, "Tours")
    assert mnesys.choisir_commune(options, "Tours", 1901) == "Subdivision de Tours (1867-1901)"
    assert mnesys.choisir_commune(["BUREAU DE DELLE", "BUREAU DE BELFORT"], "Delle") == "BUREAU DE DELLE"


@respx.mock
def test_tables_des_matricules_ad80(app, fixtures):
    host, uuid = "https://archives.somme.fr", "41bd9a7a-0c7d-4ace-896b-0994849154df"
    respx.get(f"{host}/search/form/{uuid}").respond(200, text=(fixtures / "ad80-matricules-formulaire.html").read_text())
    route = respx.get(f"{host}/search/results").respond(
        200, text=(fixtures / "ad80-matricules-positive.html").read_text())
    r = server.archives_registres("AD80", "Amiens", 1890, "RM")
    assert "erreur" not in r, r
    q = _params(route)
    assert q["0-controlledAccessGeographicName[]"] == ["Bureau de recrutement d'Amiens"] and q["2-date"] == ["1890"]
    assert [(x["cote"], x["titre"]) for x in r["resultats"]] == [
        ("1R816", "Table alphabétique du contingent 1890 : bureau d'Amiens")]


# ---------------------------------------------------------------------------- veille des formulaires déclarés

def _contrat_des_fixtures(fixtures) -> dict:
    from genealogiste_mcp.sources import veille_ad59
    lus = {cat: veille_ad59.lire_formulaire((fixtures / f"ad91-hypotheques-formulaire-{cat}.html").read_text())
           for cat in HYP91}
    return {"releve_le": RELEVE, "services": {"AD91": {"releve_le": RELEVE, "formulaires": {
        f"hypotheques_{cat}": {"uuid": lu["uuid"], "titre": lu["titre"], "champs": lu["champs"]}
        for cat, lu in lus.items()}}}}


def _routes_veille(fixtures, **servis):
    routes = {}
    for cat, uuid in HYP91.items():
        servi = servis.get(cat, (fixtures / f"ad91-hypotheques-formulaire-{cat}.html").read_text())
        route = respx.get(f"{ESSONNE}/search/form/{uuid}")
        routes[cat] = route.respond(servi) if isinstance(servi, int) else route.respond(200, text=servi)
    return routes


def test_contrat_livre_couvre_les_formulaires_declares():
    """Relevé du 7 décembre 2026 : tous les formulaires déclarés (AD69 par un second passage le même jour)."""
    c = veille_mnesys.contrat()
    manquants = {(f["service"], f["cle"]) for f in veille_mnesys.formulaires_declares()
                 if f["cle"] not in (c["services"].get(f["service"]) or {}).get("formulaires", {})}
    assert manquants == set() and len(veille_mnesys.formulaires_declares()) == 58
    for code, svc in c["services"].items():
        declares = archives.by_code(code)["recherche_registres"]["formulaires"]
        for cle, f in svc["formulaires"].items():
            assert f["uuid"] == declares[cle] and f["champs"] and isinstance(f["titre"], str)


@respx.mock
def test_veille_conforme_une_requete_par_formulaire(app, fixtures, monkeypatch):
    monkeypatch.setattr(veille_mnesys, "contrat", lambda: _contrat_des_fixtures(fixtures))
    _routes_veille(fixtures)
    r = veille_mnesys.sonder(app.sctx, ["AD91"])
    etats = {f["cle"]: f["etat"] for f in r["formulaires"]}
    assert {etats[f"hypotheques_{c}"] for c in HYP91} == {"conforme"}
    # formulaires d'AD91 sans contrat dans ce contrat réduit : aucune requête
    assert {k for k, v in etats.items() if v == "non_verifie"} == {"cadastre", "etat_civil", "recensements",
                                                                    "successions"}
    assert r["requetes"] == 3 == len(respx.calls)
    assert all(c.request.method == "GET" and "/search/form/" in c.request.url.path for c in respx.calls)


@respx.mock
def test_veille_budget_et_rotation(app, fixtures, monkeypatch):
    monkeypatch.setattr(veille_mnesys, "contrat", lambda: _contrat_des_fixtures(fixtures))
    _routes_veille(fixtures)
    premier = veille_mnesys.sonder(app.sctx, ["AD91"], budget=2)
    verifies = {f["cle"] for f in premier["formulaires"] if f["etat"] == "conforme"}
    assert premier["requetes"] == 2 and premier["compte"]["reporte"] == 1 and len(verifies) == 2
    second = veille_mnesys.sonder(app.sctx, ["AD91"], budget=1)
    assert [f["cle"] for f in second["formulaires"] if f["etat"] == "conforme"] == [
        next(f"hypotheques_{c}" for c in HYP91 if f"hypotheques_{c}" not in verifies)]  # le jamais vérifié d'abord
    with pytest.raises(ValueError, match="budget"):
        veille_mnesys.sonder(app.sctx, ["AD91"], budget=0)


@respx.mock
def test_veille_derive_disparu_et_hote_en_echec(app, fixtures, monkeypatch):
    monkeypatch.setattr(veille_mnesys, "contrat", lambda: _contrat_des_fixtures(fixtures))
    tables = (fixtures / "ad91-hypotheques-formulaire-tables.html").read_text().replace("1-title", "1-titre")
    _routes_veille(fixtures, tables=tables, repertoires=404)
    r = veille_mnesys.sonder(app.sctx, ["AD91"])
    f = {x["cle"]: x for x in r["formulaires"]}
    assert f["hypotheques_tables"]["etat"] == "derive" and f["hypotheques_tables"]["champs_ajoutes"] == ["1-titre"]
    assert f["hypotheques_repertoires"]["etat"] == "disparu" and r["etat"] == "derive" and "remede" in r
    entree = app.journal.entries(source=veille_mnesys.SOURCE_JOURNAL)[-1]
    assert f["hypotheques_tables"]["url"] in entree["references"]
    respx.reset()
    _routes_veille(fixtures, indicateur=503, tables=503, repertoires=503)
    r = veille_mnesys.sonder(app.sctx, ["AD91"])
    etats = [x["etat"] for x in r["formulaires"] if x["cle"].startswith("hypotheques_")]
    assert etats == ["non_verifie"] * 3 and r["requetes"] == 1  # après un 5xx, plus rien vers cet hôte


def test_veille_service_inconnu_refuse(app):
    with pytest.raises(ValueError, match="AD59"):
        veille_mnesys.formulaires_declares(["AD59"])


@respx.mock
def test_releve_du_contrat_et_ecriture(app, fixtures, monkeypatch, tmp_path):
    monkeypatch.setattr(veille_mnesys, "PATH", tmp_path / "absent.json")
    _routes_veille(fixtures)
    autres = [archives.by_code("AD91")["recherche_registres"]["formulaires"][cle]
              for cle in ("etat_civil", "successions", "recensements", "cadastre")]
    for uuid in autres:
        respx.get(f"{ESSONNE}/search/form/{uuid}").respond(404)
    r = veille_mnesys.releve_contrat(app.sctx, ["AD91"])
    assert set(r["contrat"]["services"]["AD91"]["formulaires"]) == {f"hypotheques_{c}" for c in HYP91}
    assert len(r["echecs"]) == 4 and r["requetes"] == 7
    chemin = tmp_path / "contrat.json"
    veille_mnesys.ecrire_contrat(r["contrat"], chemin)
    assert json.loads(chemin.read_text()) == r["contrat"]
    # un 5xx vaut pour l'hôte : aucune requête suivante, l'ancien contrat reste
    respx.reset()
    for uuid in [*autres, *HYP91.values()]:
        respx.get(f"{ESSONNE}/search/form/{uuid}").respond(503)
    r = veille_mnesys.releve_contrat(app.sctx, ["AD91"])
    # 404 mémorisés du premier relevé : demandés sans rien émettre ; puis le seul indicateur (avec ses reprises)
    assert {c.request.url.path for c in respx.calls} == {f"/search/form/{HYP91['indicateur']}"}
    assert len(r["echecs"]) == 7 and "AD91" not in r["contrat"]["services"]


@respx.mock
def test_script_code_de_sortie(app, fixtures, monkeypatch, capsys):
    monkeypatch.setattr(veille_mnesys, "contrat", lambda: _contrat_des_fixtures(fixtures))
    _routes_veille(fixtures)
    module = runpy.run_path(str(ROOT / "scripts" / "veiller_mnesys.py"))
    assert module["main"](["--services", "AD91", "--budget", "3"], app=app) == 1  # 4 formulaires sans contrat
    assert "3 formulaire(s) conforme(s)" in capsys.readouterr().out


def test_aucun_outil_mcp_et_cible_make():
    from genealogiste_mcp import outils
    assert not any("veille" in nom for nom in outils.OUTILS)
    assert "veille-mnesys:" in (ROOT / "Makefile").read_text()


# ---------------------------------------------------------------------------- documentation générée

def test_couverture_archives_porte_le_tableau_des_fonds():
    texte = capacites_archives.tableau(archives.services(), archives.recettes(), archives.DOCUMENTS)
    assert "## Fonds dédiés des services Mnesys (#392)" in texte
    assert f"| AD91 | ouvert (2026-11-28) | absent ({RELEVE}) | ouvert (2026-11-18) | ouvert ({RELEVE}) |" in texte
    assert "| AD73 | bloque" in texte and "make veille-mnesys" in texte
    assert (ROOT / "docs" / "couverture-archives.md").read_text(encoding="utf-8") == texte
