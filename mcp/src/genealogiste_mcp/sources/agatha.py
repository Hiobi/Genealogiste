"""Archives de l'État en Belgique : moteur « Sources généalogiques » d'AGATHA (#420, docs/archives-belges.md).

Aucune API publique : le module reprend les points d'accès internes du formulaire public, relevés et qualifiés le
2 décembre 2026 sans compte, à faible débit. Ils peuvent changer sans préavis : toute réponse inattendue est une
erreur explicite, jamais un résultat vide.

- ``POST ajax.php`` ``method=getMunicipalities&term=…&type=CS|PR`` : communes (``CS`` état civil, ``PR``
  registres paroissiaux) ; communes d'avant la fusion de 1977, « Barry (Tournai) » pour une commune fusionnée ;
- ``POST ajax.php`` ``method=getParishFromMunicipality&PLACEPOINT_ID=…`` : paroisses d'une commune ;
- ``POST results/`` (champs du formulaire ``CS_FORM`` ou ``PR_FORM``) : inscrit la recherche dans la session
  (cookie ``PHPSESSID``), puis ``POST ajax.php`` ``method=getResults`` avec le tri et la pagination de la page
  (``pageNumber``, ``pageSize``) : JSON ``{response: {docs, numFound}}`` ;
- ``GET /fr/search/genealogie/{BOOKPART_ID}`` : fiche permanente, redirigée vers la visionneuse Mirador ; la
  page nomme le manifeste (``manifest_path``), avec ou sans session ;
- manifeste : IIIF Presentation 2 public (``attribution: AGR Copyright``), une vue par canvas ;
- ``POST /library/login.php`` (``username``, ``password``, ``app``) : connexion, réponse ``1`` en cas de succès
  (qualifiée avec un compte réel le 2 décembre 2026, #422). Elle n'est lancée que par l'outil
  ``agatha_connexion`` (classe « écriture » : usage d'identifiants, accord demandé), jamais par la recherche ni
  par la lecture d'une fiche ;
- images : IIIF Image API 2 sur ``i3f.arch.be`` (IIPImage, level2), servies seulement avec l'en-tête ``Referer``
  de la visionneuse (403 sinon), que l'on ait une session ou non.

Images (#422) : le service d'images ne vérifie que le ``Referer`` ; le compte obligatoire et le plafond de 100
actes par jour ne sont appliqués que par l'interface du site. Le plugin les applique donc lui-même, par une garde
posée sur l'hôte ``i3f.arch.be`` dans le client HTTP (``installer_garde``), franchie avant chaque requête émise :

1. flux déclaré : seul l'outil ``agatha_image`` (classe « écriture » : accord demandé à chaque appel) ouvre
   ``flux_images`` ; tout autre chemin (archive_image, piece_archiver, archives_planche, lien direct) est refusé
   avant la requête et ne lit que ce qui est déjà en cache ;
2. session ouverte par ``agatha_connexion`` dans cette session du serveur, sinon refus avant toute requête ;
3. au plus ``PLAFOND_IMAGES`` images par jour civil, compteur persistant (table ``compteurs_jour`` du cache,
   jamais purgée, partagée entre serveurs) : toute requête d'image émise compte (aperçu réduit, recadrage,
   vignette, pleine résolution, même en échec) ; ``info.json`` (dimensions, mis en cache 30 jours) ne compte pas
   comme image mais reste soumis à la garde et au plafond de requêtes de l'hôte ;
4. l'en-tête ``Referer`` de la visionneuse n'est ajouté qu'à la requête qui a franchi la garde, donc seulement
   vers ``i3f.arch.be`` : c'est ce qu'envoie la visionneuse d'un utilisateur connecté. Usage personnel ; l'accord
   des Archives de l'État pour cet accès machine n'est pas encore obtenu (docs/archives-belges.md).

Aucun nom de personne n'est envoyé (recherche par commune, type et période). Le mot de passe n'est ni
journalisé, ni mis en cache, ni renvoyé.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from copy import copy
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlsplit

from ..budget import secondes_avant_minuit
from ..cache import Cache
from . import iiif
from .base import DAY, SourceContext, SourceError, envelope, error_envelope
from .mnesys import cle

BASE = "https://agatha.arch.be"
RECHERCHE = BASE + "/fr/search/genealogie/"
AJAX = RECHERCHE + "ajax.php"
RESULTATS = RECHERCHE + "results/"
CONNEXION = BASE + "/library/login.php"
APPLICATION = "/fr/search/genealogie"  # champ « app » du formulaire de connexion
SOURCE = "agatha"
CODE = "AGATHA"
RELEVE = "2026-12-02"
BORNES = {"PR": (1500, 1796), "CS": (1796, 1949)}  # bornes de période acceptées par chaque formulaire
FONDS = {"PR": "registres paroissiaux", "CS": "état civil"}
TYPES = {"N": "1", "M": "2", "D": "3"}  # baptêmes ou naissances, mariages, sépultures ou décès
TAILLE_PAGE = 10  # taille par défaut de la page de résultats (valeurs proposées : 10, 25, 50)
TRI = {"SORT_ON[]": ["SORT_SHOW_ORDER", "SORT_START_YEAR"], "ORDER[]": ["asc", "asc"], "ZINDEX[]": ["3", "4"]}
HOTE_IMAGES = "i3f.arch.be"  # service d'images IIIF (IIPImage) des manifestes AGATHA
REFERER = BASE + "/viewer"  # en-tête envoyé par la visionneuse Mirador du site ; jamais ailleurs qu'à HOTE_IMAGES
PLAFOND_IMAGES = 100  # aide AGATHA : au plus 100 actes téléchargés par jour
COMPTEUR_IMAGES = "agatha:images"  # clé du compteur journalier persistant (table compteurs_jour du cache)
DETENTEUR = "Archives de l'État en Belgique"
USAGE = ("usage personnel seulement ; toute reproduction dans une publication (billet, récit, site, livre) est "
         "soumise à l'autorisation des Archives de l'État et à redevance (tarifs : "
         "https://www.arch.be/news/files/docs/Archives-de-l-Etat_Tarifs.pdf)")  # lien cité, jamais interrogé
VOIE_MANUELLE = ("Voie manuelle : ouvrir la fiche dans le navigateur, se connecter sur agatha.arch.be, télécharger "
                 "la vue depuis la visionneuse (au plus 100 actes par jour, usage personnel), puis fournir le "
                 "fichier à piece_archiver ou media_enregistrer avec la référence (dépôt, registre, vue, URL de la "
                 "fiche).")
IMAGES = ("Images : agatha_connexion (compte personnel, accord demandé), puis agatha_image(source, page) pour "
          f"chaque vue (accord demandé à chaque téléchargement ; au plus {PLAFOND_IMAGES} images par jour, 3 s "
          "entre deux requêtes ; " + USAGE + "). archive_image et piece_archiver ne téléchargent jamais une image "
          "AGATHA : ils relisent la vue déjà téléchargée (piece_archiver : après agatha_image(originale=true)). "
          + VOIE_MANUELLE)
REFUS_FLUX = ("Image AGATHA non téléchargée : seul agatha_image(source=\"AGATHA:<id>\", page=N) télécharge une image "
              "des Archives de l'État (accord de l'utilisateur à chaque appel, session ouverte par agatha_connexion, "
              f"au plus {PLAFOND_IMAGES} images par jour) ; pour archiver la pleine résolution : "
              "agatha_image(…, originale=true), puis piece_archiver, servi par le cache. Aucune requête envoyée. "
              + VOIE_MANUELLE)
REFUS_SESSION = ("Image AGATHA non téléchargée : aucune session AGATHA ouverte dans cette session du serveur. "
                 "Lancer d'abord agatha_connexion (compte personnel GENEALOGISTE_ARCH_BE_USER / "
                 "GENEALOGISTE_ARCH_BE_PASSWORD, accord demandé), puis rappeler agatha_image. Aucune requête "
                 "envoyée. " + VOIE_MANUELLE)
REFUS_PLAFOND = (f"Image AGATHA non téléchargée : plafond de {PLAFOND_IMAGES} images par jour atteint (limite de "
                 "téléchargement publiée par les Archives de l'État, comptée localement). Aucune requête envoyée ; "
                 "reprendre demain.")
_FICHE = re.compile(r"(?:https?://agatha\.arch\.be)?/(?:fr|nl|en|de)/search/genealogie/(\d{1,12})/?", re.I)
SANS_COMPTE = ("Aucun compte AGATHA configuré (facultatif : GENEALOGISTE_ARCH_BE_USER, "
               "GENEALOGISTE_ARCH_BE_PASSWORD).")
NON_CONNECTE = "Compte AGATHA configuré, session non ouverte : agatha_connexion (accord demandé)."
_MANIFESTE = re.compile(r'manifest_path\s*=\s*"(https://agatha\.arch\.be/[^"\s]*/([^/"\s]+)\.json)"')
_FLUX: ContextVar[bool] = ContextVar("genealogiste_agatha_flux_images", default=False)


class FormatAgathaError(ValueError):
    """Réponse d'AGATHA inattendue : points d'accès internes modifiés, relevé à refaire."""


def _client(ctx: SourceContext):
    """Copie du client (cache, session, politique et débit partagés) sans reprise automatique."""
    http = copy(ctx.http)
    http.max_retries = 1
    return http


def _liste(data, champs: tuple[str, ...], quoi: str) -> list[dict]:
    if not isinstance(data, list) or not all(isinstance(x, dict) and all(c in x for c in champs) for x in data):
        raise FormatAgathaError(f"AGATHA : liste des {quoi} inattendue (relevé du {RELEVE} à refaire).")
    return data


def communes(http, terme: str, onglet: str = "CS") -> tuple[list[dict], bool]:
    """Communes proposées pour un début de nom : ``[{label, CURRENT_NAME, PLACEPOINT_ID, PARISHES_ID}]``."""
    data, cache = http.post(AJAX, data={"method": "getMunicipalities", "term": terme, "type": onglet},
                            parse="json", ttl=30 * DAY, source=SOURCE, idempotent=True)
    return _liste(data, ("label", "CURRENT_NAME", "PLACEPOINT_ID"), "communes"), cache


def paroisses(http, placepoint_id: str) -> tuple[list[dict], bool]:
    """Paroisses et autres institutions d'une commune : ``[{PARISH_ID, PLACE_NAME}]``."""
    data, cache = http.post(AJAX, data={"method": "getParishFromMunicipality", "PLACEPOINT_ID": str(placepoint_id)},
                            parse="json", ttl=30 * DAY, source=SOURCE, idempotent=True)
    return _liste(data, ("PARISH_ID", "PLACE_NAME"), "paroisses"), cache


