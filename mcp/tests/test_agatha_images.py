"""Images AGATHA (#422) : manifeste IIIF public listé par archives_naviguer, image téléchargée par agatha_image
seulement, sous ses garde-fous (session ouverte, 100 images par jour, Referer réservé à i3f.arch.be, accord de
l'utilisateur, mention d'usage personnel, débit et journal). Réponses synthétiques à la forme qualifiée le
2 décembre 2026 ; aucun réseau, aucun compte réel."""

from __future__ import annotations

import io
import json
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from genealogiste_mcp import archives, outils, server
from genealogiste_mcp.sources import agatha

ROOT = Path(__file__).resolve().parents[2]
ID = "213893"
SOURCE = f"AGATHA:{ID}"
FICHE = agatha.RECHERCHE + ID
NUMERISATION = "527_9999_999_1354277_000"
MANIFESTE = f"https://agatha.arch.be/fr//data/json/527/527_9999_999/{NUMERISATION}/{NUMERISATION}.json"
VISIONNEUSE = f"https://agatha.arch.be/fr/data/images/527/{NUMERISATION}/0_0005"
IMAGES = "https://i3f.arch.be/iiif/"
MOT_DE_PASSE = "S3cret!motdepasse"
UTILISATEUR = "genealogiste-test"
PAGE = (f'<html><head><title>Mirador Viewer</title><script>var manifest_path = "{MANIFESTE}";</script></head>'
        "<body>Mirador</body></html>")


def _service(i: int, hote: str = "i3f.arch.be") -> str:
    return f"https://{hote}/iiif/527/{NUMERISATION}/{NUMERISATION}_0_{i:04d}.jp2"


def _manifeste(n: int = 3, hote: str = "i3f.arch.be") -> dict:
    return {"@context": "http://iiif.io/api/presentation/2/context.json", "@id": MANIFESTE, "@type": "sc:Manifest",
            "label": NUMERISATION, "attribution": "AGR Copyright",
            "sequences": [{"@type": "sc:Sequence", "canvases": [
                {"@id": f"{MANIFESTE}/canvas/{i}", "@type": "sc:Canvas", "label": f"{i:04d}", "width": 3580,
                 "height": 2524, "images": [{"resource": {
                     "@id": _service(i, hote) + "/full/full/0/default.jpg", "@type": "dctypes:Image",
                     "service": {"@context": "http://iiif.io/api/image/2/context.json", "@id": _service(i, hote),
                                 "profile": "http://iiif.io/api/image/2/level2.json"}}}]}
                for i in range(1, n + 1)]}]}


def _jpeg(largeur: int = 400, hauteur: int = 280) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (largeur, hauteur), "white").save(buf, "JPEG")
    return buf.getvalue()


def _images(requete: httpx.Request) -> httpx.Response:
    """Service d'images tel que qualifié : 403 sans le Referer de la visionneuse, avec ou sans session."""
    if requete.headers.get("Referer") != agatha.REFERER:
        return httpx.Response(403, text="Forbidden")
    if requete.url.path.endswith("/info.json"):
        return httpx.Response(200, json={"@id": str(requete.url).removesuffix("/info.json"), "width": 3580,
                                         "height": 2524, "protocol": "http://iiif.io/api/image"})
    return httpx.Response(200, content=_jpeg(), headers={"Content-Type": "image/jpeg"})


@pytest.fixture
def routes():
    with respx.mock(assert_all_called=False) as r:
        r.fiche = r.get(FICHE).respond(200, text=PAGE)
        r.get(VISIONNEUSE).respond(200, text=PAGE)
        r.manifeste = r.get(MANIFESTE).respond(200, json=_manifeste())
        r.connexion = r.post(agatha.CONNEXION).respond(200, text="1")
        r.images = r.get(url__startswith=IMAGES).mock(side_effect=_images)
        r.ailleurs = r.route().respond(200, content=_jpeg(), headers={"Content-Type": "image/jpeg"})
        yield r


