"""#491 : file de parcours navigateur (export hors ligne des consultations manuelles, retour par dossier)."""

from __future__ import annotations

import re

import pytest
import respx

from genealogiste_mcp import archives, outils, reseau, server

HOTE = "https://archivesdepartementales.lenord.fr"
REGISTRE = f"{HOTE}/ark:/33518/registrefictif"
VUE_BLOQUEE = f"{REGISTRE}/daogrp/0/12"
PAGE_LIBRE = "https://archives.exemple.org/recherche?commune=Arras"
URL = re.compile(r"https?://[^\s)`>]+")


@pytest.fixture
def enquete(app):
    """Enquête avec deux tâches bloquées, une tâche sans adresse, une tâche faite, un registre aux vues restantes,
    un registre connu par sa seule cote et un registre terminé."""
    server.enquete_ouvrir("Naissance de Jean Dupont vers 1860", id="dupont")
    server.enquete_noter("dupont", piste={"id": "p1", "question": "Acte de naissance de Jean Dupont, Lille, 1860"})
    server.enquete_noter("dupont", registre={
        "source": REGISTRE, "service": "AD59", "cote": "5 Mi 044 R 123", "titre": "Lille, naissances", "piste": "p1",
        "nb_vues": 40, "vues_lues": [[1, 10], [21, 25]], "commune": "Lille", "annee": 1860})
    server.enquete_noter("dupont", registre={"cote": "3 E 99/1", "service": "AD59", "commune": "Roubaix",
                                             "recherche": "Mariage Dupont et Martin, 1855"})
    server.enquete_noter("dupont", registre={"source": f"{HOTE}/ark:/33518/registrelu", "service": "AD59",
                                             "nb_vues": 5, "statut": "trouve"})
    app.enquetes.tache_blocage("dupont", "AD59", VUE_BLOQUEE, "Naoned")
    server.enquete_noter("dupont", tache={"description": "Relever la table décennale d'Arras, 1853-1862",
                                          "service": "AD62", "url": PAGE_LIBRE, "commune": "Arras", "annee": "1860"})
    server.enquete_noter("dupont", tache={"description": "Demander l'acte à la mairie", "service": "Mairie de Lille"})
    server.enquete_noter("dupont", tache={"description": "Déjà relevé", "service": "AD59", "url": f"{HOTE}/fait"})
    server.enquete_noter("dupont", tache={"id": "t4", "statut": "faite"})
    return app


def _entrees(out: dict) -> list[dict]:
    return [x for s in out["services"] for g in s["groupes"] for x in g["entrees"]]


def test_export_sans_aucune_requete_reseau(enquete, monkeypatch):
    def interdit(*a, **k):
        raise AssertionError("résolution DNS pendant l'export de la file")

    monkeypatch.setattr(reseau, "getaddrinfo", interdit)
    with respx.mock(assert_all_called=False) as routeur:
        route = routeur.route().respond(500)
        out = server.file_navigateur("dupont")
        server.file_navigateur("dupont", service="AD59")
        assert out["total"] and "erreur" not in out
        assert route.call_count == 0 and len(routeur.calls) == 0


def test_file_groupee_par_service_puis_par_registre(enquete):
    out = server.file_navigateur("dupont")
    assert [s["service"] for s in out["services"]] == ["AD59", "AD62", "Mairie de Lille"]
    ad59 = out["services"][0]
    assert [g["registre"] for g in ad59["groupes"]] == ["r1", "r2"]
    r1 = ad59["groupes"][0]["entrees"]
    # la tâche bloquée sur une vue du registre r1 le rejoint ; puis ses vues restantes, contiguës et dans l'ordre
    assert [(x["type"], x["ref"], x["vues"]) for x in r1] == [
        ("tache", "t1", None), ("registre", "r1_v11-20", [11, 20]), ("registre", "r1_v26-40", [26, 40])]
    assert r1[0]["registre"] == "r1" and r1[0]["page_estimee"] is None
    assert {(x["service"], x["cote"], x["commune"], x["annee"]) for x in r1} == {
        ("AD59", "5 Mi 044 R 123", "Lille", 1860)}
    assert all(x["cherche"] == "Acte de naissance de Jean Dupont, Lille, 1860" for x in r1)
    assert all(x["url"] == REGISTRE and x["url_exacte"] and x["url_origine"] == "registre" for x in r1[1:])
    assert (r1[0]["url"], r1[0]["url_exacte"], r1[0]["url_origine"]) == (VUE_BLOQUEE, True, "tache")
    # tâche faite et registre terminé : hors de la file
    refs = [x["ref"] for x in _entrees(out)]
    assert refs == ["t1", "r1_v11-20", "r1_v26-40", "r2", "t2", "t3"] and out["total"] == 6
    t2 = out["services"][1]["groupes"][0]["entrees"][0]
    assert (t2["commune"], t2["annee"], t2["url"], t2["url_exacte"]) == ("Arras", 1860, PAGE_LIBRE, True)


