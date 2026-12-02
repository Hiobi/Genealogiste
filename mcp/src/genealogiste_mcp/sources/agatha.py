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
- ``GET /fr/search/genealogie/{BOOKPART_ID}`` : fiche permanente, redirigée vers la visionneuse Mirador, qui
  demande une connexion pour afficher les images ;
- ``POST /library/login.php`` (``username``, ``password``, ``app``) : connexion facultative, réponse ``1`` en cas
  de succès. Non qualifiée en réel (aucun compte) : testée sur réponses simulées seulement. Elle n'est lancée que
  par l'outil ``agatha_connexion`` (classe « écriture » : usage d'identifiants, accord demandé), jamais par la
  recherche ni par la lecture d'une fiche.

Aucun nom de personne n'est envoyé (recherche par commune, type et période). Les images ne sont pas téléchargées :
la visionneuse n'est pas qualifiée ; la voie reste manuelle (``VOIE_MANUELLE``). Le mot de passe n'est ni
journalisé, ni mis en cache, ni renvoyé.
"""

from __future__ import annotations

import re
from copy import copy

from ..cache import Cache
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
MARQUE_CONNEXION = "Veuillez vous connecter"
VOIE_MANUELLE = ("Images non téléchargées par le plugin (visionneuse Mirador non qualifiée, compte obligatoire) : "
                 "ouvrir la fiche dans le navigateur, se connecter sur agatha.arch.be, télécharger la vue depuis la "
                 "visionneuse (au plus 100 actes par jour, usage personnel), puis fournir le fichier à "
                 "piece_archiver ou media_enregistrer avec la référence (dépôt, registre, vue, URL de la fiche).")
_FICHE = re.compile(r"(?:https?://agatha\.arch\.be)?/(?:fr|nl|en|de)/search/genealogie/(\d{1,12})/?", re.I)
SANS_COMPTE = ("Aucun compte AGATHA configuré (facultatif : GENEALOGISTE_ARCH_BE_USER, "
               "GENEALOGISTE_ARCH_BE_PASSWORD).")
NON_CONNECTE = "Compte AGATHA configuré, session non ouverte : agatha_connexion (accord demandé)."
_MANIFESTE = re.compile(r'manifest_path\s*=\s*"[^"]*/([^/"]+)\.json"')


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
                   images=VOIE_MANUELLE, releve_le=RELEVE, **extra)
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


def fiche(ctx: SourceContext, ident: str) -> dict:
    """Fiche permanente d'un registre : état de la visionneuse (connexion demandée ou non) et voie manuelle.
    Forme compatible avec archives_naviguer ; aucune vue n'est listée ni téléchargée (visionneuse non qualifiée)."""
    if not str(ident).isdigit():
        raise ValueError("Identifiant de registre AGATHA attendu (nombre, ou URL de la fiche).")
    http = _client(ctx)
    url = RECHERCHE + str(ident)
    html, _ = http.get(url, parse="text", use_cache=False, source=SOURCE)
    manifeste = _MANIFESTE.search(html)
    if not manifeste and "Mirador" not in html:
        raise FormatAgathaError(f"AGATHA : fiche {ident} inattendue (visionneuse absente ; relevé du {RELEVE} à "
                                "refaire).")
    demandee = MARQUE_CONNEXION in html
    return {"mode": "agatha:fiche", "service": CODE,
            "registre": {"titre": f"Registre AGATHA {ident}", "id_externe": str(ident), "url": url,
                         "numerisation": manifeste[1] if manifeste else None},
            "vues": [], "fenetre": {}, "nb_vues": None, "fin_de_registre": None, "vue_suivante": None,
            "depuis_cache": False, "connexion_requise": demandee,
            "compte": etat_compte(ctx), "images": VOIE_MANUELLE,
            "suite": ("Titre, commune et période du registre : résultat d'archives_registres(service=\"AGATHA\"). "
                      "Vues : navigateur de l'utilisateur (voie manuelle), puis piece_archiver avec le fichier.")}
