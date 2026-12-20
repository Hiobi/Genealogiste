"""Protection des personnes vivantes (RGPD) : présumé vivant tant qu'une naissance il y a moins de 100 ans reste
possible (borne haute de l'intervalle de naissance), sauf décès non réfuté ou marquage manuel."""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import fields, is_dataclass
from datetime import date

from .models import Person, Tree
from .normalize.dates import jdn_to_gregorian, parse_date

LIVING_YEARS = 100


DEATH_EVENTS = ("DEAT", "BURI", "CREM")
BIRTH_EVENTS = ("BIRT", "CHR", "BAPM")
# Écarts prudents : on borne la naissance par le HAUT (naissance la plus récente encore possible).
AGE_MIN_UNION = 15  # mariage ou premier enfant : naissance au plus tard 15 ans avant
AGE_MAX_PARENT = 50  # parent : enfant né au plus tard 50 ans après lui


def _refute(e) -> bool:
    return bool(e.statut_manuel and e.statut_manuel.statut == "refute")


def _years(d: str) -> tuple[int, int] | None:
    """Intervalle [année min, année max] d'une date GEDCOM (BEF, AFT, BET, ABT… conservés)."""
    g = parse_date(d) if d else None
    if not g or not g.start:
        return None
    lo, hi = g.interval
    return jdn_to_gregorian(lo)[0], jdn_to_gregorian(hi)[0]


def birth_bounds(tree: Tree, p: Person, _depth: int = 0) -> tuple[tuple[int, int] | None, str]:
    """Intervalle de naissance possible : (année min, année max), avec sa justification.

    La borne haute (naissance la plus récente encore possible) décide de la présomption de vie : on ne la réduit
    jamais au milieu d'un intervalle incertain. Les faits réfutés sont ignorés."""
    for e in p.events(*BIRTH_EVENTS):
        y = None if _refute(e) else _years(e.date)
        if y:
            return y, f"{e.type} {e.date}"
    bornes: list[tuple[int, str]] = []
    for fam in tree.spouses_families(p.id):
        for e in fam.evenements:
            y = None if _refute(e) else _years(e.date)
            if e.type == "MARR" and y:
                bornes.append((y[1] - AGE_MIN_UNION, f"mariage {e.date} - {AGE_MIN_UNION} ans"))
        for link in fam.enfants:
            c = tree.personnes.get(link.enfant)
            for e in c.events(*BIRTH_EVENTS) if c else []:
                y = None if _refute(e) else _years(e.date)
                if y:
                    bornes.append((y[1] - AGE_MIN_UNION, f"naissance d'un enfant {e.date} - {AGE_MIN_UNION} ans"))
    for e in p.evenements:
        y = None if _refute(e) else _years(e.date)
        if y and e.type not in DEATH_EVENTS:
            bornes.append((y[1], f"{e.type} {e.date}"))
    if bornes:
        hi, why = min(bornes)
        return (hi - 100, hi), f"au plus tard {hi} ({why})"
    if _depth == 0:
        father, mother = tree.father_mother(p.id)
        for par in (father, mother):
            if par and par in tree.personnes:
                y, why = birth_bounds(tree, tree.personnes[par], 1)
                if y:
                    return (y[0], y[1] + AGE_MAX_PARENT), f"parent né au plus tard en {y[1]} + {AGE_MAX_PARENT} ans"
    return None, "aucune date"


def estimated_birth_year(tree: Tree, p: Person) -> tuple[int | None, str]:
    """Année de naissance la plus récente possible (borne haute prudente)."""
    y, why = birth_bounds(tree, p)
    return (y[1] if y else None), why