def _sans_rattachement(label: str) -> str:
    """« Barry (Tournai) » -> « Barry » : nom de la commune d'avant la fusion, sans la commune actuelle."""
    return re.sub(r"\s*\([^()]*\)\s*$", "", label)


def choisir_commune(options: list[dict], commune: str) -> dict:
    """Commune du vocabulaire d'AGATHA : libellé exact d'abord (« Tournai », « Barry (Tournai) »), sinon nom
    sans la commune de rattachement ; inconnue ou ambiguë : erreur qui liste les libellés à reprendre."""
    cible = cle(commune)
    exactes = [o for o in options if cle(o["label"]) == cible]
    candidates = exactes or [o for o in options if cle(_sans_rattachement(o["label"])) == cible]
    if len(candidates) == 1:
        return candidates[0]
    libelles = [o["label"] for o in (candidates or options)][:15]
    if not candidates:
        raise ValueError(f"Commune « {commune} » absente du vocabulaire d'AGATHA (communes d'avant la fusion de "
                         "1977)" + (f" ; valeurs proches : {libelles}" if libelles else "")
                         + ". Reprendre un libellé exact comme commune.")
    raise ValueError(f"Commune « {commune} » ambiguë dans AGATHA : {libelles}. Reprendre le libellé exact voulu "
                     "comme commune.")


