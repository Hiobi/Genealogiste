"""Formulaires de recherche Mnesys Expo (éditeur Naoned) : lecture du formulaire public d'un service (#128).

Chaque service expose ``/search/form/<uuid>`` (HTML serveur) puis ``/search/results`` (GET). Les indices des champs
diffèrent d'un site à l'autre (``2-date``, ``4-date``, ``date``) et le vocabulaire des communes aussi
(« NEVERS », « Delle (Territoire de Belfort, France) », « Lamentin (Le) »). Plutôt que de recopier ces détails dans
le référentiel, le formulaire est lu (une requête, en cache) : nom des champs, communes proposées, typologies.
Relevés des 18 novembre 2026 : docs/releves-archives-2026-11-18.md. Aucun nom de personne n'est envoyé.
"""

from __future__ import annotations

import json
import re

from ..normalize.names import strip_accents

# type_acte -> clé du formulaire dédié (REC : recensements de population, relevés du 28 novembre 2026, #392)
TYPES_FONDS = {"RM": "matricules", "SUCC": "successions", "REC": "recensements", "CAD": "cadastre"}

ARTICLES = ("LE", "LA", "LES", "L")
# qualificatifs d'une commune ancienne ou absorbée : à départager seulement si aucune autre forme
_ANCIENNE = re.compile(r"jusqu|ancienne|absorb|fusionn", re.I)
# typologie (option du formulaire, en minuscules sans accent) -> types d'acte du plugin
_TYPOLOGIE = (
    (re.compile(r"\btables?\b"), "TD"),
    (re.compile(r"publication"), ""),  # publications de mariage : ni M ni filtre
    (re.compile(r"naissance|bapteme"), "N"),
    (re.compile(r"mariage"), "M"),
    (re.compile(r"deces|sepulture"), "D"),
)


class FormulaireError(ValueError):
    """Formulaire Mnesys non reconnu : la recherche ne peut pas être construite."""


def cle(texte: str) -> str:
    """Forme de comparaison d'un nom de commune : sans accents, capitales, tirets et apostrophes en espaces."""
    s = strip_accents(texte or "").upper().replace("-", " ").replace("_", " ").replace("'", " ").replace("’", " ")
    return " ".join(s.split())


_NIVEAU = re.compile(r"(.*?)(?:\s*,\s*|\s+)(commune|canton|arrondissement)\s*", re.I)


def _base(option: str) -> tuple[str, str]:
    """(nom sans qualificatif, qualificatif) ; « Lamentin (Le) » devient « Le Lamentin ». Niveau administratif
    en suffixe : « Lons-le-Saunier, commune » (AD39), « FERTE-ALAIS (LA) Commune », « ARPAJON Canton » (AD91)."""
    niveau = _NIVEAU.fullmatch(option)
    if niveau and niveau[1]:
        nom, qualif = _base(niveau[1])
        return nom, " ; ".join(q for q in (qualif, niveau[2].lower()) if q)
    m = re.fullmatch(r"(.*?)\s*\(([^()]*)\)\s*", option)
    if not m:
        return option, ""
    nom, qualif = m[1], m[2]
    if cle(qualif) in ARTICLES:
        return f"{qualif} {nom}", ""
    article = re.fullmatch(r"(.*?)\s*\(([^()]*)\)", nom)  # « Andelys (Les) (Eure, France) » (AD27)
    if article and cle(article[2]) in ARTICLES:
        return f"{article[2]} {article[1]}", qualif
    return nom, qualif


def _sans_bureau(texte: str) -> str:
    """« BUREAU DE DELLE » -> « DELLE » (bureaux de l'enregistrement, AD69 et AD90) ; « BUREAU DE RECRUTEMENT
    D AMIENS » -> « AMIENS » (AD80), « SUBDIVISION DE TOURS » -> « TOURS » (AD37 ; matricules, #392)."""
    return re.sub(r"^(?:BUREAU|SUBDIVISION) (?:DE RECRUTEMENT )?(D |DE |DU |DES )?", "", texte)