@pytest.fixture
def app_compte(config):
    config.arch_be_user, config.arch_be_password = UTILISATEUR, MOT_DE_PASSE
    sleeps: list[float] = []
    a = server.App(config, sleeper=sleeps.append)
    a.sleeps = sleeps
    server.set_app(a)
    yield a
    server.set_app(None)


@pytest.fixture
def connecte(app_compte, routes):
    assert server.agatha_connexion()["connecte"] is True
    return app_compte


def _compteur(a) -> int:
    return a.cache.compteurs_jour(a.http.jour().isoformat()).get(agatha.COMPTEUR_IMAGES, 0)


def _sans_secret(a, *sorties) -> None:
    for secret in (MOT_DE_PASSE, UTILISATEUR):
        assert secret not in json.dumps(sorties, ensure_ascii=False, default=str)
        assert secret not in a.config.journal_path.read_text(encoding="utf-8")
        assert secret.encode() not in a.config.cache_path.read_bytes()


# ---------------------------------------------------------------------------- navigation : manifeste public

def test_naviguer_liste_les_vues_du_manifeste_sans_image_ni_connexion(app, routes):
    r = server.archives_naviguer(FICHE, page=2, pas=1)
    assert r["mode"] == "agatha:manifeste" and r["nb_vues"] == 3 and r["fenetre"] == {"de": 2, "a": 2}
    assert r["fin_de_registre"] is False and r["vue_suivante"] == 3
    assert r["vues"] == [{"vue": 2, "libelle": "0002", "service_iiif": _service(2), "url_image": "",
                          "canvas": f"{MANIFESTE}/canvas/2"}]
    reg = r["registre"]
    assert (reg["titre"], reg["id_externe"], reg["url"], reg["numerisation"]) == (NUMERISATION, ID, FICHE,
                                                                                 NUMERISATION)
    assert reg["attribution"] == "AGR Copyright" and "usage personnel" in reg["licence"]
    assert "redevance" in reg["licence"] and reg["nb_vues"] == 3 and reg["manifeste"] == MANIFESTE
    assert r["compte"]["connecte"] is False and r["connexion_requise"] is True
    assert "agatha_image" in r["images"] and "Voie manuelle" in r["images"] and "agatha_image" in r["suite"]
    assert r["images_du_jour"] == {"telechargees": 0, "plafond": 100, "reste": 100}
    assert routes.fiche.call_count == 1 and routes.manifeste.call_count == 1
    assert not routes.images.called and not routes.connexion.called and not routes.ailleurs.called
    entree = next(e for e in app.journal.entries() if e["id"] == r["journal"])
    assert (entree["source"], entree["operation"], entree["nb_resultats"]) == ("agatha", "naviguer", 1)
    # même registre : fiche et manifeste servis par le cache, toujours une entrée au journal
    r2 = server.archives_naviguer(SOURCE)
    assert r2["depuis_cache"] is True and r2["fenetre"] == {"de": 1, "a": 3} and r2["fin_de_registre"] is True
    assert routes.fiche.call_count == 1 and routes.manifeste.call_count == 1
    assert len(app.journal.entries(source="agatha")) == 2
    assert "hors du manifeste" in server.archives_naviguer(SOURCE, page=9)["erreur"]


def test_manifeste_absent_ou_service_d_images_inattendu(app_compte, routes):
    routes.fiche.respond(200, text="<html>Mirador sans manifeste</html>")
    r = server.archives_naviguer(SOURCE)
    assert f"fiche {ID} inattendue" in r["erreur"] and "Voie manuelle" in r["erreur"]
    # manifeste qui désigne un autre hôte : la garde ne s'y appliquerait pas, donc aucune image n'y est demandée
    routes.fiche.respond(200, text=PAGE)
    routes.manifeste.respond(200, json=_manifeste(hote="images.exemple.org"))
    assert server.agatha_connexion()["connecte"] is True
    r = server.agatha_image(SOURCE, page=1)
    assert "service d'images inattendu" in r["erreur"]
    assert not routes.images.called and not routes.ailleurs.called and _compteur(app_compte) == 0


# ---------------------------------------------------------------------------- garde-fou 1 : session ouverte