def _texte(html: str | None) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html or "").split())


def _date(d: dict, prefixe: str) -> str:
    """Date ISO partielle (AAAA, AAAA-MM ou AAAA-MM-JJ) : -1 et 0 signalent un jour ou un mois inconnu."""
    def n(champ: str) -> int:
        v = str(d.get(f"{prefixe}_{champ}") or "")
        return int(v) if v.isdigit() else 0

    annee, mois, jour = n("YEAR"), n("MONTH"), n("DAY")
    if not annee:
        return ""
    return f"{annee:04d}" + (f"-{mois:02d}" + (f"-{jour:02d}" if jour else "") if mois else "")


def _registre(d: dict) -> dict:
    ident = str(d.get("BOOKPART_ID") or "")
    if not ident.isdigit() or not d.get("DESCRIPTION"):
        raise FormatAgathaError(f"AGATHA : registre sans identifiant ou sans type (relevé du {RELEVE} à refaire).")
    debut, fin = _date(d, "START"), _date(d, "END")
    commune = d.get("OLD_MUNICIPALITIES") or d.get("NEW_MUNICIPALITIES") or ""
    paroisse = d.get("FULL_PARISH_NAME") or d.get("PLACE_NAME") or ""
    periode = "-".join(dict.fromkeys(x[:4] for x in (debut, fin) if x))
    out = {"titre": " — ".join(x for x in (d["DESCRIPTION"], commune, paroisse, periode) if x),
           "type_document": d["DESCRIPTION"], "index": str(d.get("ISINDEX")) == "1",
           "commune": commune, "commune_actuelle": d.get("NEW_MUNICIPALITIES") or "", "paroisse": paroisse,
           "bornes": [int(x[:4]) for x in (debut, fin) if x] or None, "date_debut": debut, "date_fin": fin,
           "id_externe": ident, "url": RECHERCHE + ident, "disponible": str(d.get("AVAILABLE")) != "0",
           "remarques": _texte(d.get("FULL_REMARKS") or d.get("NOTES")),
           "modifie_le": d.get("BOOK_LAST_MODIF_DATE") or ""}
    return {k: v for k, v in out.items() if v not in ("", None)}


