"""Archives nationales d'outre-mer (ANOM) : état civil par le moteur Ligeo (Boscop) de la rediffusion (#429).

Relevé du 7 décembre 2026 depuis le VPS du projet (réponses enregistrées et manifeste daté :
``tests/fixtures/anom/MANIFESTE.json`` ; docs/acces-machine-archives.md) :

- l'ancien domaine ``anom.archivesnationales.culture.gouv.fr/caomec2/`` ne répond plus (délai de connexion
  dépassé les 5 et 7 décembre 2026) : ses URL ``osd.php?…`` sont mortes ;
- ``recherche-anom.culture.gouv.fr`` (portail) oppose un défi Anubis ; le plugin ne l'interroge pas ;
- le formulaire de l'état civil (``recherche-bases-anom.culture.gouv.fr/rediffusion/search/search/form:etatcivilanom``)
  est une application JavaScript configurée par ``window.searchConf`` : moteur
  ``https://search.rediffusion.anom.ligeo-archives.com``, index ``etatcivilanom-…`` ; ses points d'accès JSON
  répondent sans défi :

  - ``GET /<index>/search`` : ``query[noms]``, ``query[prenoms]`` (texte : contient ; suivi d'une espace : nom
    exact), ``query[date_integer_range][0|1]`` (années), ``facet[territoire][0]``, ``facet[commune][0]``,
    ``facet[typeacte][0]`` (valeurs exactes du vocabulaire), ``page``, ``size`` (1 à 99, sinon HTTP 400) ;
    réponse ``{total: {value}, hits: [{id, body}], facets}`` ;
  - ``GET /<index>/facet/commune`` : communes du vocabulaire contenant le texte saisi (10 au plus) ;
  - chaque notice porte un ARK (NAAN 61561), sa notice ``/ark:/61561/<nom>``, sa visionneuse et un manifeste IIIF
    Presentation 2 public (``/rediffusion/search/manifest/ark--61561-<nom>/manifest``), dont les images sont
    servies en IIIF Image (``/iiif/<chemin dao>``) : archives_naviguer, archive_image et piece_archiver le lisent
    comme tout manifeste IIIF.

Couverture (aide du formulaire) : seul l'état civil d'Algérie est indexé aux noms, de 1830 à 1904 ; ailleurs, et
après 1904, recherche par territoire, commune, type d'acte et année (une ligne par registre). Les registres
d'Algérie sont une copie numérique des microfilms du ministère des Affaires étrangères (1967-1972, environ deux
tiers des registres ; actes des autochtones occultés au microfilmage).

Aucun contournement : un défi anti-robot ou un refus HTTP 403 devient le statut structuré ``bloque_antirobot``
(suite manuelle), sans nouvel essai. Noms et prénoms ne partent qu'après la garde des vivants de l'outil
(server.anom_recherche). Les délais de communicabilité du plugin (fr_sources.communicability) s'appliquent à
chaque acte daté : un acte non communicable est écarté du résultat, jamais renvoyé.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from ..http import SourceError
from .base import DAY, SourceContext, envelope, error_envelope, suite_sans_navigateur
from .mnesys import cle

MOTEUR = "https://search.rediffusion.anom.ligeo-archives.com"
INDEX = "etatcivilanom-5c405179-464d-4e07-826e-559fcac458b9"
RECHERCHE = MOTEUR + "/" + INDEX + "/search"
FACETTE_COMMUNE = MOTEUR + "/" + INDEX + "/facet/commune"
SITE = "https://recherche-bases-anom.culture.gouv.fr"
FORMULAIRE = SITE + "/rediffusion/search/search/form:etatcivilanom"
NAAN = "61561"
SOURCE = "anom"
CODE = "ANOM"
RELEVE = "2026-12-07"
TAILLE_PAGE = 20  # le moteur refuse 100 et plus
TERRITOIRE_DEFAUT = "ALGERIE"
INDEX_NOMINATIF = {"ALGERIE": (1830, 1904)}  # aide du formulaire : noms et prénoms seulement pour l'Algérie
# Territoires du vocabulaire et période annoncée par l'aide de chacun (relevé du 7 décembre 2026).
TERRITOIRES = {
    "ALGERIE": (1830, 1923), "CAMBODGE": (1873, 1920), "CAMEROUN": (1916, 1921), "CANADA": (1721, 1759),
    "CAP DE BONNE ESPERANCE": (1782, 1784), "CHINE": (1857, 1862), "COMORES": (1892, 1921),
    "CONGO": (1888, 1921), "COTE D IVOIRE": (1843, 1921), "COTE FRANCAISE DES SOMALIS": (1884, 1919),
    "DAHOMEY": (1889, 1921), "EGYPTE": (1867, 1870), "ETATS-UNIS": (1778, 1805), "GABON": (1845, 1921),
    "GAMBIE": (1845, 1855), "GUADELOUPE": (1639, 1907), "GUINEE": (1867, 1921), "GUYANE": (1677, 1907),
    "HAUTE-VOLTA": (1897, 1921), "ILE DE FRANCE": (1728, 1811), "ILE ROYALE": (1715, 1758),
    "ILES AUSTRALES": (1886, 1906), "ILES DU VENT": (1843, 1906), "ILES GAMBIER": (1886, 1906),
    "ILES MARQUISES": (1843, 1906), "ILES TUAMOTU": (1881, 1906), "ILES-SOUS-LE-VENT": (1898, 1906),
    "INDE": (1676, 1921), "LAOS": (1895, 1919), "LOUISIANE": (1720, 1734), "MADAGASCAR": (1807, 1921),
    "MARTINIQUE": (1662, 1912), "MAURITANIE": (1895, 1921), "MAYOTTE": (1844, 1921), "NIGER": (1901, 1921),
    "NOUVELLE-CALEDONIE": (1855, 1907), "NOUVELLES-HEBRIDES": (1898, 1919), "OUBANGUI-CHARI": (1891, 1921),
    "REUNION": (1704, 1907), "SAINT-BARTHELEMY": (1724, 1905), "SAINT-DOMINGUE": (1666, 1809),
    "SAINT-MARTIN": (1773, 1907), "SAINT-PIERRE-ET-MIQUELON": (1763, 1907), "SAINTE-LUCIE": (1751, 1789),
    "LES SEYCHELLES": (1806, 1807), "SENEGAL": (1724, 1921), "SOUDAN": (1864, 1921), "TCHAD": (1903, 1921),
    "TOUS TERRITOIRES (HOPITAUX)": (1842, 1877), "TURQUIE": (1853, 1856), "INDOCHINE": (1860, 1921),
    "WALLIS-ET-FUTUNA": (1894, 1907),
}
TYPES = {"N": "Naissance", "M": "Mariage", "D": "Décès"}
# type d'acte du moteur -> document des règles de communicabilité (fr_sources.communicability)
DOCUMENTS = {"naissance": "naissance", "mariage": "mariage", "deces": "deces"}
COUVERTURE = ("Index nominatif : état civil d'Algérie, 1830-1904 seulement ; ailleurs et après 1904, recherche par "
              "territoire, commune, type d'acte et année (une ligne par registre). Algérie : copie numérique des "
              "microfilms du ministère des Affaires étrangères (1967-1972, environ deux tiers des registres ; actes "
              "des autochtones occultés au microfilmage). Un registre absent de l'index n'est pas un registre "
              "inexistant.")
VUES = ("Vues : passer le manifeste d'un résultat à archives_naviguer (fenêtre de vues), archive_image (aperçu "
        "puis recadrage) ou piece_archiver (pleine résolution) ; la visionneuse du site demande d'accepter ses "
        "conditions d'utilisation. Réutilisation : libre et gratuite des informations publiques, avec la mention "
        "« Archives nationales d'outre-mer (France) », la date et la référence (page « La réutilisation des "
        "archives » du site des ANOM).")
ANCIEN_DOMAINE = ("Les URL de l'ancien domaine anom.archivesnationales.culture.gouv.fr/caomec2/ (osd.php) ne "
                  "répondent plus depuis décembre 2026 : citer l'ARK du résultat (inventaire de l'arbre : "
                  "anom_migrer_urls).")
_MARQUE = re.compile(r"<[^>]+>")
_ODD = re.compile(r'<odd type="(principal|secondaire)_(nom|prenom)">([^<]*)</odd>')


class FormatAnomError(ValueError):
    """Réponse du moteur de l'ANOM inattendue : points d'accès modifiés, relevé à refaire."""


def _texte(valeur) -> str:
    """Valeur d'un champ du moteur (liste de chaînes, surlignage <mark> compris) en texte simple."""
    if isinstance(valeur, list):
        valeur = " ".join(str(v) for v in valeur if v is not None)
    return " ".join(_MARQUE.sub("", str(valeur or "")).split())