def _champ(nom: str) -> str:
    """Nom de champ sans son indice (« 2-date » -> « date »)."""
    return re.sub(r"^\d+-", "", nom)


_LIEUX = ("controlledAccessGeographicName", "title", "controlledAccessTitle", "controlledAccessCorporateName")
_TYPOLOGIES = ("controlledAccessPhysicalCharacteristic", "controlledAccessSubject")


def lire_formulaire(noeuds) -> dict:
    """Champs utiles d'un formulaire Mnesys (arbre HTML de registres._HTML) : lieu (commune ou, pour les fonds
    militaires et l'enregistrement, bureau ; avec ses options), date exacte, début et fin de période, champs de
    typologie (avec leurs options)."""
    champs: dict[str, list] = {}
    for n in noeuds:
        nom = n.attrs.get("data-name") or n.attrs.get("name") or ""
        if not nom or nom in champs and champs[nom]:
            continue
        options = []
        if "data-options" in n.attrs:
            try:
                options = json.loads(n.attrs["data-options"])
            except ValueError as exc:
                raise FormulaireError(f"Options du champ {nom} illisibles.") from exc
            if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
                raise FormulaireError(f"Options du champ {nom} inattendues.")
        champs.setdefault(nom, options)
    out: dict = {"commune": None, "communes": [], "date": None, "debut": None, "fin": None, "typologies": {}}
    lieux = {}
    for nom, options in champs.items():
        sans = _champ(nom)
        if sans in _LIEUX and options:
            lieux.setdefault(sans, (nom, options))
        elif sans == "date" and out["date"] is None:
            # année proposée en liste (classes des matricules, AD19 et AD58) : paramètre multiple « nom[] »
            out["date"] = nom + "[]" if options else nom
        elif sans in ("date_begin", "period_begin") and out["debut"] is None:
            out["debut"] = nom
        elif sans in ("date_end", "period_end") and out["fin"] is None:
            out["fin"] = nom
        elif sans in _TYPOLOGIES and options:
            out["typologies"][nom] = options
    # typologie matérielle d'abord ; « Type d'acte » en sujet (AD39) seulement si elle ne distingue pas le type
    out["typologies"] = dict(sorted(out["typologies"].items(), key=lambda kv: _TYPOLOGIES.index(_champ(kv[0]))))
    for sans in _LIEUX:  # la commune d'abord, sinon le bureau (titre ou collectivité)
        if sans in lieux:
            out["commune"], out["communes"] = lieux[sans]
            break
    return out


def annees_proposees(noeuds) -> list[str]:
    """Années que le formulaire propose en liste pour son champ de date exacte (millésimes des recensements :
    AD19, AD37, AD51, AD90) ; liste vide si l'année est une saisie libre ou si le formulaire n'a pas de date."""
    for n in noeuds:
        nom = n.attrs.get("data-name") or n.attrs.get("name") or ""
        if _champ(nom) == "date" and "data-options" in n.attrs:
            try:
                options = json.loads(n.attrs["data-options"])
            except ValueError as exc:
                raise FormulaireError(f"Options du champ {nom} illisibles.") from exc
            if isinstance(options, list) and options and all(isinstance(o, str) for o in options):
                return options
    return []


def typologie(option: str) -> str | None:
    """Type d'acte (N, M, D, TD) d'une option de typologie ; '' pour une option connue sans type ; None sinon."""
    bas = strip_accents(option).lower()
    for motif, code in _TYPOLOGIE:
        if motif.search(bas):
            return code
    return None


def _correspond(option: str, type_acte: str) -> bool:
    bas = strip_accents(option).lower()
    if type_acte == "RM":  # registre matricule, pas son répertoire ni une liste annexe
        return "matricule" in bas and not re.search(r"repertoire|liste|table", bas)
    if type_acte == "SUCC":
        return "succession" in bas and "table" in bas
    if type_acte == "CAD":  # plans (cadastral, de finage, parcellaire…) et tableau d'assemblage ; ni matrice ni état
        return bas.startswith("plan") or "tableau d'assemblage" in bas
    return typologie(option) == type_acte


