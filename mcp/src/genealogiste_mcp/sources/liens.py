"""Sources secondaires sans API ouverte : URL de recherche à ouvrir dans le navigateur de l'utilisateur.

Lecture seule. L'utilisateur colle ensuite le résultat (tool source_collee) pour qu'il soit tracé et exploité.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlencode

from .. import archives, sites_tiers
from ..fr_sources import PISTE_TRANSCRIPTION, RENVOI_INTERNATIONAL, SERIES, SI_FRANCE, next_source_hint
from ..normalize.dates import parse_date
from ..normalize.pays import pays_du_lieu
from ..normalize.places import DEPARTEMENTS, normalize_place
from ..privacy import LIVING_YEARS

# FranceArchives (#427), relevé du 2026-12-04 : article « Débuter une généalogie » (base de noms : recensements de
# 1836 à 1936, matricules de 1867 à 1925, état civil de quelques services) et annuaire des services (1 315 services,
# dont 815 archives municipales ; filtre « Archives municipales » = es_level=level-C). Site derrière un défi JavaScript
# et cookies : liens à ouvrir dans le navigateur, aucun nom envoyé par le plugin.
BASE_DE_NOMS = (1836, 1936)
BASE_DE_NOMS_URL = "https://francearchives.gouv.fr/fr/basedenoms"
ANNUAIRE_MUNICIPALES_URL = "https://francearchives.gouv.fr/fr/services?es_level=level-C"
ARCHIVES_MUNICIPALES_NOTE = ("toutes les communes n'ont pas de service d'archives ; sinon, s'adresser à la mairie "
                             "(collection communale des registres d'état civil) ou aux archives départementales "
                             "(dépôts communaux).")

# Sépultures (#354), relevé du 2026-12-07. Mémoire des hommes : l'ancien domaine (…sga.defense.gouv.fr) présente un
# certificat expiré, le portail répond sur memoiredeshommes.defense.gouv.fr. Archives de Paris, page « Cimetières » :
# registres d'inhumations de 19 des 20 cimetières parisiens en ligne « pour la période 1804 à 1975 (partiellement) »,
# recherche en deux étapes (répertoires annuels, puis registres journaliers) ; registres et bons de concession non
# numérisés. Liens seulement : aucune requête du plugin, aucun nom envoyé.
MEMOIRE_DES_HOMMES_URL = "https://www.memoiredeshommes.defense.gouv.fr/"
INHUMATIONS_PARIS = (1804, 1975)
INHUMATIONS_PARIS_URL = "https://archives.paris.fr/r/216/cimetieres/"
SEPULTURES_OMISES = ("Sites de sépultures non proposés : personne non établie comme décédée (ni decede_vers, ni "
                     f"naissance d'au moins {LIVING_YEARS} ans). Une tombe récente peut nommer un conjoint "
                     "survivant : préciser decede_vers pour une personne décédée.")


def _year(v: str) -> int | None:
    g = parse_date(v) if v else None
    return g.to_dict()["annee_min"] if g else None


def _decede(ne_vers: str, annee_deces: int | None, aujourdhui: date | None = None) -> bool:
    """Personne tenue pour décédée par liens_recherche (#354) : date de décès donnée, ou naissance au plus tard il
    y a LIVING_YEARS ans (seuil et borne haute de privacy.is_living). Sans date, le doute profite au vivant."""
    if annee_deces is not None:
        return True
    g = parse_date(ne_vers) if ne_vers else None
    return bool(g) and (aujourdhui or date.today()).year - g.to_dict()["annee_max"] >= LIVING_YEARS


def sepultures_du_lieu(lieu: str, dep_code: str, commune: str, annee_deces: int | None, nom: str = "",
                       prenom: str = "") -> list[dict]:
    """Sites de sépultures pour une personne décédée (#354), commune de décès ou d'inhumation rappelée ; à Paris,
    registres d'inhumation numérisés des Archives de Paris en tête (source originale, avant les relevés)."""
    france = pays_du_lieu(lieu)["france"] is not False if lieu else True
    out = []
    if dep_code == "75" and (annee_deces is None or INHUMATIONS_PARIS[0] <= annee_deces <= INHUMATIONS_PARIS[1]):
        out.append({"site": "Archives de Paris — registres d'inhumation des cimetières parisiens", "code": "AP",
                    "url": INHUMATIONS_PARIS_URL, "type": "archives", "acces": "libre", "nature": "image",
                    "note": "Source originale : répertoires annuels, puis registres journaliers d'inhumation de 19 "
                            "des 20 cimetières parisiens, 1804-1975 (partiellement) ; date du décès ou de "
                            "l'inhumation, emplacement, âge. Registres et bons de concession : service central "
                            "des cimetières."})
    nationaux = {s["code"] for s in sites_tiers.sites() if "FR" in s["zone"]}
    for entree in sites_tiers.sepultures(dep_code, annee_deces, nom, prenom, france=france):
        if commune and entree["code"] in nationaux:
            entree["commune"] = commune
        out.append(entree)
    return out


def search_links(nom: str, prenom: str = "", ne_vers: str = "", lieu: str = "", decede_vers: str = "") -> dict:
    y = _year(ne_vers)
    dy = _year(decede_vers)
    place = normalize_place(lieu) if lieu else {}
    commune = place.get("commune", "")
    # lieu hors de France (#283) : un département homonyme (Jura, Suisse) ne désigne pas d'AD française
    dep_code = (place.get("departement_code") or "") if pays_du_lieu(lieu)["france"] is not False else ""
    dep = place.get("departement") or ""
    links = []

    def add(site, url, couverture, connexion=False, note=""):
        links.append({"site": site, "url": url, "couverture": couverture, "connexion_requise": connexion,
                      **({"note": note} if note else {})})

    gq = {"go": "1", "nom": nom, "prenom": prenom}
    if commune:
        gq["place__0__"] = commune
    add("Geneanet (arbres et relevés)", "https://www.geneanet.org/fonds/individus/?" + urlencode(gq),
        "arbres en ligne (composite) et relevés d'associations (dérivés)", True,
        "Arbres = pistes ; remonter à l'acte original." + (f" Filtrer la période {y - 5}-{y + 5} dans le formulaire." if y else ""))
    add("FranceArchives (portail national des archives)",
        "https://francearchives.gouv.fr/fr/search?" + urlencode({"q": f"{prenom} {nom} {commune}".strip()}),
        "inventaires des services d'archives, index nominatifs")
    if (y is None or y <= BASE_DE_NOMS[1]) and (dy is None or dy >= BASE_DE_NOMS[0]):
        add("Base de noms FranceArchives", BASE_DE_NOMS_URL,
            "recensements 1836-1936, matricules militaires 1867-1925, état civil de quelques services (index)",
            note=f"Rechercher « {prenom} {nom} » dans le navigateur (défi JavaScript : aucune interrogation par le "
                 "plugin). Index = source dérivée : vérifier sur la liste nominative ou le registre.")
    if dep_code:
        add("Annuaire des archives municipales (FranceArchives)", ANNUAIRE_MUNICIPALES_URL,
            "archives municipales : collection communale des registres, fonds de la commune",
            note=(f"Chercher {commune or 'la commune'} dans l'annuaire ; " if commune else "")
                 + ARCHIVES_MUNICIPALES_NOTE)
    if y is None or y >= 1870 or (dy and dy >= 1914):
        add("Mémoire des hommes (SGA)", MEMOIRE_DES_HOMMES_URL,
            "morts pour la France (14-18, 39-45, Indochine, AFN), JMO, sépultures de guerre",
            note=f"Rechercher « {nom} {prenom} » dans la base « Morts pour la France » adaptée au conflit.")
    add("Grand Mémorial (ministère de la Culture)",
        "https://www.culture.gouv.fr/rechercher-une-publication-du-ministere-de-la-culture/bases-de-donnees/grand-memorial",
        "registres matricules indexés (soldats de 14-18) des AD participantes",
        note="Recherche par nom, prénom, année et lieu de naissance.")
    if dep_code:
        svc = archives.departemental(dep_code)
        if svc and (svc.get("visionneuse") or svc.get("site")):
            add(svc["nom"], svc.get("visionneuse") or svc["site"],
                "état civil, registres paroissiaux, matricules, recensements numérisés",
                note=" ".join(x for x in (svc.get("notes", ""), archives.staleness(svc)) if x))
        else:
            add(f"Archives départementales — {dep} ({dep_code})",
                "https://francearchives.gouv.fr/fr/search?" + urlencode({"q": f"archives départementales {dep}"}),
                "état civil, registres paroissiaux, matricules, recensements numérisés",
                note="Le site des AD est accessible depuis la fiche du service sur FranceArchives.")
    etranger = archives.service_du_pays(pays_du_lieu(lieu)["code"]) if lieu else None
    for lien in (etranger or {}).get("liens", []):  # #420 : moteurs du service national du pays (AGATHA)
        add(lien["site"], lien["url"], lien.get("couverture", ""), lien["connexion_requise"], lien.get("note", ""))
    add("Retronews (presse)", "https://www.retronews.fr/",
        "presse ancienne (complète Gallica)", True, note=f'Rechercher « "{prenom} {nom}" ».')
    if dy and dy >= 1970:
        add("matchID (décès INSEE)", "https://deces.matchid.io/search?" + urlencode({"q": f"{prenom} {nom}"}),
            "décès depuis 1970 — interrogeable directement par l'outil matchid_recherche")
    tiers = sites_tiers_du_lieu(dep_code, y, dy, nom, prenom)
    if _decede(ne_vers, dy):  # #354 : jamais pour une personne qui peut être vivante
        sepultures = {"sepultures": sepultures_du_lieu(lieu, dep_code, commune, dy, nom, prenom),
                      "sepultures_avertissement": sites_tiers.AVERTISSEMENT_SEPULTURES}
    else:
        sepultures = {"sepultures_omises": SEPULTURES_OMISES}
    return {
        "personne": f"{prenom} {nom}".strip(), "liens": links,
        **({"sites_tiers": tiers, "sites_tiers_avertissement": sites_tiers.AVERTISSEMENT} if tiers else {}),
        **sepultures,
        "consigne": ("Ouvrir les liens dans le navigateur (session personnelle de l'utilisateur), "
                     "puis coller le résultat avec l'outil source_collee pour le tracer au journal. "
                     "Ne jamais contourner une authentification ni extraire en masse (CGU)."),
    }


def sites_tiers_du_lieu(dep_code: str, annee_min: int | None = None, annee_max: int | None = None,
                        nom: str = "", prenom: str = "") -> list[dict]:
    """Sites tiers utiles pour un département (#181) : cercles et relevés dont la zone le couvre, puis réseaux
    nationaux de relevés. Les bases thématiques passent par sources_catalogue (theme=...)."""
    if not dep_code:
        return []
    fin = annee_max if annee_max is not None else (annee_min + 100 if annee_min is not None else None)
    locaux = [s for s in sites_tiers.filtrer(dep_code, annee_min=annee_min, annee_max=fin, nationaux=False)
              if s["type"] in ("cercle_departemental", "releves_benevoles", "arbre_collaboratif")]
    nationaux = [s for s in sites_tiers.filtrer(type="releves_benevoles") if "FR" in s["zone"]]
    return [sites_tiers.lien(s, nom, prenom) for s in locaux + nationaux]


DOCS = {"BIRT": "naissance", "CHR": "naissance", "BAPM": "naissance", "MARR": "mariage", "DEAT": "deces",
        "BURI": "deces", "CENS": "recensement"}


def cote_suggestions(fait: str, date: str = "", lieu: str = "") -> dict:
    place = normalize_place(lieu) if lieu else {}
    pays = pays_du_lieu(lieu)
    etranger = archives.service_du_pays(pays["code"]) if pays["france"] is False else None
    if etranger:  # #420 : service national du pays relevé (Archives de l'État en Belgique), sans série française
        return {
            "fait": fait,
            "lieu": place.get("commune") or lieu,
            "pays": pays,
            "service": etranger["nom"],
            "service_archives": archives.service(lieu=lieu, document=DOCS.get(fait.upper(), ""), annee=_year(date)),
            "sources": next_source_hint(fait.upper(), date, lieu),
            "series": {},
            "piste_francaise": PISTE_TRANSCRIPTION,
            "avertissement": f"Lieu hors de France ({pays['nom']}) : aucune cote d'archives départementales "
                             "françaises ni cote du pays ; la recherche se fait par commune, type d'acte et "
                             "période dans les moteurs du service (liens_recherche, archives_registres).",
        }
    if pays["france"] is False:  # #283 : aucune série ni service d'AD hors de France
        return {
            "fait": fait,
            "lieu": place.get("commune") or lieu,
            "pays": pays,
            "service": f"Service d'état civil ou d'archives du lieu ({pays['nom'] or 'pays étranger'}) : "
                       f"{RENVOI_INTERNATIONAL}",
            "service_archives": None,
            "sources": next_source_hint(fait.upper(), date, lieu),
            "series": {},
            "piste_francaise": PISTE_TRANSCRIPTION,
            "avertissement": "Lieu hors de France : aucune cote d'archives départementales françaises ; aucune cote "
                             "n'est proposée pour ce pays.",
        }
    dep_code = place.get("departement_code")
    svc = archives.service(departement=dep_code, document=DOCS.get(fait.upper(), ""),
                           annee=_year(date)) if dep_code in DEPARTEMENTS else None
    out = {
        "fait": fait,
        "lieu": place.get("commune") or lieu,
        "pays": pays,
        "service": (svc["nom"] if svc else "Archives départementales du lieu (département à préciser)"
                    + ("" if pays["france"] else f", {SI_FRANCE}")),
        "service_archives": svc,
        "sources": next_source_hint(fait.upper(), date, lieu),
        "series": SERIES,
        **({"sites_tiers": tiers} if (tiers := sites_tiers_du_lieu(dep_code or "", _year(date))) else {}),
        **({"archives_municipales": {"annuaire": ANNUAIRE_MUNICIPALES_URL, "commune": place.get("commune"),
                                     "note": ARCHIVES_MUNICIPALES_NOTE}} if place.get("commune") else {}),
        "avertissement": "Cotes typiques du cadre de classement : vérifier dans l'inventaire du service.",
    }
    if pays["france"] is None:
        out["pays_a_preciser"] = (f"Pays du lieu inconnu ({pays['detail']}) : les séries ci-dessus ne valent que "
                                  f"{SI_FRANCE} ; préciser le pays ou le département.")
    return out