def test_sans_session_refus_avant_toute_requete(app_compte, routes):
    r = server.agatha_image(SOURCE, page=2)
    assert r["refus"] == "session_agatha" and r["requetes_emises"] == 0
    assert "agatha_connexion" in r["erreur"] and "Voie manuelle" in r["erreur"]
    assert r["compte"]["connecte"] is False
    assert not routes.calls  # ni fiche, ni manifeste, ni image, ni connexion
    entree = next(e for e in app_compte.journal.entries() if e["id"] == r["journal"])
    assert (entree["source"], entree["operation"], entree["statut"]) == ("agatha", "image", "erreur")
    assert _compteur(app_compte) == 0
    _sans_secret(app_compte, r)


def test_connexion_refusee_ne_vaut_pas_session(app_compte, routes):
    routes.connexion.respond(200, text="Mot de passe incorrect")
    assert server.agatha_connexion()["connecte"] is False
    assert server.agatha_image(SOURCE, page=1)["refus"] == "session_agatha"
    assert not routes.images.called and not routes.fiche.called


def test_garde_de_l_hote_refuse_toute_requete_hors_session(app_compte, routes):
    """Défense en profondeur : même dans le flux d'agatha_image, rien ne part vers i3f.arch.be sans session."""
    with agatha.flux_images(), pytest.raises(agatha.SourceError, match="agatha_connexion"):
        app_compte.http.get(_service(1) + "/full/200,/0/default.jpg", parse="image", use_cache=False)
    assert not routes.images.called and _compteur(app_compte) == 0


# ---------------------------------------------------------------------------- garde-fou 4 : seul agatha_image télécharge

def test_outils_generiques_ne_telechargent_jamais_une_image_agatha(connecte, routes):
    """Session ouverte ou non : archive_image, piece_archiver, archives_planche et un lien direct vers le service
    d'images sont refusés avant la requête (aucun accord demandé pour eux : classe collecte)."""
    appels = [server.archive_image(SOURCE, page=2), server.archive_image(FICHE, page=1),
              server.archive_image(_service(2) + "/full/200,/0/default.jpg"),
              server.archive_image(_service(2) + "/info.json"),
              server.piece_archiver(SOURCE, page=2, type_piece="N", commune="Tournai"),
              server.piece_archiver(_service(2) + "/full/full/0/default.jpg")]
    for r in appels:
        assert "agatha_image" in r["erreur"], r
    assert "erreur" in server.archives_planche(SOURCE, de=1, a=2)
    assert not routes.images.called and _compteur(connecte) == 0
    assert not list(connecte.config.pieces_root.rglob("*.jpg"))


def test_classe_ecriture_accord_a_chaque_telechargement():
    assert outils.OUTILS["agatha_image"] == (outils.RESEAU, outils.ECRITURE)
    assert outils.decision("agatha_image") == outils.ASK and "agatha_image" not in outils.CONDITIONS
    assert outils.branche_ecriture("agatha_image", {"source": SOURCE, "page": 1})
    # les outils génériques restent sans demande d'accord : ils ne téléchargent jamais une image AGATHA
    for nom in ("archive_image", "piece_archiver", "archives_planche", "archives_naviguer"):
        assert outils.OUTILS[nom] == (outils.RESEAU, outils.COLLECTE) and outils.decision(nom) == outils.ALLOW
    assert "agatha_image" not in outils.BUDGET_ENQUETE | outils.GARDE_VIVANTS
    profil = outils.profil_sans_surveillance()["permissions"]
    assert outils.PREFIXE_PLUGIN + "agatha_image" in profil["deny"]
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    demande = next(h for h in hooks if '"ask"' in h["hooks"][0]["command"] and "grep" not in h["hooks"][0]["command"])
    assert "agatha_image" in demande["matcher"] and "agatha_connexion" in demande["matcher"]


def test_refuse_en_campagne_sans_surveillance(connecte, routes):
    connecte.config.ecriture = "interdite"
    r = server.agatha_image(SOURCE, page=1)
    assert r["refus"] == "ecriture_interdite" and not routes.images.called and not routes.fiche.called