def territoire_officiel(territoire: str) -> str:
    """Valeur exacte du vocabulaire des territoires (« Algérie » -> « ALGERIE ») ; inconnue : erreur."""
    cible = cle(territoire or TERRITOIRE_DEFAUT)
    for t in TERRITOIRES:
        if cle(t) == cible:
            return t
    proches = [t for t in TERRITOIRES if cible and (cible in cle(t) or cle(t) in cible)]
    raise ValueError(f"territoire « {territoire} » inconnu du moteur de l'ANOM"
                     + (f" ; valeurs proches : {proches}" if proches else f" ; valeurs : {sorted(TERRITOIRES)}") + ".")


def _type(type_acte: str) -> str:
    t = (type_acte or "").strip()
    if not t or t.upper() == "NMD":
        return ""
    if t.upper() in TYPES:
        return TYPES[t.upper()]
    return t  # libellé exact du moteur (« Tous actes », « Table annuelle des naissances », « Reconnaissance »…)


def _communes(ctx: SourceContext, territoire: str, commune: str) -> tuple[str, bool]:
    """Commune du vocabulaire (facette du moteur) : forme exacte, comparée sans accents, tirets ni apostrophes ;
    inconnue ou ambiguë : erreur qui liste les valeurs proposées par le moteur."""
    data, cache = ctx.http.get(FACETTE_COMMUNE, params={"query[commune]": commune, "query[territoire]": territoire,
                                                        "size": 10},
                               parse="json", ttl=30 * DAY, source=SOURCE)
    seaux = data.get("buckets") if isinstance(data, dict) else None
    if not isinstance(seaux, list) or not all(isinstance(s, dict) and isinstance(s.get("key"), str) for s in seaux):
        raise FormatAnomError(f"ANOM : facette des communes inattendue (relevé du {RELEVE} à refaire).")
    valeurs = [s["key"] for s in seaux]
    exactes = [v for v in valeurs if cle(v) == cle(commune)]
    if len(exactes) == 1:
        return exactes[0], cache
    if not valeurs:
        raise ValueError(f"Commune « {commune} » inconnue du vocabulaire de l'ANOM pour {territoire}. Essayer le nom "
                         "de l'époque, ou la seconde partie d'un nom composé (« LOU » pour Saint-Louis).")
    raise ValueError(f"Commune « {commune} » : valeur exacte absente du vocabulaire de l'ANOM pour {territoire} ; "
                     f"valeurs proposées : {valeurs}. Reprendre la valeur voulue comme commune.")