def test_filtre_service(enquete):
    out = server.file_navigateur("dupont", service="ad62")
    assert [x["ref"] for x in _entrees(out)] == ["t2"]
    vide = server.file_navigateur("dupont", service="AD01")
    assert vide["total"] == 0 and vide["fichier"] is None and "rien à parcourir" in vide["note"]
    assert len(list((enquete.config.data_dir / "rapports" / "files-navigateur").iterdir())) == 1  # file vide : rien


def test_aucune_url_fabriquee(enquete):
    out = server.file_navigateur("dupont")
    lien_ad59, lien_ad62 = (archives.by_code(c).get("visionneuse") or archives.by_code(c)["site"]
                            for c in ("AD59", "AD62"))
    connues = {REGISTRE, VUE_BLOQUEE, PAGE_LIBRE, lien_ad59, lien_ad62}  # enquête et référentiel, rien d'autre
    par_ref = {x["ref"]: x for x in _entrees(out)}
    # registre connu par sa seule cote : lien public du service (référentiel) et consigne, signalé
    r2 = par_ref["r2"]
    assert (r2["url"], r2["url_exacte"], r2["url_origine"]) == (lien_ad59, False, "service")
    assert "3 E 99/1" in r2["consigne"] and r2["cherche"] == "Mariage Dupont et Martin, 1855"
    # service inconnu du référentiel : aucune adresse du tout
    t3 = par_ref["t3"]
    assert (t3["url"], t3["url_exacte"], t3["url_origine"]) == ("", False, "")
    assert out["sans_url_exacte"] == ["r2", "t3"] and out["url_exactes"] == 4
    assert {x["url"] for x in par_ref.values() if x["url"]} <= connues
    assert {s["lien_service"] for s in out["services"] if s["lien_service"]} <= connues
    texte = open(out["fichier"], encoding="utf-8").read()
    assert set(URL.findall(texte)) <= connues
    assert f"{REGISTRE}/" not in texte.replace(VUE_BLOQUEE, "")  # aucune adresse de vue dérivée du registre


def test_registre_identifie_par_ark_nu_sans_adresse_derivee(app):
    server.enquete_ouvrir("Sujet", id="e1")
    server.enquete_noter("e1", registre={"source": "ark:/33518/registrefictif", "service": "Archives inconnues",
                                         "nb_vues": 3})
    x = _entrees(server.file_navigateur("e1"))[0]
    assert (x["url"], x["url_exacte"]) == ("", False)
    assert "ark:/33518/registrefictif" in x["consigne"] and x["vues"] == [1, 3]


def test_page_estimee_par_le_sondage_en_cours(enquete):
    plan = enquete.enquetes.sonder("dupont", REGISTRE, "1860-11-15", "N", periode="1860")
    assert plan["prochaine_vue"]
    r1 = server.file_navigateur("dupont")["services"][0]["groupes"][0]["entrees"]
    estimees = [x["page_estimee"] for x in r1 if x["type"] == "registre"]
    assert estimees.count(plan["prochaine_vue"]) == 1 and estimees.count(None) == 1
    x = next(x for x in r1 if x["page_estimee"])
    assert x["vues"][0] <= plan["prochaine_vue"] <= x["vues"][1]
    assert f"vue {plan['prochaine_vue']}" in x["consigne"]