def _requete(annee: int, annee_fin: int, type_acte: str) -> tuple[str, list[int], dict, str]:
    """(onglet, période envoyée, champs de type, note de troncature) d'une demande."""
    if type(annee) is not int or not BORNES["PR"][0] <= annee <= BORNES["CS"][1]:
        raise ValueError(f"annee : de {BORNES['PR'][0]} à {BORNES['CS'][1]} pour AGATHA (registres paroissiaux "
                         "jusqu'à 1796, état civil ensuite).")
    if type(annee_fin) is not int or (annee_fin and not annee <= annee_fin <= 9999):
        raise ValueError("annee_fin : 0 (année seule) ou fin d'intervalle, de annee à 9999.")
    onglet = "PR" if annee < BORNES["CS"][0] else "CS"
    fin = min(annee_fin or annee, BORNES[onglet][1])
    note = ""
    if annee_fin and annee_fin > fin:
        note = (f"Période limitée à {annee}-{fin} : le formulaire des {FONDS[onglet]} s'arrête en {fin}"
                + (" ; relancer avec annee=1796 pour l'état civil." if onglet == "PR" else "."))
    if type_acte in ("", "NMD"):
        types = {f"TYPEACTES_{onglet}[]": list(TYPES.values())}
    elif type_acte in TYPES:
        types = {f"TYPEACTES_{onglet}[]": [TYPES[type_acte]]}
    elif type_acte == "TD":  # index annuels et décennaux (état civil), tables des registres paroissiaux
        types = {f"TYPEINDEX_{onglet}[]": list(TYPES.values())}
    else:
        raise ValueError("type_acte : N, M, D, NMD ou vide (actes), TD (tables décennales et index) pour AGATHA.")
    return onglet, [annee, fin], types, note