def _personnes(body: dict) -> tuple[dict, dict]:
    """(principal, secondaire) : nom et prénoms tels qu'indexés (« [SANS] » = sans nom dans l'index)."""
    lu: dict[tuple[str, str], list[str]] = {}
    for role, champ, valeur in _ODD.findall(str(body.get("data") or "")):
        lu.setdefault((role, champ), []).append(" ".join(valeur.split()))
    out = []
    for role in ("principal", "secondaire"):
        if (role, "nom") in lu or (role, "prenom") in lu:
            p = {"nom": " ".join(lu.get((role, "nom"), [])), "prenoms": " ".join(lu.get((role, "prenom"), []))}
        else:  # repli : liste [nom, prénom…] du champ affiché
            liste = [_texte(x) for x in body.get(role) or []]
            p = {"nom": liste[0], "prenoms": " ".join(liste[1:])} if liste else {}
        out.append({k: v for k, v in p.items() if v})
    return out[0], out[1]


def _resultat(hit: dict) -> dict:
    body = hit.get("body") if isinstance(hit, dict) else None
    nom_ark = _texte((body or {}).get("ark-name")) if isinstance(body, dict) else ""
    if not re.fullmatch(r"[0-9a-f]{32}", nom_ark):
        raise FormatAnomError(f"ANOM : notice sans ARK (relevé du {RELEVE} à refaire).")
    type_acte, commune = _texte(body.get("typeacte")), _texte(body.get("commune"))
    territoire, annee = _texte(body.get("territoire")), _texte(body.get("date_text"))
    principal, secondaire = _personnes(body)
    # vues : dao pour un acte indexé (Algérie), thumbnail pour un registre (dao vide, une vignette par vue)
    vues = [v for v in body.get("dao") or body.get("thumbnail") or [] if isinstance(v, str) and v.startswith("/")]
    nommes = " / ".join(" ".join(x for x in (p.get("nom"), p.get("prenoms")) if x) for p in (principal, secondaire)
                        if p)
    out = {"titre": " — ".join(x for x in (type_acte, f"{commune} ({territoire})" if commune else territoire,
                                           annee, nommes) if x),
           "type_acte": type_acte, "territoire": territoire, "commune": commune, "annee": annee,
           "principal": principal, "secondaire": secondaire,
           "ark": f"ark:/{NAAN}/{nom_ark}", "id_externe": nom_ark, "url": f"{SITE}/ark:/{NAAN}/{nom_ark}",
           "visionneuse": f"{SITE}/rediffusion/search/view/ark:/{NAAN}/{nom_ark}",
           "manifeste": f"{SITE}/rediffusion/search/manifest/ark--{NAAN}-{nom_ark}/manifest",
           "numerise": bool(vues), "nb_vues": len(vues),
           "premiere_vue_iiif": f"{SITE}/iiif{vues[0]}/info.json" if vues else "",
           "registre": _texte((body.get("global_index") or {}).get("root-identifier"))}
    return {k: v for k, v in out.items() if v not in ("", None, {})}