def is_living(tree: Tree, p: Person, today: date | None = None) -> dict:
    today = today or date.today()
    deaths = p.events(*DEATH_EVENTS)
    actifs = [e for e in deaths if not _refute(e)]
    contradictions = []
    if p.vivant == "Y" and actifs:
        contradictions.append("marqué vivant mais un décès ou une inhumation est enregistré")
    if deaths and not actifs:
        contradictions.append("décès enregistré mais réfuté : ignoré pour la présomption de vie")
    extra = {"contradictions": contradictions} if contradictions else {}
    if p.vivant == "Y":
        return {"vivant": True, "raison": "marqué vivant manuellement", **extra}
    if p.vivant == "N":
        return {"vivant": False, "raison": "marqué décédé manuellement", **extra}
    if actifs:
        return {"vivant": False, "raison": "décès/inhumation enregistré", **extra}
    y, why = birth_bounds(tree, p)
    if y is None:
        return {"vivant": True, "raison": "aucune date : présumé vivant par prudence", **extra}
    living = today.year - y[1] < LIVING_YEARS
    return {"vivant": living, "raison": f"naissance au plus tard {y[1]} ({why}) ; seuil {LIVING_YEARS} ans",
            "naissance_estimee": y[1], "naissance_intervalle": list(y), **extra}


def living_ids(tree: Tree, today: date | None = None) -> set[str]:
    return {pid for pid, p in tree.personnes.items() if is_living(tree, p, today)["vivant"]}


def hidden_ids(tree: Tree, today: date | None = None) -> set[str]:
    """Personnes jamais publiées : présumées vivantes ou marquées privées (#37)."""
    return living_ids(tree, today) | {pid for pid, p in tree.personnes.items() if p.prive}


# ============================================================================ publication (#33, #37)

_ACCENTS = {"a": "aàâäáã", "e": "eéèêë", "i": "iîïíì", "o": "oôöóò", "u": "uùûüú", "c": "cç", "y": "yÿ",
            "n": "nñ"}


def excluded_ids(tree: Tree) -> set[str]:
    """Personnes portant le marqueur d'exclusion « ne pas chercher, ne pas contacter » (``marquer_exclu``)."""
    return {pid for pid, p in tree.personnes.items() if p.exclu}


def _fuzzy(mot: str) -> str:
    from .normalize.names import strip_accents

    out = []
    for ch in mot:
        base = strip_accents(ch).lower()
        if base in _ACCENTS:
            out.append(f"[{_ACCENTS[base]}]")
        elif ch in " -'’":
            out.append(r"[\s\-'’]+")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def identifying_patterns(tree: Tree, ids: set[str]) -> list[re.Pattern]:
    """Chaînes identifiantes des personnes masquées : prénom et nom accolés, dans les deux ordres
    (« Alice Secret », « SECRET Alice », « Alice /Secret/ », « Secret, Alice »), sans accents ni casse."""
    sep = r"[\s/,]+"
    pats = set()
    for pid in ids:
        p = tree.personnes.get(pid)
        for n in p.noms if p else []:
            nom = n.nom.strip()
            if not nom:
                continue
            prenoms = {x for x in [n.prenoms.strip(), *n.prenoms.split()] if x}
            for g in prenoms:
                pats.add(rf"(?<!\w)/?{_fuzzy(g)}{sep}{_fuzzy(nom)}/?(?!\w)")
                pats.add(rf"(?<!\w)/?{_fuzzy(nom)}/?{sep}{_fuzzy(g)}(?!\w)")
    return [re.compile(x, re.I) for x in sorted(pats, key=len, reverse=True)]


def residues(text: str, patterns: list[re.Pattern]) -> list[str]:
    """Chaînes identifiantes encore présentes dans un contenu publié (doit être vide)."""
    return sorted({m.group(0) for p in patterns for m in p.finditer(text or "")})


def _scrub(obj, patterns: list[re.Pattern]):
    """Remplace les chaînes identifiantes par « Vivant » dans tous les textes d'un objet (récursif)."""
    if isinstance(obj, str):
        for p in patterns:
            obj = p.sub("Vivant", obj)
        return obj
    if isinstance(obj, list):
        return [_scrub(x, patterns) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub(v, patterns) for k, v in obj.items()}
    if is_dataclass(obj):
        for f in fields(obj):
            setattr(obj, f.name, _scrub(getattr(obj, f.name), patterns))
    return obj


def _citations(obj) -> list:
    """Toutes les listes de citations d'un objet (noms, événements, associations, filiations)."""
    out = []
    if hasattr(obj, "citations"):
        out.append(obj.citations)
    for attr in ("noms", "evenements", "associations", "enfants"):
        for x in getattr(obj, attr, []) or []:
            out += _citations(x)
    return out


