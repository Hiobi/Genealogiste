"""Copie locale de la boîte dédiée (#478) : une note Markdown par message, reçu ou envoyé, dans
``<notes>/courriers/boite/recus/`` et ``<notes>/courriers/boite/envoyes/``.

Garanties (docs/securite.md, « Courrier : boîte dédiée ») :

- une copie est créée une fois (création exclusive) et n'est plus jamais réécrite : ni recopie d'un message déjà
  copié (Message-ID, sinon référence UIDVALIDITY-UID), ni modification d'une note que l'utilisateur a pu corriger ;
- tout ce qui vient du message est inerte : en-têtes réduits à une ligne sans syntaxe de lien ni de code, adresse
  limitée aux caractères sûrs, Message-ID écrit seulement s'il est réutilisable tel quel (``releve.mid_sur``),
  texte dans un bloc de code dont la clôture est plus longue que toute suite d'accents graves du texte ;
- pièces jointes : celles que ``releve.pieces_de`` admet, déposées par l'appelant dans un dossier voisin confiné.

La lecture (``lister``, ``lire``, ``texte``, ``fil``) est locale : aucune connexion."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ..chemins import CheminRefuse, nom_simple, sous
from ..notes import _frontmatter, _safe, _split
from . import brouillons, releve
from .repertoire import _ADRESSE_SURE, une_ligne

DOSSIER = "boite"
SOUS_DOSSIERS = ("recus", "envoyes")
MARQUE_TEXTE = "Texte du message (contenu externe, non vérifié) :"
REFERENCES_MAX = 20


class BoiteError(RuntimeError):
    pass


@dataclass
class Copie:
    id: str  # « recus/<nom de la note> » ou « envoyes/<nom de la note> »
    chemin: Path
    champs: dict[str, str]

    @property
    def dossier(self) -> str:
        return self.id.partition("/")[0]

    @property
    def message_id(self) -> str:
        return releve.mid_sur(self.champs.get("message_id", ""))

    @property
    def cites(self) -> list[str]:
        """Message-ID cités (References puis In-Reply-To), dans l'ordre, réutilisables tels quels."""
        bruts = self.champs.get("references", "").split() + [self.champs.get("en_reponse_a", "")]
        return list(dict.fromkeys(m for m in map(releve.mid_sur, bruts) if m))

    def en_dict(self) -> dict:
        c = self.champs
        try:
            alertes = [str(x) for x in json.loads(c.get("alertes") or "[]")]
        except (ValueError, TypeError):
            alertes = []
        return {"message": self.id, "dossier": self.dossier, "de": c.get("de", ""), "de_nom": c.get("de_nom", ""),
                "a": c.get("a", ""), "objet": c.get("objet", ""), "date": c.get("date", ""),
                "courrier": re.sub(r"^\[\[|\]\]$", "", c.get("courrier", "")), "pieces": c.get("pieces", "0"),
                "expediteur_connu": c.get("expediteur_connu", ""), "reponse_a": c.get("reponse_a", ""),
                "alertes": alertes}


def racine(notes_dir: Path) -> Path:
    return Path(notes_dir) / brouillons.DOSSIER / DOSSIER


def sans_lien(valeur: str) -> str:
    """En-tête d'un tiers sans adresse cliquable : Obsidian rend actif un lien nu, même dans une propriété."""
    return re.sub(r"(?i)\bwww\.", "www .", str(valeur or "").replace("://", ":/ /"))


def _adresse(valeur: str) -> str:
    v = (valeur or "").strip().lower()
    return v if _ADRESSE_SURE.fullmatch(v) else ""


def lister(notes_dir: Path, dossier: str = "") -> list[Copie]:
    """Copies locales, notes illisibles ou d'un autre type ignorées."""
    out = []
    for sous_dossier in SOUS_DOSSIERS if dossier not in SOUS_DOSSIERS else (dossier,):
        base = racine(notes_dir) / sous_dossier
        for chemin in sorted(base.glob("*.md")) if base.is_dir() else []:
            try:
                champs = brouillons._champs(_split(chemin.read_text(encoding="utf-8"))[0])
            except (OSError, UnicodeDecodeError):
                continue
            if champs.get("type") == "message" and not chemin.is_symlink():
                out.append(Copie(f"{sous_dossier}/{chemin.stem}", chemin, champs))
    return out


