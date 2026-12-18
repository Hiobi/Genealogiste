"""Annuaire de l'administration (service-public.gouv.fr, DILA, Licence Ouverte) : coordonnées officielles d'une
mairie ou d'un service départemental d'archives (#476).

Une requête ne porte qu'un code de commune, un nom de commune ou un numéro de département : aucune donnée de
personne. L'adresse électronique rendue est celle que le service publie ; elle n'est jamais devinée ni complétée."""

from __future__ import annotations

import json
import re

from ..courrier.smtp import adresse_valide
from .base import DAY, SourceContext, envelope, error_envelope

API = ("https://api-lannuaire.service-public.fr/api/explore/v2.1/catalog/datasets/api-lannuaire-administration/"
       "records")
CHAMPS = ("id,nom,pivot,adresse_courriel,telephone,site_internet,formulaire_contact,code_insee_commune,"
          "url_service_public,date_modification_datetime,adresse,plage_ouverture")
TYPES = {"mairie": "mairie", "archives": "ad"}  # catégorie du répertoire -> type_service_local de l'annuaire
# préfixe du nom, pour borner la recherche ; « Archives de Paris » est aussi de type ad : le type fait foi ensuite
PREFIXES = {"mairie": "Mairie", "archives": "Archives"}


def _liste(brut) -> list[dict]:
    """Champ de l'annuaire livré comme texte JSON (liste d'objets) ; liste vide s'il est absent ou illisible."""
    try:
        valeur = json.loads(brut) if isinstance(brut, str) else brut
    except ValueError:
        return []
    return [x for x in valeur or [] if isinstance(x, dict)] if isinstance(valeur, list) else []


def _texte(valeur) -> str:
    return " ".join(str(valeur or "").split())


def _litteral(valeur: str) -> str:
    """Littéral de chaîne ODSQL : guillemets et barres obliques inverses retirés, jamais échappés."""
    return '"' + re.sub(r'["\\]', " ", _texte(valeur))[:80] + '"'


def _adresse(blocs: list[dict]) -> str:
    b = next((x for x in blocs if x.get("type_adresse") == "Adresse postale"), None) or (blocs[0] if blocs else {})
    voie = " ".join(_texte(b.get(k)) for k in ("complement1", "complement2", "numero_voie", "service_distribution"))
    ville = f"{_texte(b.get('code_postal'))} {_texte(b.get('nom_commune'))}"
    return ", ".join(x for x in (_texte(voie), _texte(ville)) if x)


def _horaires(plages: list[dict]) -> list[str]:
    out = []
    for p in plages[:14]:
        debut, fin = _texte(p.get("nom_jour_debut")), _texte(p.get("nom_jour_fin"))
        jours = debut if fin in ("", debut) else f"{debut} au {fin}"
        heures = [f"{_texte(p.get(f'valeur_heure_debut_{i}'))[:5]}-{_texte(p.get(f'valeur_heure_fin_{i}'))[:5]}"
                  for i in (1, 2) if p.get(f"valeur_heure_debut_{i}")]
        if jours and heures:
            out.append(f"{jours} : {', '.join(heures)}" + (f" ({c})" if (c := _texte(p.get('commentaire'))) else ""))
    return out


def _fiche(r: dict, categorie: str) -> dict:
    courriels = []
    for brut in re.split(r"[;,\s]+", r.get("adresse_courriel") or ""):
        try:
            adresse = adresse_valide(brut)[1]
        except ValueError:
            continue
        if adresse.lower() not in (c.lower() for c in courriels):
            courriels.append(adresse)
    site = next((_texte(x.get("valeur")) for x in _liste(r.get("site_internet")) if x.get("valeur")), "")
    nom = re.sub(r"\s+-\s+", " - ", _texte(r.get("nom")))
    return {"source": "annuaire", "id_externe": r.get("id") or "", "titre": nom, "nom": nom, "categorie": categorie,
            "courriels": courriels,
            "telephones": [t for x in _liste(r.get("telephone")) if (t := _texte(x.get("valeur")))],
            "site": site, "formulaire": _texte(r.get("formulaire_contact")), "adresse": _adresse(_liste(r.get("adresse"))),
            "horaires": _horaires(_liste(r.get("plage_ouverture"))),
            "code_insee": _texte(r.get("code_insee_commune")), "url": _texte(r.get("url_service_public")),
            "modifie_le": _texte(r.get("date_modification_datetime"))[:10]}


def rechercher(ctx: SourceContext, categorie: str, commune: str = "", code_insee: str = "", departement: str = "",
               limite: int = 5) -> dict:
    """Fiches de l'annuaire pour une mairie (``code_insee`` ou ``commune``, ``departement`` pour départager) ou
    pour les archives départementales (``departement``)."""
    commune, code_insee, departement = _texte(commune), _texte(code_insee).upper(), _texte(departement).upper()
    params = {k: v for k, v in (("categorie", categorie), ("commune", commune), ("code_insee", code_insee),
                                ("departement", departement)) if v}
    if categorie not in TYPES:
        return {"erreur": "categorie : mairie | archives (l'annuaire de l'administration ne couvre ni les paroisses "
                          "ni les services privés : relever l'adresse sur le site officiel du service, puis "
                          "repertoire_enregistrer)."}
    if code_insee and not re.fullmatch(r"\d[\dAB]\d{3}", code_insee):
        return {"erreur": "code_insee : cinq caractères attendus (ex. 59574 ; geo_commune le donne)."}
    if departement and not re.fullmatch(r"\d[\dAB]\d?", departement):
        return {"erreur": "departement : numéro attendu (ex. 59, 2A, 974)."}
    conditions = [f"startswith(nom, {_litteral(PREFIXES[categorie])})"]
    if categorie == "archives":
        if not departement:
            return {"erreur": "departement requis pour les archives départementales (ex. 55)."}
        conditions.append(f"startswith(code_insee_commune, {_litteral(departement)})")
    elif code_insee:
        conditions.append(f"code_insee_commune = {_litteral(code_insee)}")
    elif commune:
        conditions.append(f"search(nom, {_litteral(commune)})")
        if departement:
            conditions.append(f"startswith(code_insee_commune, {_litteral(departement)})")
    else:
        return {"erreur": "code_insee ou commune requis pour une mairie (code_insee de préférence : geo_commune)."}
    try:
        data, cached = ctx.http.get(API, params={"where": " and ".join(conditions), "select": CHAMPS, "limit": "50"},
                                    ttl=30 * DAY, source="annuaire")
    except Exception as exc:  # noqa: BLE001
        return error_envelope(ctx, "annuaire", "services", params, exc)
    resultats = data.get("results") if isinstance(data, dict) else None
    fiches = []
    for r in resultats if isinstance(resultats, list) else []:
        # la recherche plein texte de l'annuaire est approximative : le type déclaré du service fait foi
        if isinstance(r, dict) and any(p.get("type_service_local") == TYPES[categorie] for p in _liste(r.get("pivot"))):
            fiches.append(_fiche(r, categorie))
    fiches = fiches[:max(1, min(int(limite or 5), 20))]
    return envelope(ctx, "annuaire", "services", params, fiches, len(fiches), cached,
                    note="Coordonnées publiées par l'Annuaire de l'administration (service-public.gouv.fr, DILA) : "
                         "source officielle, datée par modifie_le. Une adresse absente n'est jamais devinée : voir "
                         "site et formulaire.")