def private_resources(tree: Tree, hidden: set[str]) -> tuple[set[str], set[str], set[str]]:
    """Sources, médias et notes à exclure selon les marques privées et les propriétaires masqués.

    Lecture seule, commune aux exports et aux notes. Une ressource partagée reste sensible
    même si elle est aussi liée à un défunt ; son nom de fichier ne constitue pas une preuve de visibilité.
    """
    sources = {s for s, x in tree.sources.items() if x.prive}
    medias = {m for m, x in tree.medias.items() if x.prive}
    notes = set(tree.notes_privees)

    def sensibles(owner) -> None:
        for cits in _citations(owner):
            for c in cits:
                sources.add(c.source)
                medias.update(c.medias)
        medias.update(getattr(owner, "medias", []) or [])
        for e in getattr(owner, "evenements", []) or []:
            medias.update(e.medias)
        notes.update(n.strip("@") for n in getattr(owner, "notes", []) or [] if n.startswith("@") and n.endswith("@"))

    for pid in hidden:
        sensibles(tree.personnes[pid])
    familles = [f for f in tree.familles.values() if f.prive or f.epoux in hidden or f.epouse in hidden]
    for f in familles:
        sensibles(f)
    for f in tree.familles.values():
        for link in f.enfants:
            if link.enfant in hidden:
                sensibles(link)
    owners = [*tree.personnes.values(), *tree.familles.values(), *tree.medias.values()]
    patterns = identifying_patterns(tree, hidden)
    for owner in owners:
        for subject in [owner, *getattr(owner, 'evenements', [])]:
            for association in getattr(subject, 'associations', []):
                if association.personne in hidden or residues(association.nom, patterns):
                    sensibles(association)
        for event in getattr(owner, 'evenements', []):
            if event.prive:
                medias.update(getattr(event, "medias", []) or [])
                for cits in _citations(event):
                    for c in cits:
                        medias.update(c.medias)
    for owner in owners:
        for cits in _citations(owner):
            for c in cits:
                if c.prive or c.source in sources:
                    medias.update(c.medias)
    for mid, media in tree.medias.items():
        if any(c.prive or c.source in sources for c in media.citations):
            medias.add(mid)
    for sid in sources:  # images d'une source privée ou citée pour un masqué (#222)
        if sid in tree.sources:
            medias.update(tree.sources[sid].medias)
    return sources, medias, notes