# ---------------------------------------------------------------------------- flux connecté : image, Referer, compteur

def test_image_connectee_referer_reserve_au_service_d_images(connecte, routes):
    r = server.agatha_image(SOURCE, page=2, largeur=200)
    assert "erreur" not in r, r
    assert Path(r["chemin_absolu"]).is_file() and r["vue"] == 2 and r["nb_vues"] == 3
    assert r["registre"] == SOURCE and r["fiche"] == FICHE and r["titre_registre"] == NUMERISATION
    assert r["licence"].startswith("AGR Copyright") and "usage personnel" in r["licence"]
    assert "redevance" in r["licence"] and "redevance" in r["suite"]
    assert r["images_du_jour"] == {"telechargees": 1, "plafond": 100, "reste": 99}
    assert r["originale_en_cache"] is False and r["depuis_cache"] is False
    vers_images = [c.request for c in routes.images.calls]
    assert [q.url.path.rsplit(NUMERISATION + "_0_0002.jp2", 1)[1] for q in vers_images] == [
        "/info.json", "/full/200,/0/gray.jpg"]
    assert all(q.headers["Referer"] == agatha.REFERER == "https://agatha.arch.be/viewer" for q in vers_images)
    assert all("cookie" not in q.headers for q in vers_images)  # la session reste sur agatha.arch.be
    autres = [c.request for c in routes.calls if c.request.url.host != agatha.HOTE_IMAGES]
    assert autres and all("referer" not in q.headers for q in autres)
    assert not routes.ailleurs.called
    entree = next(e for e in connecte.journal.entries() if e["id"] == r["journal"])
    assert (entree["source"], entree["operation"], entree["statut"]) == ("agatha", "image", "positif")
    assert FICHE in entree["references"] and entree["parametres"]["vue"] == 2
    # même aperçu : servi par le cache local, aucune requête, rien de compté
    avant = routes.images.call_count
    r2 = server.agatha_image(SOURCE, page=2, largeur=200)
    assert r2["depuis_cache"] is True and routes.images.call_count == avant and _compteur(connecte) == 1
    # ... y compris par archive_image, qui ne demande alors rien au service
    assert Path(server.archive_image(SOURCE, page=2, largeur=200)["chemin_absolu"]).is_file()
    assert routes.images.call_count == avant
    # un autre recadrage est une nouvelle image : comptée
    assert "erreur" not in server.agatha_image(SOURCE, page=2, largeur=300, region="pct:0,0,50,50")
    assert _compteur(connecte) == 2 and routes.images.call_count == avant + 1  # info.json en cache
    _sans_secret(connecte, r, r2)


def test_referer_jamais_suivi_vers_une_autre_destination(connecte, routes):
    """Une redirection du service d'images vers un autre hôte part sans le Referer de la visionneuse."""
    routes.images.mock(side_effect=lambda q: _images(q) if q.url.path.endswith("/info.json") else httpx.Response(
        302, headers={"Location": "https://cdn.exemple.org/vue.jpg"}))
    r = server.agatha_image(SOURCE, page=1, largeur=200)
    assert "erreur" not in r, r
    suivie = routes.ailleurs.calls.last.request
    assert suivie.url.host == "cdn.exemple.org" and "referer" not in suivie.headers


def test_referer_absent_hors_du_flux_agatha(app):
    """Aucun autre chemin du plugin n'envoie cet en-tête : IIIF générique, fiche et manifeste AGATHA."""
    manifeste = "https://iiif.exemple.org/doc/manifest.json"
    with respx.mock() as r:
        r.get(manifeste).respond(200, json={"items": [{"items": [{"items": [{"body": {
            "id": "https://iiif.exemple.org/images/vue.jpg", "type": "Image"}}]}]}]})
        r.get("https://iiif.exemple.org/images/vue.jpg").respond(200, content=_jpeg(),
                                                                  headers={"Content-Type": "image/jpeg"})
        r.get(FICHE).respond(200, text=PAGE)
        r.get(MANIFESTE).respond(200, json=_manifeste())
        assert "erreur" not in server.archive_image(manifeste, page=1)
        assert "erreur" not in server.archives_naviguer(SOURCE)
        assert len(r.calls) == 4 and all("referer" not in c.request.headers for c in r.calls)