def rechercher(ctx: SourceContext, commune: str, annee: int, type_acte: str = "", page: int = 1,
               personne: str = "", annee_fin: int = 0) -> dict:
    """Registres d'une commune belge pour une année ou un intervalle. Avant 1796 : registres paroissiaux de toutes
    les paroisses de la commune ; à partir de 1796 : état civil. ``personne`` n'est jamais envoyé."""
    type_acte = (type_acte or "").strip().upper()
    commune = " ".join((commune or "").split())
    params = {"service": CODE, "commune": commune, "annee": annee, "type_acte": type_acte, "page": page,
              "annee_fin": annee_fin}
    extra: dict = {}
    try:
        if not 2 <= len(commune) <= 200:
            raise ValueError("commune : nom obligatoire, de 2 à 200 caractères.")
        if type(page) is not int or page < 1:
            raise ValueError("page : entier à partir de 1.")
        onglet, periode, types, note = _requete(annee, annee_fin, type_acte)
        http = _client(ctx)
        options, cache = communes(http, _sans_rattachement(commune), onglet)
        choisie = choisir_commune(options, commune)
        extra.update(fonds=FONDS[onglet], commune_service=choisie["label"])
        if note:
            extra["periode_tronquee"] = note
        formulaire = {f"PLACE_{onglet}": choisie["CURRENT_NAME"], f"PLACEPOINT_ID_{onglet}": choisie["PLACEPOINT_ID"],
                      f"CURRENT_NAME_{onglet}": choisie["CURRENT_NAME"], "WHICH_TAB": onglet, **types,
                      "CHOOSE_DATE_PERIODE": "0" if periode[0] == periode[1] else "1", "exactYear": str(periode[0]),
                      "SHOW_PERIODE": "" if periode[0] == periode[1] else str(periode[1])}
        if onglet == "PR":
            if str(choisie.get("PARISHES_ID")) == "-1":
                raise ValueError(f"« {choisie['label']} » : aucune paroisse rattachée dans AGATHA ; chercher la "
                                 "paroisse dont dépendait le lieu (liens_recherche, moteur Sources généalogiques).")
            liste, cache_paroisses = paroisses(http, choisie["PLACEPOINT_ID"])
            cache = cache and cache_paroisses
            extra["paroisses"] = [p["PLACE_NAME"] for p in liste]
            formulaire["PARISH_ID[]"] = [str(p["PARISH_ID"]) for p in liste]
        # Les résultats dépendent de la session : mis en cache ici, sous la demande complète, pas par le client.
        cle_cache = Cache.key(SOURCE, "registres", formulaire, page, TAILLE_PAGE)
        data = http.cache.get(cle_cache)
        cache = cache and data is not None
        if data is None:
            http.post(RESULTATS, data=formulaire, parse="text", use_cache=False, source=SOURCE, idempotent=True)
            data, _ = http.post(AJAX, data={"method": "getResults", **TRI, "pageNumber": page,
                                            "pageSize": TAILLE_PAGE},
                                parse="json", use_cache=False, source=SOURCE, idempotent=True)
            reponse = data.get("response") if isinstance(data, dict) else None
            if (not isinstance(reponse, dict) or not isinstance(reponse.get("docs"), list)
                    or not str(reponse.get("numFound", "")).isdigit()):
                raise FormatAgathaError(f"AGATHA : résultats inattendus (relevé du {RELEVE} à refaire).")
            data = {"docs": reponse["docs"], "total": int(reponse["numFound"])}
            http.cache.set(cle_cache, data, DAY, SOURCE)
        resultats = [_registre(d) for d in data["docs"]]
        total = data["total"]
    except (SourceError, ValueError) as exc:
        return error_envelope(ctx, SOURCE, "registres", params, exc, personne=personne or None)
    suivante = page + 1 if page * TAILLE_PAGE < total else None
    out = envelope(ctx, SOURCE, "registres", params, resultats, total, cache, personne=personne or None,
                   service=CODE, page=page, page_suivante=suivante, fin=suivante is None, periode=periode,
                   avertissement="Un registre candidat ne prouve pas la présence d'un acte : consulter ses vues.",
                   images=IMAGES, releve_le=RELEVE, **extra)
    if not resultats:
        out["recherche_negative"] = (
            f"Aucun registre renvoyé par AGATHA pour {extra['commune_service']} ({FONDS[onglet]}, "
            f"{periode[0]}-{periode[1]}, page {page}) ; cela ne prouve ni l'absence de l'acte ni celle du registre "
            "(registre non numérisé, classé sous une commune voisine ou une autre paroisse). Élargir la période "
            "(annee_fin), essayer TD (index) ou vérifier la commune d'avant la fusion de 1977.")
    return out


def identifiant(source: str) -> str | None:
    """Identifiant de registre (BOOKPART_ID) d'une URL de fiche AGATHA ou de la forme « AGATHA:213893 »."""
    s = (source or "").strip()
    m = _FICHE.fullmatch(s) or re.fullmatch(r"(?i)agatha:(\d{1,12})", s)
    return m[1] if m else None


def etat_compte(ctx: SourceContext) -> dict:
    """État du compte facultatif, sans requête : session ouverte par agatha_connexion, configuré ou absent."""
    if SOURCE in ctx.sessions:
        return {k: v for k, v in ctx.sessions[SOURCE].items() if k != "journal"}
    configure = bool(ctx.config.arch_be_user or ctx.config.arch_be_password)
    return {"connecte": False, "message": NON_CONNECTE if configure else SANS_COMPTE}