def publication(tree: Tree, today: date | None = None) -> tuple[Tree, set[str], dict]:
    """Projection de publication : copie sans données identifiantes de vivants ou objets privés.

    Les ressources privées ou liées à un masqué sont retirées, y compris chez les défunts.
    Les noms des personnes masquées sont remplacés dans tous les textes. Les enregistrements
    non interprétés sont exclus. Étiquettes (#262) : même politique que les notes — retirées avec
    les personnes et familles masquées et avec les notes, sources, médias, événements et
    citations retirés ; conservées sur les objets publiés, où les noms des masqués sont remplacés.
    Le marqueur d'exclusion (``Person.exclu``) n'est jamais publié, chez les défunts non plus.
    Renvoie (arbre publié, personnes masquées, rapport).
    """
    from .models import Name

    t = copy.deepcopy(tree)
    hidden = hidden_ids(t, today)
    patterns = identifying_patterns(tree, hidden)
    sources, medias, notes = private_resources(tree, hidden)
    familles = [f for f in t.familles.values() if f.prive or f.epoux in hidden or f.epouse in hidden]

    for p in t.personnes.values():
        p.exclu = False
    # personnes et familles masquées
    for pid in hidden:
        p = t.personnes[pid]
        p.noms = [Name(prenoms="Vivant")]
        p.evenements, p.citations, p.notes, p.medias, p.extra, p.associations = [], [], [], [], [], []
        p.tags = []
    for f in familles:
        f.evenements, f.citations, f.notes, f.extra, f.statut_manuel = [], [], [], [], None
        f.tags = []
    for f in t.familles.values():
        for link in f.enfants:
            if link.enfant in hidden:
                link.citations, link.statut_manuel = [], None

    # retrait des objets sensibles et de leurs références, partout
    def garder_cit(c) -> bool:
        if c.prive or c.source in sources:
            return False
        c.medias = [m for m in c.medias if m not in medias]
        return True

    def nettoyer(owner) -> None:
        for attr in ("citations",):
            if hasattr(owner, attr):
                setattr(owner, attr, [c for c in getattr(owner, attr) if garder_cit(c)])
        if hasattr(owner, "associations"):
            owner.associations = [a for a in owner.associations if a.personne not in hidden
                                  and not residues(a.nom, patterns)]
        if hasattr(owner, "evenements"):
            owner.evenements = [e for e in owner.evenements if not e.prive]
        for attr in ("noms", "evenements", "associations", "enfants"):
            for x in getattr(owner, attr, []) or []:
                nettoyer(x)
        if hasattr(owner, "medias") and isinstance(owner.medias, list):
            owner.medias = [m for m in owner.medias if m not in medias]
        if hasattr(owner, "notes") and isinstance(owner.notes, list):
            owner.notes = [n for n in owner.notes if n.strip("@") not in notes or not n.startswith("@")]

    for o in [*t.personnes.values(), *t.familles.values(), *t.medias.values()]:
        nettoyer(o)
    retires = {"sources": sorted(s for s in sources if s in t.sources),
               "medias": sorted(m for m in medias if m in t.medias),
               "notes": sorted(n for n in notes if n in t.notes),
               "enregistrements_non_interpretes": len(t.extra_records)}
    for s in sources:
        t.sources.pop(s, None)
    for m in medias:
        t.medias.pop(m, None)
    for n in notes:
        t.notes.pop(n, None)
        t.notes_tags.pop(n, None)
    t.notes_privees = set()
    for s in t.sources.values():
        if s.original in sources:
            s.original = ""
        s.medias = [m for m in s.medias if m not in medias]
    t.extra_records = []
    _scrub(t, patterns)
    return t, hidden, {"masques": sorted(hidden), "retires": retires, "motifs": patterns}


def mask_tree(tree: Tree, today: date | None = None) -> tuple[Tree, set[str]]:
    """Projection de publication (voir ``publication``) : (arbre publié, personnes masquées)."""
    t, hidden, _ = publication(tree, today)
    return t, hidden


# ============================================================================ sorties réseau

def _tokens(*textes: str) -> set[str]:
    from .normalize.names import basic

    return {t for s in textes for t in basic(s or "").replace("'", " ").replace("-", " ").split() if len(t) > 1}


def _fiche(pid: str, p: Person, naissance: list[int] | None) -> dict | None:
    """Personne réduite à ce qui sert au rapprochement (None sans nom ou sans prénom : rien à rapprocher)."""
    noms = [_tokens(n.nom) for n in p.noms if _tokens(n.nom)]
    prenoms = _tokens(*(n.prenoms for n in p.noms))
    if not (noms and prenoms):
        return None
    return {"id": pid, "noms": noms, "prenoms": prenoms, "naissance": naissance}


def living_index(tree: Tree, today: date | None = None) -> list[dict]:
    """Vivants de l'arbre réduits à ce qui sert au rapprochement : noms, prénoms, intervalle de naissance."""
    out = []
    for pid, p in tree.personnes.items():
        st = is_living(tree, p, today)
        if st["vivant"] and (fiche := _fiche(pid, p, st.get("naissance_intervalle"))):
            out.append(fiche)
    return out


def excluded_index(tree: Tree, today: date | None = None) -> list[dict]:
    """Personnes exclues (``marquer_exclu``), vivantes ou non, réduites comme ``living_index``. Un exclu présumé
    vivant garde l'intervalle de naissance de ``is_living`` (aucun s'il est marqué vivant à la main : toute date
    demandée le désigne) ; un exclu décédé, celui de ``birth_bounds``."""
    out = []
    for pid in sorted(excluded_ids(tree)):
        p = tree.personnes[pid]
        st = is_living(tree, p, today)
        if st["vivant"]:
            naissance = st.get("naissance_intervalle")
        else:
            y, _ = birth_bounds(tree, p)
            naissance = list(y) if y else None
        if fiche := _fiche(pid, p, naissance):
            out.append(fiche)
    return out