# ---------------------------------------------------------------------------- garde-fou 2 : 100 images par jour

def test_plafond_de_100_images_par_jour_persistant(connecte, routes, config):
    jour = connecte.http.jour().isoformat()
    for _ in range(99):
        connecte.cache.incrementer_jour(agatha.COMPTEUR_IMAGES, jour, agatha.PLAFOND_IMAGES)
    r = server.agatha_image(SOURCE, page=1, largeur=200)
    assert "erreur" not in r and r["images_du_jour"] == {"telechargees": 100, "plafond": 100, "reste": 0}
    emises = routes.images.call_count
    # 101e image : refus avant toute requête, y compris vers agatha.arch.be
    total = len(routes.calls)
    r = server.agatha_image(SOURCE, page=2, largeur=200)
    assert r["refus"] == "plafond_images" and "100 images par jour" in r["erreur"] and r["requetes_emises"] == 0
    assert len(routes.calls) == total and routes.images.call_count == emises
    # la garde de l'hôte tient le même compte, même si l'appel a commencé sous le plafond
    with agatha.flux_images(), pytest.raises(agatha.SourceError, match="100 images par jour") as exc:
        connecte.http.get(_service(3) + "/full/200,/0/default.jpg", parse="image", use_cache=False)
    assert exc.value.reessayer_apres and routes.images.call_count == emises
    # info.json n'est pas une image : non compté, mais toujours sous la garde (flux et session)
    with agatha.flux_images():
        connecte.http.get(_service(3) + "/info.json", use_cache=False)
    assert _compteur(connecte) == 100
    # persistant : un serveur redémarré (nouvelle session ouverte) retrouve le compte du jour
    b = server.App(config, sleeper=lambda _: None)
    server.set_app(b)
    assert server.agatha_connexion()["connecte"] is True
    assert server.agatha_image(SOURCE, page=2, largeur=200)["refus"] == "plafond_images"
    assert routes.images.call_count == emises + 1  # le seul info.json ci-dessus
    # le lendemain : compteur remis à zéro
    b.http.jour = lambda: date.today() + timedelta(days=1)
    r = server.agatha_image(SOURCE, page=2, largeur=200)
    assert "erreur" not in r and r["images_du_jour"]["telechargees"] == 1


def test_compteur_hors_du_cache_purgeable(connecte, routes):
    assert "erreur" not in server.agatha_image(SOURCE, page=1, largeur=200)
    server.cache_purger()
    assert _compteur(connecte) == 1


def test_image_en_echec_comptee(connecte, routes):
    """Prudence : une image demandée compte même si le service la refuse."""
    routes.images.mock(side_effect=lambda q: _images(q) if q.url.path.endswith("/info.json")
                       else httpx.Response(403, text="Forbidden"))
    r = server.agatha_image(SOURCE, page=1, largeur=200)
    assert "erreur" in r and r["images_du_jour"]["telechargees"] == 1
    assert connecte.journal.entries(source="agatha")[-1]["statut"] == "erreur"


# ---------------------------------------------------------------------------- pleine résolution et archivage

