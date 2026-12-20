"""Répertoire des services contactés (#476) : une fiche Markdown par service (mairie, service d'archives,
paroisse…) dans ``<notes>/repertoire/<catégorie>/<Nom du service>.md``, à côté de ``courriers/``.

La fiche appartient à l'utilisateur, qui l'édite librement dans Obsidian. Le serveur n'y fait que des écritures
additives et ciblées :

- création exclusive d'une fiche nouvelle (jamais d'écrasement) ;
- pose d'une ligne du frontmatter (``dernier_usage``, ``derniere_reponse``, ``verifie_le`` ; les autres champs ne
  sont remplis que s'ils sont vides) ;
- ajout d'un contact (bloc ``### …``) en fin de section ``## Contacts``.

Un contact existant n'est jamais modifié ni retiré. Une valeur qui diffère de celle de la fiche est signalée, pas
remplacée.

Un contact porte une ``source`` (d'où vient l'adresse) et, quand il vient d'une réponse reçue, la ligne
``statut : à vérifier`` : l'expéditeur d'un courriel peut être usurpé, un tel contact n'est donc jamais retenu comme
destinataire. Seul l'utilisateur lève ce statut, en retirant la ligne dans Obsidian.

Les données du référentiel d'archives embarqué ne sont pas recopiées : la fiche n'en garde que le ``code``."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from ..chemins import CheminRefuse, sous
from ..notes import _safe, _split
from ..pieces import nom_compatible
from .smtp import adresse_valide

DOSSIER = "repertoire"
CATEGORIES = {"mairie": "mairies", "archives": "archives", "paroisse": "paroisses", "autre": "autres"}
# Catégories tenues pour des services institutionnels (mairie, service d'archives, paroisse ou diocèse) : les
# seules vers lesquelles un courrier nommant un vivant part quand le contact de vivants est fermé
# (server._refus_contact_vivant). « autre » peut être la fiche d'un particulier : jamais ici.
CATEGORIES_INSTITUTIONNELLES = ("mairie", "archives", "paroisse")
# Début de la source d'un contact ajouté d'office après un envoi (source_envoi) : l'adresse est celle où un
# courrier est parti, rien de plus. Un tel contact reste un destinataire, mais n'établit pas que l'adresse est
# celle du service (Contact.appris_d_un_envoi, server._refus_contact_vivant).
SOURCE_ENVOI = "adresse du courrier envoyé"
SECTION = "## Contacts"
A_VERIFIER = "à vérifier"
CHAMPS_SERVICE = ("site", "adresse", "code", "annuaire")  # remplis seulement s'ils sont vides
LIGNE_MAX = 300
# libellés des puces d'un contact, sous leur forme cle() (sans accents, casse ni ponctuation)
_CLES = {"courriel": "courriel", "email": "courriel", "e mail": "courriel", "mail": "courriel", "mel": "courriel",
         "adresse electronique": "courriel", "telephone": "telephone", "tel": "telephone", "source": "source",
         "statut": "statut"}
# adresse écrite dans une fiche : aucun caractère actif en Markdown (accent grave, crochet, barre, astérisque…)
_ADRESSE_SURE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+")
_TELEPHONE = re.compile(r"(?<![\d+])(?:\+33[ .]?[1-9]|0[1-9])(?:[ .]?\d{2}){4}(?!\d)")


class RepertoireError(RuntimeError):
    """Refus du répertoire ; ``candidats`` nomme les fiches ou les contacts entre lesquels choisir."""

    def __init__(self, message: str, candidats: list[str] | None = None):
        super().__init__(message)
        self.candidats = candidats or []


@dataclass
class Contact:
    nom: str
    courriel: str = ""
    telephone: str = ""
    source: str = ""
    a_verifier: bool = False
    lien: str = ""  # nom d'une note du coffre (courrier d'origine), écrit en lien [[...]] après la source

    @property
    def appris_d_un_envoi(self) -> bool:
        """L'adresse n'a d'autre source qu'un courrier envoyé (accents, casse et ponctuation ignorés)."""
        return cle(self.source).startswith(cle(SOURCE_ENVOI))

    def en_dict(self) -> dict:
        out = {"contact": self.nom, "courriel": self.courriel, "telephone": self.telephone, "source": self.source}
        if self.a_verifier:
            out["statut"] = A_VERIFIER
        return {k: v for k, v in out.items() if v}


@dataclass
class Service:
    nom: str  # nom de la note, sans extension : cible du lien [[...]]
    chemin: Path
    champs: dict[str, str]
    formulaires: list[str] = field(default_factory=list)
    contacts: list[Contact] = field(default_factory=list)

    @property
    def lien(self) -> str:
        return f"[[{self.nom}]]"

    def adresses(self, verifiees: bool = True) -> set[str]:
        """Adresses électroniques des contacts, en minuscules ; sans les contacts « à vérifier » par défaut."""
        return {c.courriel.lower() for c in self.contacts if c.courriel and not (verifiees and c.a_verifier)}

    def en_dict(self) -> dict:
        out = {"service": self.nom, "categorie": self.champs.get("categorie", ""), "fichier": str(self.chemin),
               "contacts": [c.en_dict() for c in self.contacts], "formulaires": self.formulaires}
        for cle in (*CHAMPS_SERVICE, "dernier_usage", "derniere_reponse", "verifie_le"):
            if self.champs.get(cle):
                out[cle] = self.champs[cle]
        return out


def source_envoi(jour: date) -> str:
    """Source écrite pour l'adresse d'un courrier envoyé ce jour ; le lien vers le courrier la suit."""
    return f"{SOURCE_ENVOI} le {jour.isoformat()} :"


def cle(texte: str) -> str:
    """Clé de comparaison d'un nom : sans accents, casse ni ponctuation."""
    s = unicodedata.normalize("NFKD", texte or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def une_ligne(valeur, limite: int = LIGNE_MAX) -> str:
    """Valeur écrite dans une fiche : une ligne, sans syntaxe active de Markdown ni de lien."""
    s = " ".join(str(valeur or "").split())
    return re.sub(r"[`\[\]<>|#*_]", "", s)[:limite].strip(" -:")


def texte_inerte(valeur, limite: int = LIGNE_MAX) -> str:
    """Texte libre écrit dans une fiche (source d'une adresse) : une ligne, URL conservées, mais ni lien, ni image,
    ni code en ligne (requête Dataview), ni HTML : crochets, chevrons, accents graves et barres retirés."""
    return re.sub(r"[`\[\]<>|]", "", " ".join(str(valeur or "").split()))[:limite].strip()


def url_valide(valeur: str) -> str:
    v = " ".join((valeur or "").split())
    return v if re.fullmatch(r"https?://[^\s\"'<>`\[\]()]{3,500}", v) else ""


def telephones(texte: str, limite: int = 2) -> list[str]:
    """Numéros de téléphone français relevés dans un texte (au plus ``limite``), tels qu'écrits."""
    out: list[str] = []
    for m in _TELEPHONE.finditer(texte or ""):
        numero = " ".join(m.group().replace(".", " ").split())
        if numero not in out:
            out.append(numero)
    return out[:limite]


def categorie_du_nom(nom: str) -> str:
    c = cle(nom)
    if re.match(r"(mairie|commune|ville|hotel de ville)\b", c):
        return "mairie"
    if "archives" in c.split():
        return "archives"
    if re.match(r"(paroisse|diocese|eveche|archeveche|archidiocese)\b", c):
        return "paroisse"
    return "autre"


# ------------------------------------------------------------------ lecture

def _valeur(brut: str) -> str:
    v = brut.strip()
    if v.startswith('"'):
        try:
            return str(json.loads(v))
        except ValueError:
            return v.strip('"')
    return "" if v in ("null", "~", "[]") else v.strip("'")


def _suite(ligne: str) -> bool:
    """Ligne de continuation d'une clé du frontmatter (élément de liste, valeur sur plusieurs lignes)."""
    return ligne.startswith((" ", "\t", "-"))


def _entete(lignes: list[str]) -> tuple[dict[str, str], list[str]]:
    champs: dict[str, str] = {}
    formulaires: list[str] = []
    courant = ""
    for ligne in lignes:
        if _suite(ligne):
            m = re.match(r"\s*-\s+(.*)$", ligne)
            if courant == "formulaires" and m and (u := url_valide(_valeur(m.group(1)))):
                formulaires.append(u)
            continue
        nom, sep, valeur = ligne.partition(":")
        if not sep or not nom.strip() or nom.startswith("#"):
            continue
        courant = nom.strip().strip("\"'")
        champs[courant] = _valeur(valeur)
        if courant == "formulaires" and (m := re.fullmatch(r"\s*\[(.*)\]\s*", valeur)):  # liste sur une ligne
            formulaires += [u for x in m.group(1).split(",") if (u := url_valide(_valeur(x)))]
    return champs, formulaires


def _lignes(corps: str):
    """(position, ligne, dans un bloc de code) pour chaque ligne du corps : un titre écrit dans un bloc de code
    (``` ou ~~~) n'est pas un titre."""
    position, cloture = 0, ""
    for ligne in corps.splitlines(keepends=True):
        m = re.match(r" {0,3}(`{3,}|~{3,})", ligne)
        if cloture:
            code = True
            if m and m.group(1)[0] == cloture[0] and len(m.group(1)) >= len(cloture) and not ligne.strip(" `~\r\n"):
                cloture = ""
        else:
            code = bool(m)
            cloture = m.group(1) if m else ""
        yield position, ligne, code
        position += len(ligne)


def _bornes(corps: str) -> tuple[int, int] | None:
    """(début du contenu, fin) de la section « ## Contacts » dans le corps, ou None."""
    debut = None
    for position, ligne, code in _lignes(corps):
        if code:
            continue
        if debut is None:
            if re.fullmatch(rf"{re.escape(SECTION)}[ \t]*\r?\n?", ligne):
                debut = position + len(ligne)
        elif ligne.startswith("## "):
            return debut, position
    return None if debut is None else (debut, len(corps))


def _contacts(corps: str) -> list[Contact]:
    bornes = _bornes(corps)
    if not bornes:
        return []
    out: list[Contact] = []
    for _, ligne, code in _lignes(corps[bornes[0]:bornes[1]]):
        if code:
            continue
        if m := re.match(r"###\s+(.+?)\s*$", ligne):
            out.append(Contact(nom=m.group(1)))
        elif out and (m := re.match(r"\s*[-*]\s+([^:]{1,40}?)\s*:\s*(.*?)\s*$", ligne)):
            nom, valeur = _CLES.get(cle(m.group(1))), m.group(2)
            if nom == "courriel":
                # « [x@y](mailto:x@y) » ou « <x@y> » écrits à la main : l'adresse seule est retenue
                trouve = re.search(r"[^\s<>()\[\]:,;\"]+@[^\s<>()\[\]:,;\"]+", valeur)
                try:
                    out[-1].courriel = adresse_valide(trouve.group() if trouve else "")[1]
                except ValueError:
                    pass
            elif nom == "statut":
                out[-1].a_verifier = cle(valeur).startswith("a verifier")
            elif nom:
                setattr(out[-1], nom, valeur)
    return out


def _lire(chemin: Path) -> Service | None:
    try:
        lignes, corps = _split(chemin.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None
    champs, formulaires = _entete(lignes)
    if champs.get("type") != "service":
        return None
    return Service(chemin.stem, chemin, champs, formulaires, _contacts(corps))


def lister(notes_dir: Path) -> list[Service]:
    """Fiches de service du répertoire (sous-dossiers compris), fichiers illisibles ou d'un autre type ignorés."""
    dossier = Path(notes_dir) / DOSSIER
    if not dossier.is_dir():
        return []
    racine = dossier.resolve()
    out = []
    for chemin in sorted(dossier.rglob("*.md")):
        if chemin.resolve().is_relative_to(racine) and (s := _lire(chemin)):  # pas de lien symbolique sortant
            out.append(s)
    return out


def trouver(notes_dir: Path, nom: str, services: list[Service] | None = None) -> Service:
    """Fiche désignée par son nom (ou un lien ``[[Nom]]``) ; à défaut de nom exact, l'unique fiche dont le nom le
    contient. RepertoireError avec les candidats si aucune ou plusieurs fiches conviennent : jamais de choix."""
    services = lister(notes_dir) if services is None else services
    voulu = cle(re.sub(r"^\[\[|(\|[^\]]*)?\]\]$", "", (nom or "").strip()))
    if not voulu:
        raise RepertoireError("service : nom de la fiche attendu.", [s.nom for s in services])
    exacts = [s for s in services if voulu in (cle(s.nom), cle(s.champs.get("nom", "")))]
    proches = exacts or [s for s in services if voulu in cle(s.nom) or voulu in cle(s.champs.get("nom", ""))]
    if len(proches) == 1:
        return proches[0]
    if not proches:
        raise RepertoireError(f"Aucune fiche de service « {nom} » dans le répertoire.")
    raise RepertoireError(f"Plusieurs fiches de service correspondent à « {nom} » : préciser.",
                          [s.nom for s in proches])


def contact(service: Service, nom: str = "") -> Contact:
    """Contact d'une fiche utilisable comme destinataire. Sans nom : l'unique contact vérifié doté d'une adresse.
    Refus (avec candidats) si le choix est ouvert, si le contact n'a pas d'adresse ou s'il est « à vérifier »."""
    utilisables = [c for c in service.contacts if c.courriel and not c.a_verifier]
    noms = [c.nom for c in utilisables]
    if not (nom or "").strip():
        if len(utilisables) == 1:
            return utilisables[0]
        if not utilisables:
            raise RepertoireError(f"La fiche « {service.nom} » n'a aucun contact vérifié doté d'une adresse "
                                  "électronique : la compléter (repertoire_rechercher, repertoire_enregistrer ou à "
                                  "la main), ou passer par ses formulaires.")
        raise RepertoireError(f"La fiche « {service.nom} » a plusieurs contacts : préciser contact.", noms)
    voulu = cle(nom)
    trouves = [c for c in service.contacts if cle(c.nom) == voulu] or [
        c for c in service.contacts if voulu in cle(c.nom)]
    if len(trouves) != 1:
        raise RepertoireError(f"Contact « {nom} » {'ambigu' if trouves else 'absent'} dans la fiche "
                              f"« {service.nom} ».", [c.nom for c in trouves] or noms)
    c = trouves[0]
    if c.a_verifier:
        raise RepertoireError(f"Le contact « {c.nom} » de « {service.nom} » est « {A_VERIFIER} » (adresse relevée "
                              "dans une réponse reçue, dont l'expéditeur peut être usurpé) : l'utilisateur doit "
                              "la contrôler puis retirer la ligne « statut » de la fiche.", noms)
    if not c.courriel:
        raise RepertoireError(f"Le contact « {c.nom} » de « {service.nom} » n'a pas d'adresse électronique.", noms)
    return c


def par_adresse(services: list[Service], adresse: str) -> tuple[Service, Contact] | None:
    """Fiche et contact qui portent cette adresse (contacts « à vérifier » compris), ou None."""
    voulue = (adresse or "").strip().lower()
    for s in services:
        for c in s.contacts:
            if voulue and c.courriel.lower() == voulue:
                return s, c
    return None


# ------------------------------------------------------------------ écriture

def _bloc(c: Contact) -> str:
    lignes = [f"### {une_ligne(c.nom, 80) or 'Contact'}"]
    if c.courriel:
        lignes.append(f"- courriel : {c.courriel}")
    if tel := une_ligne(c.telephone, 60):
        lignes.append(f"- téléphone : {tel}")
    lien = re.sub(r"[\[\]|#^`<>]", "", " ".join(str(c.lien or "").split()))
    if src := " ".join(x for x in (texte_inerte(c.source), f"[[{lien}]]" if lien else "") if x):
        lignes.append(f"- source : {src}")
    if c.a_verifier:
        lignes.append(f"- statut : {A_VERIFIER}")
    return "\n".join(lignes)


def _controler(c: Contact) -> None:
    if c.courriel and not _ADRESSE_SURE.fullmatch(c.courriel):
        raise RepertoireError("Adresse électronique refusée dans une fiche : caractères inhabituels (lettres, "
                              "chiffres et . _ % + - seulement).")


def _yaml(valeur: str) -> str:
    return json.dumps(valeur, ensure_ascii=False) if valeur else ""


def _ecrire(chemin: Path, lignes: list[str], corps: str) -> None:
    tmp = chemin.with_name(chemin.name + ".tmp")
    tmp.write_text("---\n" + "\n".join(lignes) + "\n---\n" + corps, encoding="utf-8")
    os.replace(tmp, chemin)


def creer(notes_dir: Path, nom: str, categorie: str, champs: dict[str, str] | None = None,
          formulaires: list[str] | None = None, contacts: list[Contact] | None = None,
          informations: list[str] | None = None) -> Service:
    """Crée la fiche d'un service (création exclusive). RepertoireError si le nom est inutilisable ou pris."""
    if categorie not in CATEGORIES:
        raise RepertoireError(f"categorie : {' | '.join(CATEGORIES)} attendu.")
    titre = une_ligne(nom, 120)
    stem = Path(nom_compatible(f"{_safe(titre, 100)}.md")).stem if _safe(titre, 100) else ""
    if not stem:
        raise RepertoireError("service : nom du service attendu (ex. « Mairie de Somain »).")
    try:
        dossier = sous(Path(notes_dir) / DOSSIER, CATEGORIES[categorie])
    except CheminRefuse as exc:
        raise RepertoireError(str(exc)) from exc
    if any(cle(s.nom) == cle(stem) for s in lister(notes_dir)):  # un nom de note = une cible de lien
        raise RepertoireError(f"Une fiche « {stem} » existe déjà dans le répertoire.", [stem])
    champs = {k: " ".join(str(v or "").split()) for k, v in (champs or {}).items()}
    formulaires = [u for x in formulaires or [] if (u := url_valide(x))]
    entete = ['type: "service"', f'categorie: "{categorie}"', f"nom: {_yaml(titre)}"]
    entete += [f"{k}: {_yaml(champs.get(k, ''))}".rstrip() for k in CHAMPS_SERVICE]
    entete += ["formulaires:" + ("" if formulaires else " []"), *[f"  - {_yaml(u)}" for u in formulaires]]
    entete += [f"{k}: {champs.get(k, '')}".rstrip() for k in ("verifie_le", "dernier_usage", "derniere_reponse")]
    noms: set[str] = set()
    for c in contacts or []:  # un titre par contact : le nom désigne le contact dans courrier_proposer
        _controler(c)
        base, n = une_ligne(c.nom, 80) or "Contact", 1
        c.nom = base
        while cle(c.nom) in noms:
            n += 1
            c.nom = f"{base} ({n})"
        noms.add(cle(c.nom))
    blocs = "\n\n".join(_bloc(c) for c in contacts or [])
    infos = "\n".join(f"- {une_ligne(x)}" for x in informations or [] if une_ligne(x))
    corps = (f"# {titre}\n\n{SECTION}\n\n{blocs + chr(10) + chr(10) if blocs else ''}"
             f"## Informations pratiques\n\n{infos + chr(10) + chr(10) if infos else ''}"
             "## Courriers\n\n```dataview\nTABLE contact, objet, envoye_le, reponse_le\n"
             'FROM "courriers"\nWHERE type = "courrier" AND service = this.file.link\nSORT file.name DESC\n```\n\n'
             "## Notes\n")
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{stem}.md"
    try:
        with chemin.open("x", encoding="utf-8") as f:
            f.write("---\n" + "\n".join(entete) + "\n---\n" + corps)
    except FileExistsError as exc:
        raise RepertoireError(f"Une fiche « {stem} » existe déjà dans le répertoire.", [stem]) from exc
    return _lire(chemin)


def poser(service: Service, champs: dict[str, str], si_vide: dict[str, str] | None = None,
          formulaires: list[str] | None = None) -> dict[str, str]:
    """Pose des lignes du frontmatter (``champs`` : toujours ; ``si_vide`` : seulement quand la fiche n'a pas de
    valeur) et ajoute les formulaires absents. Rend les écarts : {clé: valeur proposée} quand la fiche porte une
    autre valeur, ou une forme que le serveur ne sait pas compléter sans risque (valeur sur plusieurs lignes, liste
    de formulaires écrite sur une ligne) : la fiche est alors laissée intacte. Le corps n'est pas touché."""
    lignes, corps = _split(service.chemin.read_text(encoding="utf-8"))
    avant = list(lignes)
    actuels, connus = _entete(lignes)
    ecarts: dict[str, str] = {}

    def place(nom: str) -> int | None:
        return next((i for i, x in enumerate(lignes) if re.match(rf"[\"']?{re.escape(nom)}[\"']?\s*:", x)), None)

    def mettre(nom: str, rendu: str, valeur: str) -> None:
        i = place(nom)
        if i is None:
            lignes.append(f"{nom}: {rendu}")
        elif i + 1 < len(lignes) and _suite(lignes[i + 1]):  # liste ou texte sur plusieurs lignes : pas touché
            ecarts[nom] = valeur
            return
        else:
            lignes[i] = f"{nom}: {rendu}"
        service.champs[nom] = valeur

    for nom, valeur in champs.items():
        if valeur and actuels.get(nom) != valeur:
            mettre(nom, valeur, valeur)
    for nom, valeur in (si_vide or {}).items():
        valeur = " ".join(str(valeur or "").split())
        if not valeur or actuels.get(nom) == valeur:
            continue
        if actuels.get(nom):
            ecarts[nom] = valeur
        else:
            mettre(nom, _yaml(valeur), valeur)
    nouveaux = list(dict.fromkeys(u for x in formulaires or [] if (u := url_valide(x)) and u not in connus))
    if nouveaux:
        i = place("formulaires")
        if i is None:
            lignes.append("formulaires:")
            i = len(lignes) - 1
        elif re.fullmatch(r"[\"']?formulaires[\"']?\s*:\s*(\[\s*\])?\s*", lignes[i]):
            lignes[i] = "formulaires:"
        else:  # liste sur une ligne ou valeur simple écrite à la main : jamais réécrite
            ecarts["formulaires"] = ", ".join(nouveaux)
            nouveaux = []
    if nouveaux:
        fin = i + 1
        while fin < len(lignes) and _suite(lignes[fin]):
            fin += 1
        lignes[fin:fin] = [f"  - {_yaml(u)}" for u in nouveaux]
        service.formulaires = connus + nouveaux
    if lignes != avant:
        _ecrire(service.chemin, lignes, corps)
    return ecarts


def ajouter_contact(service: Service, nouveau: Contact) -> bool:
    """Ajoute un contact en fin de section « ## Contacts » (créée en fin de fiche si elle manque). Rien si son
    adresse figure déjà dans la fiche, ou, sans adresse, si un contact porte déjà ce nom. Rend True s'il est écrit."""
    _controler(nouveau)
    lignes, corps = _split(service.chemin.read_text(encoding="utf-8"))
    presents = _contacts(corps)
    if nouveau.courriel:
        if any(c.courriel.lower() == nouveau.courriel.lower() for c in presents):
            return False
    elif any(cle(c.nom) == cle(nouveau.nom) for c in presents):
        return False
    noms = {cle(c.nom) for c in presents}
    base, n = une_ligne(nouveau.nom, 80) or "Contact", 1
    nouveau.nom = base
    while cle(nouveau.nom) in noms:  # un titre par contact : le nom désigne le contact dans courrier_proposer
        n += 1
        nouveau.nom = f"{base} ({n})"
    bornes = _bornes(corps)
    if bornes:
        avant, apres = corps[:bornes[1]].rstrip("\n"), corps[bornes[1]:]
        corps = avant + "\n\n" + _bloc(nouveau) + "\n" + ("\n" + apres if apres else "")
    else:
        corps = corps.rstrip("\n") + f"\n\n{SECTION}\n\n" + _bloc(nouveau) + "\n"
    _ecrire(service.chemin, lignes, corps)
    service.contacts = _contacts(corps)
    return True


def plus_recent(actuel: str, jour: date) -> bool:
    """Vrai si ``jour`` est postérieur à la date ISO ``actuel`` (ou si celle-ci est vide ou illisible)."""
    try:
        return date.fromisoformat((actuel or "").strip()) < jour
    except ValueError:
        return True
