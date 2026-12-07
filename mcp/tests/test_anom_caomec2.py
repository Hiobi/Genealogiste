"""#429 (c) : anciennes URL ``caomec2`` de l'ANOM (hôte hors service) : reconnaissance, signalement, équivalent.

Preuves de ``tests/fixtures/anom_caomec2/`` : **captures réelles** du 7 décembre 2026 (``MANIFESTE.json``) :
anciennes pages relues dans la Wayback Machine (l'hôte d'origine ne répond plus) et réponses du site actuel pour
les mêmes registres. Cas publics choisis dans l'index des captures, sans lien avec un arbre ; les autres URL des
tests sont synthétiques (numéros fictifs). Aucun accès réseau : les outils répondent sans requête."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
import respx

from genealogiste_mcp import outils, server
from genealogiste_mcp.sources import anom, anom_caomec2

PREUVES = Path(__file__).parent / "fixtures" / "anom_caomec2"
ANCIEN = "http://anom.archivesnationales.culture.gouv.fr/caomec2/"
IIIF = "https://recherche-bases-anom.culture.gouv.fr/iiif/ETAT_CIVIL/ETAT_CIVIL/"
ACTE = ANCIEN + "osd.php?territoire=ALGERIE&acte=1234567"  # numéro fictif
REGISTRE = ANCIEN + "osd.php?territoire=ALGERIE&registre=12345"  # numéro fictif
CRITERES = ANCIEN + "pix2web.php?territoire=GUYANE&commune=CAYENNE&annee=1689&typeacte=AC_MA"  # cas public relevé
IMAGE = ANCIEN + "collection/ALGERIE/000685/DAFANCAOM02_ALGEC000685_0098_thn.jpg"  # cas public relevé
IMAGE_NEUVE = IIIF + "ALGERIE/000685/DAFANCAOM02_ALGEC000685_0098.jpg/full/max/0/default.jpg"


def _lire(nom: str) -> str:
    brut = (PREUVES / nom).read_bytes()
    try:
        return brut.decode("utf-8")
    except UnicodeDecodeError:
        return brut.decode("latin-1")  # anciennes pages en ISO-8859-1


def _vues_recherche(nom: str) -> list[list[str]]:
    return [h["body"]["thumbnail"] for h in json.loads(_lire(nom))["hits"]]


# ---------------------------------------------------------------- preuves enregistrées

def test_manifeste_decrit_chaque_preuve():
    m = json.loads(_lire("MANIFESTE.json"))
    assert m["service"] == "ANOM" and m["releve_le"] == anom_caomec2.RELEVE
    assert {e["fichier"] for e in m["reponses"]} == {p.name for p in PREUVES.iterdir()} - {"MANIFESTE.json"}
    for e in m["reponses"]:
        assert e["origine"] == "capture réelle" and e["statut"] == 200 and e["date"].startswith("2026-12-07")
        assert e["empreinte"] == "sha256:" + hashlib.sha256((PREUVES / e["fichier"]).read_bytes()).hexdigest()


def test_preuve_image_meme_chemin_sur_le_site_actuel():
    """Les vues listées par les anciennes pages (/caomec2/collection/…) sont celles du moteur actuel, sous
    /ETAT_CIVIL/ETAT_CIVIL/ : c'est la seule correspondance d'URL que le module convertit."""
    for page, recherche in (("ancien-pix2web-cayenne-1689.html", "recherche-cayenne-1689-mariage.json"),
                            ("ancien-pix2web-registre-edough-1904.html", "recherche-edough-1904.json")):
        html = _lire(page)
        assert 'name="docUrl" value="/caomec2/collection/"' in html
        anciennes = re.findall(r'name="page\d+" value="([^"]+)"', html)
        assert anciennes
        actuelles = ["/ETAT_CIVIL/ETAT_CIVIL/" + v + ".jpg" for v in anciennes]
        assert all(vues == actuelles for vues in _vues_recherche(recherche)), page
        for v in anciennes:  # la conversion du module donne ce chemin
            a = anom_caomec2.analyser(ANCIEN + "collection/" + v)
            assert a["conversion"] == "etablie" and a["info_json"] == IIIF + v + ".jpg/info.json"
    # image de l'ancienne visionneuse d'acte (.dzi) : info.json du site actuel relevé pour le même chemin
    dzi = re.search(r'\["([^"]+\.dzi)"\]', _lire("ancien-osd-acte-alger-1842.html")).group(1).replace("\\/", "/")
    a = anom_caomec2.analyser("http://anom.archivesnationales.culture.gouv.fr" + dzi)
    urls = {e["url"] for e in json.loads(_lire("MANIFESTE.json"))["reponses"]}
    assert a["info_json"] in urls and a["parametres"]["dossier"] == "04S040"
    assert json.loads(_lire("info-alger-04S040-0301.json"))["type"] == "ImageService3"


def test_preuve_criteres_et_numeros_internes():
    """Critères de l'ancienne URL = champs du moteur ; numéros acte= / registre= absents des réponses actuelles."""
    corps = json.loads(_lire("recherche-cayenne-1689-mariage.json"))
    assert corps["total"]["value"] == 1
    b = corps["hits"][0]["body"]
    assert (b["commune"], b["typeacte"], b["date_original"]) == (["CAYENNE"], ["Mariage"], ["1689"])
    assert "<item id='3'>AC_MA</item>" in b["data"]  # code de type d'acte de l'ancienne base, gardé par le moteur
    assert "GUYANE/850796/DAFCAOM04_DPPCEC_850796_0145.jpg" in b["data"]  # ancien chemin de collection
    assert "registre=10033" in _lire("ancien-pix2web-registre-edough-1904.html")
    assert "10033" not in _lire("recherche-edough-1904.json")  # le numéro interne n'existe plus nulle part