def test_livrable_markdown_nouveau_fichier_jamais_ecrase(enquete):
    un = server.file_navigateur("dupont")
    deux = server.file_navigateur("dupont")
    rep = enquete.config.data_dir / "rapports" / "files-navigateur"
    assert un["fichier"] != deux["fichier"] and deux["fichier"].endswith("-dupont-2.md")
    assert {p.name for p in rep.iterdir()} == {f"{un['date']}-dupont.md", f"{un['date']}-dupont-2.md"}
    texte = open(un["fichier"], encoding="utf-8").read()
    assert texte.startswith("# File de parcours navigateur : Naissance de Jean Dupont vers 1860\n")
    assert texte.count("- [ ] ") == 6
    assert f"[Ouvrir le registre]({REGISTRE})" in texte and f"[Ouvrir la page]({VUE_BLOQUEE})" in texte
    assert "- [ ] **r1_v11-20** : vues 11 à 20 (Lille, 1860)" in texte
    assert "- [ ] **r2** : registre entier (Roubaix) (adresse à retrouver)" in texte
    assert "`r1_v<numéro de vue>`" in texte and "SendUserFile" in un["consigne"]
    assert texte.index("## AD59") < texte.index("### Registre r1") < texte.index("### Registre r2") < texte.index(
        "## AD62")
    assert "—" not in texte


def test_adresse_non_cliquable_si_elle_casserait_le_lien(app):
    server.enquete_ouvrir("Sujet", id="e2")
    url = "https://archives.exemple.org/vue(12)"
    server.enquete_noter("e2", tache={"description": "Vue", "service": "X", "url": url})
    out = server.file_navigateur("e2")
    assert f"Ouvrir la page : `{url}`" in open(out["fichier"], encoding="utf-8").read()


def test_retour_rapproche_les_fichiers_du_dossier(enquete, tmp_path):
    depot = tmp_path / "vues"
    depot.mkdir()
    for nom in ("t1.jpg", "R1_v12.png", "r1_v13 naissance Dupont.jpg", "r1.jpg", "t2-table.pdf", "IMG_0001.jpg",
                "t10.jpg", ".cache"):
        (depot / nom).write_bytes(b"x")
    out = server.file_navigateur("dupont", dossier=str(depot))
    retour = out["retour"]
    assert "fichier" not in out  # retour : aucun livrable écrit
    assert not (enquete.config.data_dir / "rapports" / "files-navigateur").exists()
    assert retour["rapproches"] == [
        {"fichier": "R1_v12.png", "registre": "r1", "vue": 12},
        {"fichier": "r1.jpg", "registre": "r1", "vue": None},
        {"fichier": "r1_v13 naissance Dupont.jpg", "registre": "r1", "vue": 13},
        {"fichier": "t1.jpg", "tache": "t1"},
        {"fichier": "t2-table.pdf", "tache": "t2"}]
    assert retour["non_rapproches"] == ["IMG_0001.jpg", "t10.jpg"]
    assert retour["sans_fichier"] == ["r2", "t3"]
    assert retour["a_noter"] == [
        {"tache": {"id": "t1", "statut": "faite", "resultat": "Vue déposée par l'utilisateur : t1.jpg"}},
        {"tache": {"id": "t2", "statut": "faite", "resultat": "Vue déposée par l'utilisateur : t2-table.pdf"}},
        {"registre": {"id": "r1", "vues_lues": [12, 13]}}]
    # la boucle se ferme avec enquete_noter : la file suivante ne redemande ni ces tâches ni ces vues
    for note in retour["a_noter"]:
        assert "erreur" not in server.enquete_noter("dupont", **note)
    suite = [x["ref"] for x in _entrees(server.file_navigateur("dupont"))]
    assert suite == ["r1_v11", "r1_v14-20", "r1_v26-40", "r2", "t3"]


def test_retour_dossier_introuvable_et_enquete_inconnue(enquete, tmp_path):
    assert "introuvable" in server.file_navigateur("dupont", dossier=str(tmp_path / "absent"))["erreur"]
    assert "inconnue" in server.file_navigateur("nulle-part")["erreur"]


def test_annee_invalide_refusee(enquete):
    assert "annee" in server.enquete_noter("dupont", tache={"id": "t1", "annee": "vers 1860"})["erreur"]


def test_catalogue_collecte_sans_reseau_ni_parametre_de_personne():
    """Écrit un fichier nouveau dans un répertoire géré : collecte (jamais « lecture »), sans réseau ni budget."""
    assert outils.OUTILS["file_navigateur"] == (outils.ECRITURE, outils.COLLECTE)
    assert outils.decision("file_navigateur") == "allow"
    assert "file_navigateur" not in outils.BUDGET_ENQUETE | outils.VERROU_SOURCES | outils.GARDE_VIVANTS
    import inspect
    assert set(inspect.signature(server.file_navigateur).parameters) == {"enquete", "service", "dossier"}
    assert not set(inspect.signature(server.file_navigateur).parameters) & outils.PARAMS_PERSONNE