def connexion(ctx: SourceContext) -> dict:
    """Connexion facultative du compte AGATHA de l'utilisateur (GENEALOGISTE_ARCH_BE_USER / _PASSWORD) :
    ``{connecte, message}``, sans requête si le compte est absent ou incomplet. Une seule tentative par session du
    serveur, réussie ou non (aucun essai répété de mot de passe) ; la session tient au cookie gardé en mémoire par
    le client HTTP."""
    utilisateur, mot_de_passe = ctx.config.arch_be_user, ctx.config.arch_be_password
    if not utilisateur and not mot_de_passe:
        return {"connecte": False, "message": SANS_COMPTE}
    if SOURCE in ctx.sessions:
        return ctx.sessions[SOURCE]
    if not utilisateur or not mot_de_passe:
        etat = {"connecte": False, "message": "Compte AGATHA incomplet : définir GENEALOGISTE_ARCH_BE_USER et "
                                              "GENEALOGISTE_ARCH_BE_PASSWORD (ou aucun des deux)."}
    else:
        def masque(texte: str) -> str:
            for secret in (mot_de_passe, utilisateur):
                texte = texte.replace(secret, "***")
            return texte

        try:
            reponse, _ = _client(ctx).post(
                CONNEXION, data={"username": utilisateur, "password": mot_de_passe, "app": APPLICATION},
                parse="text", use_cache=False, source=SOURCE)
            ok = reponse.strip() == "1"
            message = "Session AGATHA ouverte." if ok else (
                "Connexion AGATHA refusée : " + (masque(_texte(reponse))[:200] or "réponse vide") + " Vérifier le "
                "compte sur agatha.arch.be ; aucun nouvel essai avant le redémarrage du serveur.")
        except SourceError as exc:
            ok, message = False, "Connexion AGATHA impossible : " + masque(str(exc))[:300]
        etat = {"connecte": ok, "message": message}
        etat["journal"] = ctx.journal.add(source=SOURCE, operation="connexion", parametres={"compte": "configuré"},
                                          statut="positif" if ok else "erreur", resume=message,
                                          references=[CONNEXION])
    ctx.sessions[SOURCE] = etat
    return etat


def _manifeste(ctx: SourceContext, ident: str) -> tuple[dict, str, bool]:
    """(manifeste IIIF, son adresse, servi par le cache) du registre ``ident`` : l'adresse est lue dans la page
    de la fiche (``manifest_path``), le manifeste est public. Deux à trois requêtes vers agatha.arch.be la première
    fois (fiche, redirection, manifeste), aucune ensuite pendant 30 jours ; jamais vers le service d'images."""
    if not str(ident).isdigit():
        raise ValueError("Identifiant de registre AGATHA attendu (nombre, ou URL de la fiche).")
    http = _client(ctx)
    cle_cache = Cache.key(SOURCE, "manifeste", str(ident))
    url = http.cache.get(cle_cache)
    cache = url is not None
    if url is None:
        html, _ = http.get(RECHERCHE + str(ident), parse="text", use_cache=False, source=SOURCE)
        m = _MANIFESTE.search(html)
        if not m:
            raise FormatAgathaError(f"AGATHA : fiche {ident} inattendue (manifeste de la visionneuse absent ; "
                                    f"relevé du {RELEVE} à refaire). " + VOIE_MANUELLE)
        url = m[1]
        http.cache.set(cle_cache, url, 30 * DAY, SOURCE)
    data, cache_manifeste = http.get(url, parse="json", ttl=30 * DAY, source=SOURCE)
    if not isinstance(data, dict) or not iiif.canvases(data):
        raise FormatAgathaError(f"AGATHA : manifeste du registre {ident} inattendu (aucune vue IIIF ; relevé du "
                                f"{RELEVE} à refaire). " + VOIE_MANUELLE)
    return data, url, cache and cache_manifeste


def _registre_manifeste(data: dict, ident: str, url: str) -> dict:
    attribution = iiif._label(data.get("attribution"))
    return {"titre": iiif._label(data.get("label")) or f"Registre AGATHA {ident}", "id_externe": str(ident),
            "url": RECHERCHE + str(ident), "numerisation": url.rsplit("/", 1)[-1].removesuffix(".json"),
            "manifeste": url, "attribution": attribution, "licence": licence(attribution)}


def licence(attribution: str = "") -> str:
    """Mention conservée avec toute image AGATHA (note de la pièce, réponse des outils)."""
    return f"{attribution or DETENTEUR} — {USAGE}"