# ---------------------------------------------------------------- analyse d'une URL

def test_autre_url_ignoree():
    for url in ("", "ark:/61561/abc", "https://recherche-bases-anom.culture.gouv.fr/ark:/61561/abc",
                "https://example.org/caomec2/osd.php?territoire=ALGERIE&acte=1",
                "ftp://anom.archivesnationales.culture.gouv.fr/caomec2/", "http://[::1"):
        assert anom_caomec2.analyser(url) is None and anom_caomec2.refus(url) is None, url


@pytest.mark.parametrize("url, forme", [(ACTE, "acte"), (REGISTRE, "registre"),
                                        (ANCIEN + "pix2web.php?territoire=ALGERIE&acte=7654321", "acte"),
                                        (ACTE.replace("http://", "https://").replace(".fr/", ".fr:80/"), "acte")])
def test_numero_interne_jamais_converti(url, forme):
    a = anom_caomec2.analyser(url)
    assert a["hors_service"] and a["forme"] == forme and a["conversion"] == "aucune"
    assert "nouvelle_url" not in a and "info_json" not in a
    assert a["recherche"] == {"outil": "anom_recherche", "arguments": {"territoire": "ALGERIE"}, "complete": False,
                              "a_completer": a["recherche"]["a_completer"]}
    assert "identifiant interne" in a["suite"] and "ARK" in a["suite"]


def test_criteres_deviennent_une_recherche_pre_remplie():
    a = anom_caomec2.analyser(CRITERES)
    assert a["forme"] == "criteres" and a["conversion"] == "recherche" and "nouvelle_url" not in a
    assert a["recherche"] == {"outil": "anom_recherche", "complete": True, "arguments": {
        "territoire": "GUYANE", "commune": "CAYENNE", "annee": 1689, "type_acte": "M"}}
    # formulaire avec intervalle ; type d'acte inconnu : non repris, et dit
    b = anom_caomec2.analyser(ANCIEN + "recherche.php?tri=&territoire=Martinique&commune=LE%20PRECHEUR&typeacte=AC_XX"
                              "&annee=&debut=1700&fin=1710&x=6&y=8")
    assert b["recherche"]["arguments"] == {"territoire": "MARTINIQUE", "commune": "LE PRECHEUR", "annee": 1700,
                                           "annee_fin": 1710}
    assert b["conversion"] == "recherche" and "AC_XX" in b["notes"][0]
    # territoire seul ou inconnu : recherche incomplète, aucune conversion
    c = anom_caomec2.analyser(ANCIEN + "recherche.php?territoire=ALGERIE")
    assert c["conversion"] == "aucune" and c["forme"] == "formulaire" and not c["recherche"]["complete"]
    d = anom_caomec2.analyser(ANCIEN + "osd.php?territoire=ATLANTIDE&commune=X&annee=1850")
    assert d["conversion"] == "aucune" and "territoire" not in d["recherche"]["arguments"] and d["notes"]