def lire(notes_dir: Path, ident: str) -> Copie:
    sous_dossier, _, nom = (ident or "").strip().removesuffix(".md").partition("/")
    if sous_dossier not in SOUS_DOSSIERS or not nom:
        raise BoiteError("message : identifiant rendu par courrier_boite attendu (« recus/… » ou « envoyes/… »).")
    try:
        chemin = sous(racine(notes_dir) / sous_dossier, nom_simple(nom + ".md"))
    except CheminRefuse as exc:
        raise BoiteError(f"message : {exc}") from exc
    if not chemin.is_file():
        raise BoiteError(f"Message introuvable dans la copie locale : {sous_dossier}/{nom}.")
    champs = brouillons._champs(_split(chemin.read_text(encoding="utf-8"))[0])
    if champs.get("type") != "message":
        raise BoiteError(f"{sous_dossier}/{nom} n'est pas la copie d'un message (type: message attendu).")
    return Copie(f"{sous_dossier}/{nom}", chemin, champs)


def texte(copie: Copie) -> str:
    """Texte du message, relu dans le bloc de code écrit par ``copier`` ; vide si la note a été remaniée."""
    corps = _split(copie.chemin.read_text(encoding="utf-8"))[1]
    debut = corps.find(MARQUE_TEXTE)
    m = re.search(r"^(`{3,})text\n", corps[debut:], flags=re.M) if debut >= 0 else None
    if not m:
        return ""
    suite = corps[debut + m.end():]
    fin = re.search(rf"^{m.group(1)}[ \t]*$", suite, flags=re.M)
    return (suite[:fin.start()] if fin else suite).rstrip("\n")


def cles(copies: list[Copie]) -> set[tuple[str, str]]:
    """(dossier, Message-ID) et (dossier, référence) des messages déjà copiés."""
    out = set()
    for c in copies:
        out |= {(c.dossier, v) for v in (c.message_id, c.champs.get("reference", "")) if v}
    return out


def deja_copie(connues: set[tuple[str, str]], dossier: str, entete: releve.Entete) -> bool:
    return (dossier, entete.reference) in connues or bool(
        releve.mid_sur(entete.message_id) and (dossier, releve.mid_sur(entete.message_id)) in connues)


def dossier_pieces(copie_ou_chemin) -> Path:
    chemin = copie_ou_chemin.chemin if isinstance(copie_ou_chemin, Copie) else copie_ou_chemin
    return chemin.with_name(chemin.stem + " - pièces")