def test_originale_puis_recadrage_et_archivage_sans_nouvelle_requete(connecte, routes):
    r = server.agatha_image(SOURCE, page=2, originale=True)
    assert "erreur" not in r, r
    assert r["originale_en_cache"] is True and r["images_du_jour"]["telechargees"] == 1
    chemins = [c.request.url.path for c in routes.images.calls]
    assert chemins == [f"/iiif/527/{NUMERISATION}/{NUMERISATION}_0_0002.jp2/full/full/0/default.jpg"]
    assert r["dimensions_originales"] == [400, 280]
    # recadrage local par l'outil générique : aucune requête, aucun accord, rien de compté
    zone = server.archive_image(SOURCE, page=2, region="pct:0,0,50,50", largeur=150)
    assert Path(zone["chemin_absolu"]).is_file() and zone["vue"] == 2
    piece = server.piece_archiver(SOURCE, page=2, type_piece="N", commune="Tournai", annees="1846-1850")
    assert "erreur" not in piece, piece
    assert routes.images.call_count == 1 and _compteur(connecte) == 1
    fichier = Path(piece["chemin_absolu"])
    assert fichier.read_bytes()[:2] == b"\xff\xd8" and "AGATHA" in fichier.name and "p.2" in fichier.name
    # référence et mention conservées dans la note compagnon et dans la réponse
    note = fichier.with_suffix(".md").read_text(encoding="utf-8")
    for attendu in (FICHE, "AGR Copyright", "usage personnel", "redevance", 'depot: "AGATHA"', "vue: 2", MANIFESTE):
        assert attendu in note, attendu
    assert piece["fiche"] == FICHE and piece["vue"] == 2 and piece["nb_vues"] == 3
    assert "usage personnel" in piece["licence"] and piece["citation_suggeree"]["page"] == "vue 2/3"
    alerte = next(x for x in piece["alertes"] if "Archives de l'État" in x)
    assert "redevance" in alerte and "billet" in alerte
    # déjà archivée : rien n'est retéléchargé
    assert server.piece_archiver(SOURCE, page=2)["deja_archivee"] is True and routes.images.call_count == 1
    # une autre vue, non téléchargée, reste refusée à piece_archiver
    assert "agatha_image" in server.piece_archiver(SOURCE, page=3)["erreur"]
    assert routes.images.call_count == 1
    _sans_secret(connecte, r, piece)


# ---------------------------------------------------------------------------- débit, politique, référentiel, rappels

def test_debit_de_3_s_sur_les_deux_hotes(connecte, routes):
    for hote, plafond in (("agatha.arch.be", 100), ("i3f.arch.be", 200)):
        pol = connecte.http.politique.politique(hote)
        assert (pol.categorie, pol.intervalle, pol.plafond_jour) == ("archives", 3.0, plafond), hote
    connecte.sleeps.clear()
    assert "erreur" not in server.agatha_image(SOURCE, page=1, largeur=200)
    # fiche puis manifeste (agatha.arch.be), info.json puis image (i3f.arch.be) : une attente de 3 s par hôte
    assert len([s for s in connecte.sleeps if 2.5 <= s <= 3.0]) >= 2


def test_redirection_de_la_fiche_espacee_comme_une_requete(app, routes):
    """La fiche répond 302 vers la visionneuse : la requête suivie attend aussi les 3 s de l'hôte."""
    routes.fiche.respond(302, headers={"Location": VISIONNEUSE})
    app.sleeps.clear()
    assert server.archives_naviguer(SOURCE)["nb_vues"] == 3
    # horloge figée par le faux sommeil : créneaux réservés à +3 s (redirection) puis +6 s (manifeste)
    assert [round(s) for s in app.sleeps] == [3, 6]


def test_referentiel_et_fiche_du_service(app):
    svc = archives.by_code("AGATHA")
    assert archives.validate() == [] and "agatha_image" in svc["telechargement_encadre"]
    r = server.archives_service(code="AGATHA")
    assert r["telechargement"]["etat"] == "sur_accord"
    assert "agatha_image" in r["telechargement"]["note"] and "Voie manuelle" in r["telechargement"]["note"]


def test_rappel_de_redevance_avant_publication():
    """Garde-fou 5 : /genealogiste:billet et le rédacteur rappellent l'usage personnel d'une image AGATHA."""
    for fichier in ("commands/billet.md", "agents/redacteur.md"):  # le rédacteur sert aussi /genealogiste:recit
        texte = (ROOT / fichier).read_text(encoding="utf-8")
        assert "AGATHA" in texte and "redevance" in texte and "usage personnel" in texte, fichier
    for doc in ("docs/archives-belges.md", "docs/securite.md"):
        texte = (ROOT / doc).read_text(encoding="utf-8")
        assert "Referer" in texte and "i3f.arch.be" in texte and "agatha_image" in texte, doc