def _canvas(data: dict) -> list[str]:
    liste = ((data.get("sequences") or [{}])[0].get("canvases") if "sequences" in data else data.get("items")) or []
    return [iiif._id(c) for c in liste]


def naviguer(ctx: SourceContext, ident: str, page: int = 0, pas: int = 20) -> dict:
    """Fenêtre de vues d'un registre AGATHA, comme pour un manifeste IIIF (numéro, canvas, service d'image), avec
    l'état du compte. Aucune requête vers le service d'images, aucune connexion."""
    data, url, cache = _manifeste(ctx, ident)
    res = iiif.fenetre_manifeste(data, page, pas, cache)
    canvas = _canvas(data)
    for v in res["vues"]:
        v["canvas"] = canvas[v["vue"] - 1] if v["vue"] <= len(canvas) else ""
    compte = etat_compte(ctx)
    res.update(mode="agatha:manifeste", service=CODE,
               registre={**_registre_manifeste(data, ident, url), "nb_vues": res["nb_vues"]},
               connexion_requise=not compte["connecte"], compte=compte, images=IMAGES,
               images_du_jour=images_du_jour(ctx),
               suite=("Titre, commune et période du registre : résultat d'archives_registres(service=\"AGATHA\"). "
                      f"Lire une vue : agatha_image(\"AGATHA:{ident}\", page=N) après agatha_connexion (accord "
                      "demandé) ; sinon voie manuelle (images)."))
    return res


def resoudre_vue(ctx: SourceContext, ident: str, page: int = 0) -> dict:
    """Localisation d'une vue (forme de ``iiif.resoudre_vue``) : service d'image, vue, registre, fiche permanente
    et mention de réutilisation. Ne contacte que agatha.arch.be (manifeste public)."""
    if page < 0:
        raise iiif.IiifError("page : numéro de vue à partir de 1 (0 = première vue).")
    data, url, _ = _manifeste(ctx, ident)
    vue = iiif.vue_manifeste(data, url, page)
    service = vue.get("service") or ""
    if urlsplit(service).scheme != "https" or urlsplit(service).hostname != HOTE_IMAGES:
        raise FormatAgathaError(f"AGATHA : service d'images inattendu pour le registre {ident} (attendu : "
                                f"https://{HOTE_IMAGES} ; relevé du {RELEVE} à refaire). " + VOIE_MANUELLE)
    reg = _registre_manifeste(data, ident, url)
    loc = iiif.VueResolue("agatha", service_iiif=service, vue=vue["vue"], nb_vues=vue["nb_vues"],
                          titre_registre=reg["titre"], licence=reg["licence"], depot=CODE).localisation()
    loc.update(manifeste=url, fiche=reg["url"], libelle=vue.get("libelle", ""), attribution=reg["attribution"],
               url_originale=service + "/full/full/0/default.jpg")  # adresse déclarée par le manifeste
    return loc


# ---------------------------------------------------------------------------- images : garde de l'hôte i3f.arch.be

@contextmanager
def flux_images() -> Iterator[None]:
    """Flux connecté d'agatha_image : seule portée où une requête vers le service d'images peut partir."""
    jeton = _FLUX.set(True)
    try:
        yield
    finally:
        _FLUX.reset(jeton)


def session_ouverte(ctx: SourceContext) -> bool:
    return bool((ctx.sessions.get(SOURCE) or {}).get("connecte"))


def images_du_jour(ctx: SourceContext) -> dict:
    """Décompte local des images AGATHA du jour civil, sans requête."""
    try:
        n = int(ctx.http.cache.compteurs_jour(ctx.http.jour().isoformat()).get(COMPTEUR_IMAGES, 0))
    except Exception:  # noqa: BLE001 — cache indisponible : la garde tranchera à la requête
        n = 0
    return {"telechargees": n, "plafond": PLAFOND_IMAGES, "reste": max(0, PLAFOND_IMAGES - n)}