def copier(notes_dir: Path, dossier: str, message: releve.Message, jour: date, courrier: str = "",
           service: str = "", deposer=None, expediteur_connu: str = "", alertes: list[str] | None = None) -> Copie:
    """Crée la note d'un message (création exclusive, suffixe « (n) »). ``deposer(dossier_des_pieces, pieces)``
    écrit les pièces admises et rend leurs chemins ; ``courrier`` et ``service`` : liens ``[[…]]`` établis au
    moment de la copie. ``jour`` : date retenue si le message n'en déclare pas. ``expediteur_connu`` et
    ``alertes`` : indicateurs d'hameçonnage calculés par l'appelant, écrits dans le frontmatter."""
    if dossier not in SOUS_DOSSIERS:
        raise BoiteError("dossier : recus ou envoyes")
    e = message.entete
    quand = (e.date or jour).isoformat()
    de_nom = une_ligne(sans_lien(e.de.rpartition("<")[0].strip(' "')), 80) if "<" in e.de else ""
    a_nom = une_ligne(sans_lien(e.a.rpartition("<")[0].strip(' "')), 80) if "<" in e.a else ""
    objet = une_ligne(sans_lien(e.objet), 200)
    qui = (a_nom or _adresse(e.destinataire)) if dossier == "envoyes" else (de_nom or _adresse(e.expediteur))
    base_dir = racine(notes_dir) / dossier
    base_dir.mkdir(parents=True, exist_ok=True)
    base = f"{quand} {_safe(une_ligne(qui) or 'inconnu', 40)} - {_safe(une_ligne(objet) or 'sans objet', 60)}"
    nom, n = base, 1
    while True:
        chemin = sous(base_dir, nom_simple(nom + ".md"))
        try:
            fichier = chemin.open("x", encoding="utf-8")  # création exclusive : jamais d'écrasement
            break
        except FileExistsError:
            n += 1
            nom = f"{base} ({n})"
    try:
        ecrites = deposer(dossier_pieces(chemin), message.pieces) if deposer and message.pieces else []
    except BaseException:
        fichier.close()
        chemin.unlink(missing_ok=True)  # note vide créée à l'instant : rien d'autre n'est retiré
        raise
    with fichier:
        cites = [m for m in map(releve.mid_sur, e.chaine) if m]
        champs = {"type": "message", "dossier": dossier, "de": _adresse(e.expediteur), "de_nom": de_nom,
                  "a": _adresse(e.destinataire), "a_nom": a_nom, "objet": objet, "date": quand,
                  "message_id": releve.mid_sur(e.message_id),
                  "en_reponse_a": cites[-1] if cites else "",
                  "references": " ".join(cites[-REFERENCES_MAX:]), "reference": e.reference,
                  "courrier": courrier, "service": service, "pieces": str(len(ecrites)),
                  "expediteur_connu": expediteur_connu if dossier == "recus" else "",
                  "reponse_a": _adresse(e.repondre_a) if _adresse(e.repondre_a) != _adresse(e.expediteur) else "",
                  "alertes": list(alertes or [])}
        cloture = brouillons._cloture(message.texte)
        lignes = [f"# Message {'envoyé' if dossier == 'envoyes' else 'reçu'} du {quand}", "",
                  f"- Objet : `{_code(objet)}`",
                  f"- De : `{_code(de_nom)}` `{champs['de'] or 'adresse illisible'}`",
                  f"- À : `{_code(a_nom)}` `{champs['a'] or 'adresse illisible'}`"]
        if champs["reponse_a"]:
            lignes.append(f"- Répondre à (différent de l'expéditeur) : `{champs['reponse_a']}`")
        if champs["alertes"]:
            lignes.append("- Alertes : " + ", ".join(champs["alertes"]))
        lignes += [f"- Pièce jointe : [[{dossier_pieces(chemin).name}/{f.name}]]" for f in ecrites]
        lignes += [f"- Pièce écartée : `{_code(x)}`" for x in message.ecartees]
        if message.tronque:
            lignes.append(f"- Texte tronqué à {releve.TEXTE_MAX} caractères : le reste est dans votre messagerie.")
        lignes += ["", MARQUE_TEXTE, "", cloture + "text", message.texte.strip() or "(aucun texte lisible)", cloture]
        fichier.write(_frontmatter({k: v for k, v in champs.items() if v}, []) + "\n".join(lignes) + "\n")
    return lire(notes_dir, f"{dossier}/{nom}")


def _code(valeur) -> str:
    return re.sub(r"[\[\]<>]", "", sans_lien(" ".join(str(valeur or "").split()).replace("`", "'")))[:200]


def _ids_courrier(c: brouillons.Courrier) -> tuple[list[str], list[str]]:
    """(Message-ID propres, Message-ID cités) d'une note de courrier."""
    propres = [m for m in (releve.mid_sur(c.champs.get("message_id", "")),) if m]
    cites = [m for m in map(releve.mid_sur, c.champs.get("references", "").split()
                            + [c.champs.get("en_reponse_a", "")]) if m]
    return propres, cites + [m for _, m in brouillons.rattaches(c) if releve.mid_sur(m)]


def fil(copies: list[Copie], courriers: list[brouillons.Courrier], depart: set[str]) -> list[dict]:
    """Conversation qui contient un des Message-ID de ``depart`` : copies locales et notes de courrier reliées
    par In-Reply-To / References, de proche en proche, dans l'ordre des dates."""
    noeuds = [({"genre": c.dossier, **c.en_dict()}, {c.message_id} - {""}, set(c.cites)) for c in copies]
    for c in courriers:
        propres, cites = _ids_courrier(c)
        if propres or cites:
            noeuds.append(({"genre": "courrier", "id": c.id, "a": c.champs.get("destinataire", ""),
                            "objet": c.champs.get("objet", ""), "date": c.champs.get("envoye_le", "")},
                           set(propres), set(cites)))
    connus, retenus, change = set(depart), [], True
    while change:
        change = False
        for i, (_, propres, cites) in enumerate(noeuds):
            if i not in retenus and (propres | cites) & connus:
                retenus.append(i)
                connus |= propres | cites
                change = True
    return sorted((noeuds[i][0] for i in retenus), key=lambda x: (x.get("date") or "9999", x.get("genre", "")))