def test_image_convertie_seulement_si_forme_verifiee():
    for suffixe in ("_thn.jpg", ".jpg", ".dzi", ""):
        a = anom_caomec2.analyser(ANCIEN + "collection/ALGERIE/000685/DAFANCAOM02_ALGEC000685_0098" + suffixe)
        assert a["forme"] == "image" and a["conversion"] == "etablie" and a["nouvelle_url"] == IMAGE_NEUVE, suffixe
    # territoire dont le dossier n'a pas été vérifié des deux côtés, chemin inattendu : rien n'est construit
    for url in (ANCIEN + "collection/MARTINIQUE/850001/DAFCAOM04_DPPCEC_850001_0001.jpg",
                ANCIEN + "collection/ALGERIE/000685/../secret.jpg",
                ANCIEN + "collection/ALGERIE/000685/a/b.jpg",
                ANCIEN + "collection/ALGERIE/000685/fichier%3Fx.jpg",
                ANCIEN + "aide.php"):
        a = anom_caomec2.analyser(url)
        assert a["hors_service"] and a["conversion"] == "aucune" and "nouvelle_url" not in a, url


def test_autre_application_de_l_ancien_hote_signalee_sans_recherche():
    a = anom_caomec2.analyser("http://anom.archivesnationales.culture.gouv.fr/regmatmil/osd.php?clef=X-1900-1")
    assert a["hors_service"] and a["conversion"] == "aucune" and "recherche" not in a and "regmatmil" in a["suite"]


def test_trouver_dans_un_texte():
    texte = f"Vu le 3 mai ({ACTE}). Voir aussi {IMAGE}, puis {ACTE}; et https://example.org/caomec2/x."
    assert anom_caomec2.trouver(texte) == [ACTE, IMAGE]
    assert anom_caomec2.trouver("") == [] and anom_caomec2.trouver(None) == []


# ---------------------------------------------------------------- outils qui reçoivent une ancienne URL

@respx.mock
def test_outils_refusent_sans_requete(app):
    """Aucune route simulée : la moindre requête ferait échouer le test."""
    appels = [server.ark_resoudre(ACTE), server.archive_image(ACTE), server.archives_naviguer(REGISTRE),
              server.archives_planche(REGISTRE, 1), server.piece_archiver(IMAGE),
              server.archive_image(CRITERES, enquete="inconnue")]
    for r in appels:
        assert r["statut"] == "hors_service" and r["service"] == "ANOM" and "hors service" in r["erreur"], r
        assert r["anom_ancienne_url"]["hors_service"] is True
    assert appels[4]["anom_ancienne_url"]["nouvelle_url"] == IMAGE_NEUVE
    assert appels[5]["anom_ancienne_url"]["recherche"]["arguments"]["commune"] == "CAYENNE"
    assert not respx.calls
    assert not list(app.config.cache_images_dir.glob("*")) if app.config.cache_images_dir.exists() else True


# ---------------------------------------------------------------- inventaire et migration de l'arbre

def test_catalogue_classe_proposition():
    assert outils.OUTILS["anom_migrer_urls"] == (outils.PROPOSITION, outils.PROPOSITION)
    assert outils.DECISIONS[outils.PROPOSITION] == outils.ALLOW  # l'écriture reste à arbre_appliquer (ask)
    assert "anom_migrer_urls" not in outils.BUDGET_ENQUETE


def test_arbre_sans_ancienne_url(app_famille):
    r = server.anom_migrer_urls()
    assert r == {"note": "Aucune ancienne URL de l'ANOM dans l'arbre.", "anciennes_url": []}


def _semer(app) -> dict:
    """Sources fictives portant chaque forme d'ancienne URL, citées par des événements de l'arbre de test."""
    p = server.arbre_proposer([
        {"op": "ajouter_source", "titre": "ANOM, acte (numéro interne)", "url": ACTE, "ref": "acte"},
        {"op": "ajouter_source", "titre": "ANOM, registre par critères", "url": CRITERES, "ref": "crit"},
        {"op": "ajouter_source", "titre": "ANOM, image", "url": IMAGE, "note": "Note d'origine.", "ref": "img"},
        {"op": "ajouter_source", "titre": "ANOM, URL dans la note", "note": f"Image vue : {IMAGE}.", "ref": "note"},
        {"op": "ajouter_evenement", "cible": "I1", "evenement": {
            "type": "DEAT", "date": "12 MAR 1891", "lieu": {"nom": "Blida, Alger, Algérie"},
            "citations": [{"source": "$acte", "page": "acte n° 12"},
                          {"source": "$crit", "page": f"vue 2, {REGISTRE}"}]}},
    ], "Sources ANOM de test", "données fictives")
    assert "erreur" not in p, p
    r = server.arbre_appliquer(p["jeton"])
    assert "erreur" not in r, r
    t = app.tree()
    return {s.titre: sid for sid, s in t.sources.items() if s.titre.startswith("ANOM")}