def _communicable(r: dict, aujourdhui: date) -> dict | None:
    """Règle du plugin pour un acte daté de naissance, mariage ou décès ; None : pas de règle applicable."""
    from ..fr_sources import communicability  # import tardif : fr_sources ne dépend pas des sources réseau

    document = DOCUMENTS.get(cle(r.get("type_acte", "")).lower())
    if not document or not re.fullmatch(r"\d{4}", r.get("annee", "")):
        return None
    return communicability(document, date_document=r["annee"], today=aujourdhui)


def _refus_403(exc: SourceError, url: str) -> SourceError:
    """Refus HTTP 403 du serveur (règle administrative, filtre de robots) : traité comme un blocage, sans essai."""
    return SourceError(f"{exc} — refus d'accès traité comme un blocage anti-robot : aucun nouvel essai, aucun "
                       "contournement.", 403, bloque_antirobot=True, protection="refus HTTP 403", url=url,
                       date_detection=datetime.now(UTC).isoformat())


def rechercher(ctx: SourceContext, territoire: str = TERRITOIRE_DEFAUT, nom: str = "", prenom: str = "",
               commune: str = "", type_acte: str = "", annee: int = 0, annee_fin: int = 0, page: int = 1,
               nom_exact: bool = False, personne: str = "", aujourdhui: date | None = None) -> dict:
    """Index de l'état civil de l'ANOM : une page de notices (acte indexé en Algérie, registre ailleurs)."""
    nom, prenom, commune = (" ".join((x or "").split()) for x in (nom, prenom, commune))
    params = {"service": CODE, "territoire": territoire, "nom": nom, "prenom": prenom, "commune": commune,
              "type_acte": type_acte, "annee": annee, "annee_fin": annee_fin, "page": page, "nom_exact": nom_exact}
    extra: dict = {}
    try:
        terr = territoire_officiel(territoire)
        if type(page) is not int or not 1 <= page <= 500:
            raise ValueError("page : entier de 1 à 500.")
        for champ, v in (("annee", annee), ("annee_fin", annee_fin)):
            if type(v) is not int or v and not 1600 <= v <= 2100:
                raise ValueError(f"{champ} : 0 (non précisé) ou année de 1600 à 2100.")
        if annee_fin and (not annee or annee_fin < annee):
            raise ValueError("annee_fin : fin d'intervalle, avec annee <= annee_fin.")
        if any(len(x) > 100 for x in (nom, prenom, commune)):
            raise ValueError("nom, prenom, commune : 100 caractères au plus.")
        if (nom or prenom) and terr not in INDEX_NOMINATIF:
            raise ValueError(f"Index nominatif seulement pour l'Algérie (1830-1904) ; pour {terr}, chercher par "
                             "commune, type_acte et annee (une ligne par registre).")
        if not (nom or prenom or commune or annee):
            raise ValueError("Préciser au moins nom, prenom, commune ou annee (un territoire seul est trop large).")
        debut, fin = annee, annee_fin or annee
        nominatif = INDEX_NOMINATIF.get(terr)
        if (nom or prenom) and nominatif and debut and (debut > nominatif[1] or fin < nominatif[0]):
            extra["avertissement_index"] = (f"Après {nominatif[1]} (et avant {nominatif[0]}), l'index n'est plus "
                                            "nominatif : chercher par commune, type_acte et annee.")
        periode = TERRITOIRES[terr]
        if debut and (fin < periode[0] or debut > periode[1]):
            extra["hors_periode"] = (f"Période annoncée par l'ANOM pour {terr} : {periode[0]}-{periode[1]} ; "
                                     "la recherche est envoyée telle quelle.")
        requete: dict = {"facet[territoire][0]": terr, "page": page, "size": TAILLE_PAGE}
        if nom:
            requete["query[noms]"] = nom + (" " if nom_exact else "")
        if prenom:
            requete["query[prenoms]"] = prenom
        if debut:
            requete.update({"query[date_integer_range][0]": debut, "query[date_integer_range][1]": fin})
        if libelle := _type(type_acte):
            requete["facet[typeacte][0]"] = libelle
        cache_commune = True
        if commune:
            extra["commune_service"], cache_commune = _communes(ctx, terr, commune)
            requete["facet[commune][0]"] = extra["commune_service"]
        try:
            data, cache = ctx.http.get(RECHERCHE, params=requete, parse="json", ttl=DAY, source=SOURCE)
        except SourceError as exc:
            if exc.status == 403 and not exc.bloque_antirobot:
                raise _refus_403(exc, FORMULAIRE) from exc
            raise
        cache = cache and cache_commune
        total = (data.get("total") or {}).get("value") if isinstance(data, dict) else None
        hits = data.get("hits") if isinstance(data, dict) else None
        if type(total) is not int or not isinstance(hits, list):
            raise FormatAnomError(f"ANOM : résultats inattendus (relevé du {RELEVE} à refaire).")
        aujourdhui = aujourdhui or date.today()
        resultats, ecartes = [], 0
        for h in hits:
            r = _resultat(h)
            regle = _communicable(r, aujourdhui)
            if regle is not None and regle.get("communicable") is False:
                ecartes += 1  # acte non communicable : jamais renvoyé, pas même son nom
                continue
            if regle is not None:
                r["communicable"] = regle.get("communicable")
            resultats.append(r)
        facettes = data.get("facets") if isinstance(data.get("facets"), dict) else {}
        for champ in ("commune", "typeacte"):
            seaux = (facettes.get(champ) or {}).get("buckets") or []
            valeurs = [{"valeur": s.get("key"), "nombre": s.get("count")} for s in seaux[:20] if isinstance(s, dict)]
            if valeurs:
                extra.setdefault("repartition", {})[champ] = valeurs
    except (SourceError, ValueError) as exc:
        out = error_envelope(ctx, SOURCE, "recherche", params, exc, personne=personne or None)
        if out.get("statut") == "bloque_antirobot":
            out.update(service=CODE, url_formulaire=FORMULAIRE, suite=suite_sans_navigateur(FORMULAIRE))
        return out
    if ecartes:
        extra["ecartes_communicabilite"] = (f"{ecartes} acte(s) de moins de 75 ans (naissance, mariage) écarté(s) : "
                                            "délai de communicabilité (Code du patrimoine, art. L213-2).")
    suivante = page + 1 if page * TAILLE_PAGE < total else None
    out = envelope(ctx, SOURCE, "recherche", params, resultats, total, cache, personne=personne or None,
                   service=CODE, territoire=terr, page=page, page_suivante=suivante, fin=suivante is None,
                   avertissement=("Index (source dérivée) : vérifier chaque fait sur l'image de l'acte ; les noms "
                                  "sont ceux de l'index, orthographe comprise."),
                   couverture=COUVERTURE, vues=VUES, ancien_domaine=ANCIEN_DOMAINE, releve_le=RELEVE,
                   url_formulaire=FORMULAIRE, **extra)
    if not resultats:
        out["recherche_negative"] = (
            f"Aucune notice dans l'index de l'ANOM ({terr}, page {page}) ; cela ne prouve pas l'absence de l'acte : "
            "registre non microfilmé ou non indexé, orthographe de l'index, acte mal indexé. L'aide de l'ANOM "
            "conseille de relancer avec deux ou trois critères, ou sans le nom (commune et année seules).")
    return out