def installer_garde(ctx: SourceContext) -> None:
    """Pose la garde des images AGATHA sur le client HTTP : toute requête vers ``HOTE_IMAGES``, d'où qu'elle
    vienne (outil générique, lien direct, redirection), la franchit juste avant l'envoi."""
    def garde(requete) -> None:
        if not _FLUX.get():
            raise SourceError(REFUS_FLUX)
        if not session_ouverte(ctx):
            raise SourceError(REFUS_SESSION)
        if not requete.url.path.endswith("/info.json"):  # toute image demandée compte, même en échec
            if ctx.http.cache.incrementer_jour(COMPTEUR_IMAGES, ctx.http.jour().isoformat(), PLAFOND_IMAGES) is None:
                raise SourceError(REFUS_PLAFOND, reessayer_apres=secondes_avant_minuit())
        requete.headers["Referer"] = REFERER  # cette requête seulement : jamais une autre destination

    ctx.http.gardes_hote[HOTE_IMAGES] = garde


def image(ctx: SourceContext, media_dir: Path, source: str, page: int = 0, region: str = "full",
          largeur: int = iiif.PREVIEW_WIDTH, gris: bool = True, originale: bool = False) -> dict:
    """Télécharge une vue d'un registre AGATHA dans le flux connecté et plafonné (docstring du module) et renvoie
    l'aperçu à lire. ``originale`` : télécharge une fois la pleine résolution dans le cache des originales (une
    image comptée) ; aperçus, recadrages et piece_archiver s'en servent ensuite sans requête. Sinon : aperçu ou
    recadrage à la largeur demandée par l'Image API (une image comptée par appel non servi par le cache).
    Refus avant toute requête sans session ou plafond atteint. Chaque appel est tracé au journal."""
    params = {"source": source, "page": page, "region": region, "largeur": largeur, "originale": originale}

    def refus(code: str, message: str) -> dict:
        jid = ctx.journal.add(source=SOURCE, operation="image", parametres=params, statut="erreur", resume=message)
        return {"erreur": message, "refus": code, "service": CODE, "compte": etat_compte(ctx),
                "images_du_jour": images_du_jour(ctx), "journal": jid, "requetes_emises": 0}

    ident = identifiant(source)
    if not ident:
        return refus("source", "source : fiche AGATHA (https://agatha.arch.be/fr/search/genealogie/<id>) ou "
                               "« AGATHA:<id> », avec page = numéro de vue (archives_naviguer liste les vues).")
    if not session_ouverte(ctx):
        return refus("session_agatha", REFUS_SESSION)
    if not images_du_jour(ctx)["reste"]:
        return refus("plafond_images", REFUS_PLAFOND)
    flux = replace(ctx, http=_client(ctx))  # mêmes session, cache, garde et débit ; aucune reprise automatique
    with flux_images():
        try:
            loc = iiif.resoudre_vue(flux, source, page)
            if originale:
                iiif.full_image(flux, source, loc)
        except (SourceError, ValueError, OSError) as exc:  # IiifError et FormatAgathaError : ValueError
            out = error_envelope(ctx, SOURCE, "image", params, exc)
            return {**out, "service": CODE, "images_du_jour": images_du_jour(ctx)}
        out = iiif.fetch(flux, media_dir, source, page, region, largeur, gris)
    if "erreur" in out:
        out["journal_agatha"] = ctx.journal.add(source=SOURCE, operation="image", parametres=params, statut="erreur",
                                                resume=str(out["erreur"])[:500])
        return {**out, "service": CODE, "images_du_jour": images_du_jour(ctx)}
    res = iiif.sortie_minimale(ctx, out, True)
    res.update(service=CODE, registre=f"{CODE}:{ident}", fiche=out.get("fiche"),
               titre_registre=out.get("titre_registre"), libelle=out.get("libelle"),
               licence=out.get("licence"), originale_en_cache=iiif.originale_en_cache(ctx, loc),
               images_du_jour=images_du_jour(ctx))
    res["journal"] = ctx.journal.add(
        source=SOURCE, operation="image", parametres={**params, "vue": out.get("vue")}, statut="positif",
        resume=f"{out.get('titre_registre') or res['registre']}, vue {out.get('vue')}",
        references=[x for x in (out.get("fiche"), out.get("url_image")) if x], cache=bool(out.get("depuis_cache")))
    res["consigne"] = iiif.CONSIGNE_LIRE
    res["suite"] = ("Recadrer : archive_image(source, page, region=…) sans nouveau téléchargement si l'originale est "
                    "en cache (originale_en_cache), sinon agatha_image(…, region=…). Archiver : "
                    "agatha_image(…, originale=true) puis piece_archiver(source, page, …). " + USAGE[0].upper()
                    + USAGE[1:] + ".")
    return {k: v for k, v in res.items() if v not in (None, "")}