def test_inventaire_propose_puis_applique(app_famille):
    ids = _semer(app_famille)
    avant = app_famille.store.text()
    r = server.anom_migrer_urls()
    assert "erreur" not in r, r
    assert app_famille.store.text() == avant  # rien n'est écrit par la proposition
    assert r["bilan"] == {"etablie": 2, "recherche": 1, "aucune": 2}
    par_lieu = {(c["ou"], c["champ"]): c for c in r["anciennes_url"]}
    s_acte, s_crit, s_img, s_note = (ids[t] for t in ("ANOM, acte (numéro interne)", "ANOM, registre par critères",
                                                      "ANOM, image", "ANOM, URL dans la note"))
    # numéro interne : aucune URL, recherche suggérée d'après l'événement qui cite la source
    acte = par_lieu[(f"source {s_acte}", "url")]
    assert acte["conversion"] == "aucune" and "nouvelle_url" not in acte and "operation" not in acte
    assert acte["recherches_suggerees"] == [{"outil": "anom_recherche", "personne": "I1",
                                             "lieu_arbre": "Blida, Alger, Algérie",
                                             "arguments": {"territoire": "ALGERIE", "nom": "MARTIN", "annee": 1891,
                                                           "type_acte": "D"}}]
    # critères : recherche complète, sans opération
    crit = par_lieu[(f"source {s_crit}", "url")]
    assert crit["conversion"] == "recherche" and crit["recherche"]["complete"] and "operation" not in crit
    # URL dans la page d'une citation : signalée avec le contexte de son événement, jamais réécrite
    page = next(c for c in r["anciennes_url"] if c["champ"] == "page")
    assert page["ancienne_url"] == REGISTRE and page["conversion"] == "aucune" and "I1" in page["ou"]
    assert page["recherches_suggerees"][0]["arguments"]["annee"] == 1891
    # image : opération préparée pour l'URL de la source ; dans une note : signalée seulement
    assert par_lieu[(f"source {s_img}", "url")]["operation"] == "modifier_source"
    assert "operation" not in par_lieu[(f"source {s_note}", "note")]
    assert par_lieu[(f"source {s_note}", "note")]["nouvelle_url"] == IMAGE_NEUVE
    assert r["jeton"] and IMAGE_NEUVE in r["diff"] and "arbre_appliquer" in r["consigne"]

    fait = server.arbre_appliquer(r["jeton"])
    assert "erreur" not in fait, fait
    t = app_famille.tree()
    assert t.sources[s_img].url == IMAGE_NEUVE
    assert t.sources[s_img].note == "Note d'origine.\n" + anom_caomec2.NOTE_ANCIENNE + IMAGE  # ancienne URL gardée
    assert t.sources[s_acte].url == ACTE and t.sources[s_crit].url == CRITERES  # non converties : intactes
    # idempotent : plus rien à écrire, les URL restantes sont encore signalées (dont celle gardée en note)
    encore = server.anom_migrer_urls()
    assert "jeton" not in encore and "Aucune conversion établie à écrire" in encore["note"]
    assert {c["ancienne_url"] for c in encore["anciennes_url"]} == {ACTE, CRITERES, REGISTRE, IMAGE}


def test_personne_presumee_vivante_sans_recherche_suggeree(app_famille):
    _semer(app_famille)
    p = server.arbre_proposer([{"op": "marquer_vivant", "id": "I1", "vivant": "Y"}], "t", "test")
    assert "erreur" not in p, p
    server.arbre_appliquer(p["jeton"])
    r = server.anom_migrer_urls()
    assert all("recherches_suggerees" not in c for c in r["anciennes_url"]), r["anciennes_url"]
    assert "MARTIN" not in json.dumps(r["anciennes_url"], ensure_ascii=False)


def test_media_dont_le_fichier_est_une_ancienne_image():
    from genealogiste_mcp.models import Media, Source, Tree

    t = Tree()
    t.medias["O1"] = Media(id="O1", fichier=IMAGE)
    t.medias["O2"] = Media(id="O2", fichier=ACTE)
    t.sources["S1"] = Source(id="S1", titre="x", url=f"{IMAGE} (miniature)")  # URL mêlée à du texte : signalée seule
    inv = anom_caomec2.inventaire(t)
    assert inv["operations"] == [{"op": "modifier_media", "id": "O1", "champs": {"fichier": IMAGE_NEUVE}}]
    assert inv["bilan"] == {"etablie": 2, "recherche": 0, "aucune": 1}
    assert anom.SITE in IMAGE_NEUVE