def lieu_declare(formulaire: dict, noeuds, nom: str) -> None:
    """Remplace le champ de lieu deviné par celui que déclare le référentiel (``champs_lieu``) : bureau des
    matricules en titre quand le formulaire propose aussi un lieu de naissance (AD14), commune en collectivité
    quand un titre la précède (AD69, cadastre)."""
    options = next((n.attrs.get("data-options") for n in noeuds
                    if (n.attrs.get("data-name") or n.attrs.get("name")) == nom and "data-options" in n.attrs), None)
    try:
        options = json.loads(options) if options else None
    except ValueError as exc:
        raise FormulaireError(f"Options du champ {nom} illisibles.") from exc
    if not isinstance(options, list) or not options or not all(isinstance(o, str) for o in options):
        raise FormulaireError(f"Champ de lieu déclaré « {nom} » absent du formulaire ou sans liste : formulaire "
                              "modifié, relevé à refaire.")
    formulaire["commune"], formulaire["communes"] = nom, options


def options_typologie(formulaire: dict, type_acte: str) -> tuple[str | None, list[str]]:
    """(champ, options) du premier champ de typologie qui propose ce type ; (None, []) sinon."""
    for nom, options in formulaire["typologies"].items():
        retenues = [o for o in options if _correspond(o, type_acte)]
        if type_acte == "TD":  # « Tables décennales » plutôt que « Table des familles » (AD80)
            retenues = [o for o in retenues if "decennal" in strip_accents(o).lower()] or retenues
        if retenues:
            return nom, retenues
    return None, []


def choisir_commune(options: list[str], commune: str, annee: int | None = None) -> str:
    """Valeur exacte du vocabulaire du site pour une commune. Une valeur identique à une option est reprise telle
    quelle ; sinon comparaison sans accents ni casse, article inversé compris. Plusieurs candidates : la forme
    actuelle l'emporte sur une commune ancienne ; une ambiguïté restante est une erreur qui liste les valeurs.
    ``annee`` (classe des matricules) départage des bureaux de même nom datés en qualificatif : « Subdivision de
    Tours (1867-1901) » et « (1902-1929) » à AD37 (#392)."""
    if annee is not None and commune not in options:
        cible = _sans_bureau(cle(commune))
        datees = [o for o in options if _sans_bureau(cle(_base(o)[0])) == cible
                  and (m := re.fullmatch(r"(\d{4})\s*-\s*(\d{4})", _base(o)[1])) and int(m[1]) <= annee <= int(m[2])]
        if len(datees) == 1:
            return datees[0]
    if commune in options:
        return commune
    cible = _sans_bureau(cle(commune))
    candidates = [o for o in options if _sans_bureau(cle(_base(o)[0])) == cible]
    if len(candidates) > 1:
        actuelles = [o for o in candidates if not _ANCIENNE.search(_base(o)[1])]
        # la commune avant le canton ou l'arrondissement de même nom (AD91)
        communes = [o for o in actuelles if not re.search(r"\b(canton|arrondissement)$", _base(o)[1])]
        actuelles = communes or actuelles
        sans_qualif = [o for o in actuelles if not _base(o)[1] or "France" in _base(o)[1] or _base(o)[1] == "commune"]
        candidates = sans_qualif or actuelles or candidates
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        proches = [o for o in options if cible and cible in cle(o)][:10]
        raise ValueError(f"Commune « {commune} » absente du vocabulaire du service"
                         + (f" ; valeurs proches : {proches}" if proches else "")
                         + ". Reprendre une valeur exacte comme commune.")
    raise ValueError(f"Commune « {commune} » ambiguë dans le vocabulaire du service : {candidates[:10]}. "
                     "Reprendre la valeur exacte voulue comme commune.")