def _compatible(naissance: list[int] | None, ne_vers: str) -> bool:
    """La date de naissance demandée peut-elle désigner ce vivant ? (sans date de part ou d'autre : oui)."""
    y = _years(ne_vers) if ne_vers else None
    if not y or not naissance:
        return True
    return y[0] <= naissance[1] + 2 and y[1] >= naissance[0] - 2


def _names_match(person: dict, mots: set[str]) -> bool:
    if not any(nom <= mots for nom in person["noms"]):
        return False
    reste = mots - set().union(*person["noms"])
    return bool(person["prenoms"] & reste)


def _designe(person: dict, mots: set[str], structures: set[str], libres: set[str], ne_vers: str) -> bool:
    """La requête désigne-t-elle cette personne ? ``ne_vers`` décrit la personne des champs ``nom`` / ``prenom`` : une
    naissance incompatible ne dispense que d'une correspondance faite sur ces seuls champs (``structures``). Une
    personne que le texte libre nomme (``libres``), ou reconnue seulement en réunissant champs et texte, reste
    désignée quelle que soit ``ne_vers`` : la date demandée ne dit rien d'un tiers cité dans le texte."""
    if not _names_match(person, mots):
        return False
    if _compatible(person["naissance"], ne_vers):
        return True
    return _names_match(person, libres) or not _names_match(person, structures)


# Vivants désignés pendant l'appel d'outil en cours, quand la recherche de personnes vivantes est ouverte
# (GENEALOGISTE_VIVANTS_RECHERCHE) : [{"vivant": <id>}, …], sans doublon. Posée par l'enveloppe des outils du
# serveur, lue par elle (mise_en_garde de la réponse) et par Journal.add (clé vivants) ; None hors d'un appel
# d'outil : rien n'est relevé. ``external_guard`` n'y touche pas : il reçoit ``avertir``.
AVERTISSEMENTS_VIVANTS: ContextVar[list[dict] | None] = ContextVar("genealogiste_avertissements_vivants",
                                                                  default=None)


def _refus_exclu(pid: str) -> dict:
    return {"refus": f"{pid} est exclu(e) de toute recherche (marquer_exclu) : aucune donnée n'est envoyée.",
            "exclu": pid}


def excluded_named(tree: Tree, *textes: str, index_exclus: list[dict] | None = None) -> dict | None:
    """Contrôle réservé aux personnes exclues (``marquer_exclu``), sur la RÉUNION de textes : refus d'exclusion
    (celui d'``external_guard``) dès que ces textes, pris ensemble, portent le nom et un prénom d'un exclu, même
    répartis entre deux champs (nom dans l'un, prénom dans l'autre). Aucune dispense : ni date de naissance
    demandée, ni identifiant d'une autre personne. Sert aux paramètres qu'``external_guard`` ne reçoit pas (lieu,
    titre, lieu de naissance…). Sans exclu dans l'arbre : None, quels que soient les textes."""
    exclus = excluded_index(tree) if index_exclus is None else index_exclus
    if not exclus:
        return None
    mots = _tokens(*(t for t in textes if isinstance(t, str)))
    for x in exclus:
        if _names_match(x, mots):
            return _refus_exclu(x["id"])
    return None


def external_guard(tree: Tree, personne: str = "", nom: str = "", prenom: str = "", ne_vers: str = "",
                   texte: str = "", today: date | None = None, index: list[dict] | None = None,
                   recherche: bool = False, avertir: Callable[[dict], None] | None = None,
                   index_exclus: list[dict] | None = None) -> dict | None:
    """Politique unique des sorties réseau (RGPD) : refus (dict) ou None si la requête peut partir.

    - identifiant fourni : il doit exister dans l'arbre et désigner une personne non présumée vivante ;
    - noms ou texte libre : refus s'ils désignent un vivant de l'arbre (nom et prénom présents), sauf naissance
      demandée incompatible avec la sienne, ou requête portant sur la personne décédée désignée par l'identifiant ;
    - personne exclue (``marquer_exclu``), vivante ou non, désignée par l'identifiant, les noms ou le texte :
      refus dans tous les cas, quel que soit ``recherche``, avant tout signalement ; l'identifiant d'une autre
      personne n'en dispense pas, et une naissance demandée incompatible ne dispense que d'une correspondance
      faite sur ``nom`` / ``prenom``, jamais d'un exclu nommé dans ``texte`` (``_designe``). Les outils du
      serveur appliquent d'abord ``excluded_named`` à tous leurs paramètres textuels, sans cette dispense.

    ``recherche=True`` (recherche de personnes vivantes ouverte, ``vivants_reglages.recherche_ouverte``) : un vivant
    non exclu n'est plus refusé ; chaque vivant désigné est signalé par ``avertir({"vivant": <id>})``, y compris un
    tiers vivant nommé à côté de la personne désignée par l'identifiant (son propre nom ne dispense alors que
    d'elle-même) ou nommé dans ``texte`` avec une naissance incompatible avec ``ne_vers`` (``_designe``).

    ``recherche=False``, vivants : comportement d'origine conservé à l'identique, avec ses deux limites connues
    (docs/securite.md, « Limites connues de la garde (réglage fermé) », points 1 et 2) : le nom de la cible décédée dispense aussi
    d'un tiers vivant nommé à côté d'elle, et ``ne_vers`` dispense aussi d'un vivant nommé dans ``texte``.

    Fonction pure : ni configuration ni état d'appel ici, l'appelant fournit ``recherche`` et
    ``avertir``. ``index`` et ``index_exclus`` : ``living_index`` et ``excluded_index`` déjà calculés (appels en
    série sur le même arbre).
    """
    def signaler(pid: str) -> None:
        if avertir is not None:
            avertir({"vivant": pid})

    if personne:
        if personne not in tree.personnes:
            return {"refus": f"Identifiant inconnu dans l'arbre : {personne}. Aucune donnée n'est envoyée à un "
                             "service externe ; vérifier l'identifiant (arbre_recherche)."}
        if tree.personnes[personne].exclu:
            return _refus_exclu(personne)
    structures, libres = _tokens(nom, prenom), _tokens(texte)
    mots = structures | libres
    if mots:  # avant tout signalement et avant la dispense de la cible : un exclu n'est jamais dispensé
        for x in excluded_index(tree, today) if index_exclus is None else index_exclus:
            if _designe(x, mots, structures, libres, ne_vers):
                return _refus_exclu(x["id"])
    cible = None
    if personne:
        p = tree.personnes[personne]
        st = is_living(tree, p, today)
        if st["vivant"]:
            if not recherche:
                return {"refus": f"{personne} est présumé(e) vivant(e) ({st['raison']}) : aucune donnée n'est "
                                 "envoyée à un service externe (RGPD). Marquer _VIVANT N si la personne est "
                                 "décédée."}
            signaler(personne)
        cible = {"noms": [_tokens(n.nom) for n in p.noms if _tokens(n.nom)],
                 "prenoms": _tokens(*(n.prenoms for n in p.noms))}
    if not mots:
        return None
    if not recherche and cible and cible["noms"] and _names_match(cible, mots):
        return None
    for v in living_index(tree, today) if index is None else index:
        if v["id"] == personne:
            continue
        if not recherche:  # réglage fermé : règle d'origine, ne_vers dispense aussi d'un vivant nommé dans le texte
            if _names_match(v, mots) and _compatible(v["naissance"], ne_vers):
                return {"refus": f"La recherche désigne une personne présumée vivante de l'arbre ({v['id']}) : "
                                 "aucune donnée n'est envoyée à un service externe (RGPD). Pour un homonyme "
                                 "décédé, préciser ne_vers ou l'identifiant de la personne recherchée (personne).",
                        "vivant": v["id"]}
        elif _designe(v, mots, structures, libres, ne_vers):
            signaler(v["id"])
    return None
