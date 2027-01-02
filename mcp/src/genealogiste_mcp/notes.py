"""Notes de recherche Markdown (Obsidian / LLM) dans GENEALOGISTE_NOTES_DIR.

Une fiche par personne, famille, source et patronyme (#61), plus ``index.md``. Chaque fiche a :
- un frontmatter YAML typé (Dataview / Bases) ; les clés ajoutées à la main sont conservées ;
- des sections générées entre ``<!-- genealogiste:debut NOM -->`` et ``<!-- genealogiste:fin -->``, régénérables
  (forme historique ``<!-- sosa:debut NOM -->`` / ``<!-- sosa:fin -->`` toujours lue, convertie à la régénération
  ou par ``marqueurs_migrer_proposer`` ; écriture selon GENEALOGISTE_MARQUEURS, #182) ;
- une section « Notes libres » que l'outil ne modifie jamais (sauf ``notes_ajouter``, sur demande).

Les notes restent un espace de travail : rien n'est écrit dans l'arbre depuis les notes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import unicodedata
from collections import Counter
from dataclasses import replace
from datetime import date
from pathlib import Path

from . import marqueurs, obsidian_kit
from .billets import est_billet
from .chemins import CheminAmbigu, CheminRefuse, localiser
from .evidence import assess_person
from .export.charts import _years, ancestors
from .export.fiche import _fmt_date
from .fichiers import ecrire_atomique, verrou
from .markdown import lien_fichier
from .models import EVENT_LABELS, Tree
from .normalize.dates import parse_date
from .normalize.names import normalize_surname
from .notes_liens import renommer_liens
from .objets_interface import est_objet_interface
from .pieces import _part, nom_compatible
from .privacy import identifying_patterns, is_living, private_resources
from .statuts import GRAVITE, ICONS
from .statuts import LABELS as LABEL

FREE = "## Notes libres"
FREE_HINT = "<!-- Texte libre : jamais modifié par l'outil (hypothèses, réflexions, à faire). -->"
FOLDERS = {"personne": "personnes", "famille": "familles", "source": "sources", "patronyme": "patronymes"}
METHODS = {"personne": "person", "famille": "family", "source": "source", "patronyme": "surname"}
SECTIONS = {"hypothese": "Hypothèses", "piste": "Pistes", "conclusion": "Conclusions", "courrier": "Courriers",
            "a_faire": "À faire", "note": "Notes"}
RANK = GRAVITE
_BAD = re.compile(r'[\\/:*?"<>|#^\[\]]+')
_BLOCK = marqueurs.BLOCK  # les deux formes (sosa | genealogiste)


# Clés de frontmatter produites par le générateur (toutes catégories) : toujours remplacées ou retirées, jamais
# conservées comme « manuelles » (sinon un remasquage laisserait nom et dates d'un vivant, #36).
GENERATED_KEYS = {"id", "type", "nom", "statut", "sosa", "naissance", "deces", "lieux", "sources", "journal", "vivant",
                  "epoux", "epouse", "mariage", "titre", "depot", "cote", "url", "nature", "cite_par", "personnes",
                  "familles", "mis_a_jour", "patronyme", "variantes", "berceau", "supprimee"}


class NotesError(RuntimeError):
    pass


def _safe(text: str, limit: int = 80) -> str:
    s = _BAD.sub(" ", text).replace(".", " ").strip()
    s = re.sub(r"\s+", " ", s)[:limit].strip()
    while len(s.encode('utf-8')) > 180:
        s = s[:-1]
    return s.strip()


def patronyme(p) -> str:
    """Identité du patronyme, distincte du nettoyage de son chemin de fichier."""
    return _surname_key(p.nom_principal.nom)


def _nfc(text: str) -> str:
    """Forme composée : macOS et Nextcloud écrivent les noms de fichiers en NFD (#255)."""
    return unicodedata.normalize('NFC', text)


def _surname_key(value: str) -> str:
    return unicodedata.normalize('NFC', ' '.join(value.split())).upper()


def _surname_name(key: str) -> str:
    """Nom portable et stable : un nettoyage ou une troncature conserve une empreinte de la clé."""
    stem = Path(nom_compatible(f"{_safe(key, 120) or 'patronyme'}.md")).stem
    if stem == key:
        return stem
    while len(stem.encode('utf-8')) > 160:
        stem = stem[:-1]
    return f"{stem.rstrip(' .')} -- {hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}"


def _yaml(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_yaml(v) for v in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


def _frontmatter(fields: dict, keep: list[str]) -> str:
    lines = [f"{k}: {_yaml(v)}" for k, v in fields.items()]
    return "---\n" + "\n".join(lines + keep) + "\n---\n"


def _split(text: str) -> tuple[list[str], str]:
    """(lignes du frontmatter, corps)."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[4:end].splitlines(), text[end + 5:]
    return [], text


def _manual_keys(lines: list[str], generated: set[str]) -> list[str]:
    """Lignes du frontmatter dont la clé n'est pas générée (ajouts manuels), avec leurs continuations."""
    out, keep = [], False
    for line in lines:
        m = re.match(r"^([^\s:#][^:]*):", line)
        if m:
            keep = m.group(1).strip() not in generated
        if keep:
            out.append(line)
    return out


def _manual_text(path: Path) -> str:
    old_fm, body = _split(path.read_text(encoding='utf-8'))
    libre = body.split(FREE, 1)[1].replace(FREE_HINT, '').strip() if FREE in body else ''
    manuel = _BLOCK.sub('', body.split(FREE, 1)[0])
    manuel = re.sub(r'\A\s*# [^\n]*', '', manuel).strip()
    return '\n'.join([libre, manuel, *_manual_keys(old_fm, GENERATED_KEYS)]).strip()


class Notes:
    def __init__(self, directory: Path | None, vivants: str = "masquer", strict: bool = False,
                 sosa_racine: str = "", journal=None, today=date.today, data_dir: Path | None = None,
                 kit: bool = True, marqueurs: str = "genealogiste", media_racines=None):
        self.forme = marqueurs  # forme écrite des balises (#182) ; les deux formes sont lues
        self.dir = Path(directory).expanduser() if directory else None
        self.data_dir = Path(data_dir) if data_dir else None
        # racines des médias (fonction renvoyant Config.media_racines, relue à chaque appel) : même règle de
        # résolution que l'arbre et l'envoi vers Gramps Web (#193) ; à défaut, le répertoire de données seul
        self._media_racines = media_racines
        self.vivants = vivants
        self.strict = strict
        self.sosa_racine = sosa_racine
        self.journal = journal
        self.today = today
        self.kit = kit

    # ------------------------------------------------------------------ noms de fichiers et liens
    def enabled(self) -> bool:
        return self.dir is not None

    def _require(self) -> Path:
        if not self.dir:
            raise NotesError("Notes désactivées : définir GENEALOGISTE_NOTES_DIR (par exemple un vault Obsidian).")
        return self.dir

    def _masked(self, tree: Tree, pid: str) -> bool:
        p = tree.personnes[pid]
        return p.prive or (self.vivants != "complet" and is_living(tree, p)["vivant"])

    def _existing(self, kind: str, oid: str) -> Path | None:
        folder = self._require() / FOLDERS[kind]
        cache = getattr(self, "_cache_fiches", None)
        if cache is not None:  # pendant une génération : un seul listage par dossier (#151)
            if kind not in cache:
                index: dict[str, Path] = {}
                for p in sorted(folder.glob("* - *.md")) if folder.exists() else []:
                    index.setdefault(p.name.split(" - ", 1)[0], p)
                cache[kind] = index
            return cache[kind].get(oid)
        hits = sorted(folder.glob(f"{oid} - *.md")) if folder.exists() else []
        return hits[0] if hits else None

    def _surname_disk(self) -> dict[str, str]:
        """Nom composé (NFC) -> nom réel des fiches patronymiques sur le disque, qui peut être en NFD (#255)."""
        cache = getattr(self, "_cache_patronymes", None)
        if cache is not None:  # pendant une génération : un seul listage
            return cache
        folder = self._require() / FOLDERS["patronyme"]
        index: dict[str, str] = {}
        for p in sorted(folder.glob("*.md")) if folder.exists() else []:
            if p.stem != _nfc(p.stem):
                index.setdefault(_nfc(p.stem), p.stem)
        if getattr(self, "_generation", False):
            self._cache_patronymes = index
        return index

    def name(self, tree: Tree, kind: str, oid: str) -> str:
        """Nom de fichier stable (sans .md) : le fichier existant est réutilisé même si le libellé change."""
        if kind == "patronyme":
            stem = _surname_name(oid)
            return self._surname_disk().get(stem, stem)
        hit = self._existing(kind, oid)
        return hit.stem if hit else self.fresh_name(tree, kind, oid)

    def fresh_name(self, tree: Tree, kind: str, oid: str) -> str:
        """Nom qu'aurait un fichier créé maintenant (sans tenir compte de l'existant)."""
        if kind == "patronyme":
            return _surname_name(oid)
        if kind == "personne":
            p = tree.personnes[oid]
            if self._masked(tree, oid):
                return f"{oid} - personne vivante"
            years = _years(tree, oid).replace("–", "-").replace("/", " à ")
            label = p.nom_principal.complet or "(sans nom)"
            return _safe(f"{oid} - {label}" + (f" ({years})" if years else ""), 120)
        if kind == "famille":
            f = tree.familles[oid]
            sides = []
            for x, unknown in ((f.epoux, "inconnu"), (f.epouse, "inconnue")):
                if x and x in tree.personnes and self._masked(tree, x):
                    sides.append("vivant")
                elif x and x in tree.personnes:
                    sides.append(tree.personnes[x].nom_principal.nom.upper() or unknown)
                else:
                    sides.append(unknown)
            return _safe(f"{oid} - {' × '.join(sides)}", 120)
        s = tree.sources[oid]
        return _safe(f"{oid} - {s.titre or 'source'}", 120)

    def link(self, tree: Tree, kind: str, oid: str, label: str = "") -> str:
        n = self.name(tree, kind, oid)
        return f"[[{n}|{label}]]" if label else f"[[{n}]]"

    def path(self, tree: Tree, kind: str, oid: str) -> Path:
        return self._require() / FOLDERS[kind] / f"{self.name(tree, kind, oid)}.md"

    # ------------------------------------------------------------------ contenu généré
    def _sosa(self, tree: Tree) -> dict[str, int]:
        if not self.sosa_racine or self.sosa_racine not in tree.personnes:
            return {}
        out: dict[str, int] = {}
        for r in ancestors(tree, self.sosa_racine, 30):
            out.setdefault(r["id"], r["sosa"])
        return out

    def _journal(self, pid: str) -> list[dict]:
        return self.journal.entries(personne=pid, limite=200) if self.journal else []

    def person(self, tree: Tree, pid: str, sosa: dict[str, int],
               private_paths: set[Path] | None = None) -> tuple[dict, dict[str, str], str]:
        """(frontmatter, blocs, titre) d'une personne."""
        p = tree.personnes[pid]
        if self._masked(tree, pid):
            return ({"id": pid, "type": "personne", "vivant": True},
                    {"identite": "Personne présumée vivante : fiche masquée (RGPD). "
                                 "GENEALOGISTE_NOTES_VIVANTS=complet pour l'afficher."},
                    f"{pid} (personne vivante)")
        facts = assess_person(tree, pid, self.strict)
        father, mother = tree.father_mother(pid)
        ident = [f"- **Sexe** : {({'M': 'masculin', 'F': 'féminin'}).get(p.sexe, 'inconnu')}"]
        pat = patronyme(p)
        if pat:
            ident.append(f"- **Patronyme** : {self.link(tree, 'patronyme', pat)}")
        ident += [f"- **Autre nom** : {n.complet}" for n in p.noms[1:]]
        for role, x in (("Père", father), ("Mère", mother)):
            if x and x in tree.personnes:
                ident.append(f"- **{role}** : {self.link(tree, 'personne', x)}")
        for fid in p.famc:
            if fid in tree.familles:
                ident.append(f"- **Famille d'origine** : {self.link(tree, 'famille', fid)}")
        for fam in tree.spouses_families(pid):
            sp = fam.epouse if fam.epoux == pid else fam.epoux
            who = self.link(tree, "personne", sp) if sp in tree.personnes else "conjoint inconnu"
            kids = [self.link(tree, "personne", c.enfant) for c in fam.enfants if c.enfant in tree.personnes]
            ident.append(f"- **Union** {self.link(tree, 'famille', fam.id)} avec {who}"
                         + (f" ; enfants : {', '.join(kids)}" if kids else ""))
        rows = ["| Fait | Date | Lieu | Statut | Sources indépendantes |", "|---|---|---|---|---|"]
        todo: list[str] = []
        for f in facts:
            kind = f["fait"]
            label = {"nom": "Nom", "filiation": "Filiation"}.get(kind, EVENT_LABELS.get(kind, kind).capitalize())
            val = f.get("valeur") or ""
            if kind in ("nom", "OCCU", "EVEN") and val:
                label = f"{label} {val}"
            rows.append(f"| {label} | {_fmt_date(f.get('date', ''))} | {f.get('lieu', '')} | "
                        f"{ICONS[f['statut']]} {LABEL[f['statut']]} | {f['sources_independantes']} ({f['points']} pt) |")
            if f.get("prochaine_source"):
                first = f["prochaine_source"][0]
                todo.append(f"- {label} ({LABEL[f['statut']]}) → {first['source']} [{first['cote_typique']}]")
        filiation = {c.source for fam, link in tree.parents(pid) for c in link.citations}
        srcs = sorted({c.source for e in p.evenements for c in e.citations} | filiation
                      | {c.source for n in p.noms for c in n.citations} | {c.source for c in p.citations})
        src_links = [self.link(tree, "source", s) for s in srcs if s in tree.sources
                     and not est_objet_interface(tree.sources[s])]  # billet, tâche (#261, #263) : pas de fiche
        jr = self._journal(pid)
        research = [f"- {e['date'][:10]} · {e['source']} · {e['operation']} · {e['statut']}"
                    + (f" — {e['resume'][:200]}" if e.get("resume") else "") + f" (`{e['id']}`)" for e in jr]
        essentials = [f["statut"] for f in facts if f["fait"] in ("BIRT", "DEAT", "filiation")]
        birth = next((e for e in p.evenements if e.type in ("BIRT", "CHR", "BAPM")), None)
        death = next((e for e in p.evenements if e.type in ("DEAT", "BURI")), None)
        places = sorted({e.lieu.nom for e in p.evenements if e.lieu and e.lieu.nom})
        fm = {"id": pid, "type": "personne", "nom": p.nom_principal.complet, "patronyme": pat,
              "statut": min(essentials, key=lambda s: RANK.get(s, 9)) if essentials else "non_source",
              "sosa": sosa.get(pid), "naissance": birth.date if birth else "", "deces": death.date if death else "",
              "lieux": places, "sources": src_links, "journal": [e["id"] for e in jr], "vivant": False}
        blocks = {"identite": "\n".join(ident), "faits": "## Faits et statut de preuve\n\n" + "\n".join(rows),
                  "pieces": "## Pièces\n\n" + ("\n\n".join(self._pieces(tree, pid, private_paths)) or "- (aucune)"),
                  "sources": "## Sources\n\n" + ("\n".join(f"- {x}" for x in src_links) or "- (aucune)"),
                  "prochaines": "## Prochaines sources\n\n" + ("\n".join(dict.fromkeys(todo)) or "- (aucune)"),
                  "recherches": "## Recherches (journal)\n\n" + ("\n".join(research) or "- (aucune)")}
        return fm, blocks, p.label()

    @property
    def media_racines(self) -> tuple:
        if self._media_racines is not None:
            return tuple(self._media_racines())
        return (self.data_dir,) if self.data_dir else ()

    def _media_path(self, fichier: str) -> Path:
        """Fichier d'un média : règle unique de chemins.localiser (#193) ; hors des racines, chemin tel quel
        (relatif : sous les données). CheminAmbigu si un relatif désigne des fichiers différents sous deux racines."""
        if self.media_racines:
            try:
                return localiser(self.media_racines, fichier)
            except CheminAmbigu:
                raise
            except CheminRefuse:
                pass
        path = Path(fichier).expanduser()
        if not path.is_absolute() and self.data_dir:
            path = self.data_dir / path
        return path.resolve()

    def _private_media_paths(self, tree: Tree) -> set[Path]:
        hidden = {pid for pid in tree.personnes if self._masked(tree, pid)}
        _, medias, _ = private_resources(tree, hidden)
        out: set[Path] = set()
        for mid, m in tree.medias.items():
            if mid in medias and m.fichier:
                try:
                    out.add(self._media_path(m.fichier))
                except CheminAmbigu as exc:  # référence ambiguë : tous les candidats restent privés
                    out.update(exc.candidats)
        return out

    def _pieces(self, tree: Tree, pid: str, private_paths: set[Path] | None = None) -> list[str]:
        """Médias de la personne, de ses noms, faits et citations (et des unions) : image affichée et lien vers la
        note de la pièce (vue graphique d'Obsidian) ; hors du vault, chemin seulement (#70)."""
        p = tree.personnes[pid]
        from .tree.integrite import iter_citations

        ids = []
        owners = [p, *tree.spouses_families(pid)]
        for o in owners:  # médias liés directement (personne, union : acte de mariage…), à ses faits (#222),
            ids += o.medias  # puis ceux des citations
        for o in owners:
            ids += [m for e in o.evenements for m in e.medias]
        for o in owners:
            ids += [m for c in iter_citations(o) for m in c.medias]
        out = []
        private_paths = self._private_media_paths(tree) if private_paths is None else private_paths
        racine = self._require().resolve()
        for mid in dict.fromkeys(ids):
            m = tree.medias.get(mid)
            if not m or not m.fichier:
                continue
            try:
                f = self._media_path(m.fichier)
            except CheminAmbigu as exc:
                if not private_paths.intersection(exc.candidats):
                    out.append(f"- {m.titre or Path(m.fichier).stem} : `{m.fichier}` (chemin ambigu : fichiers "
                               "différents sous plusieurs racines, aucun affiché)")
                continue
            if f in private_paths:
                continue
            titre = m.titre or f.stem
            if not f.is_relative_to(racine):
                out.append(f"- {titre} : `{m.fichier}` (hors du vault)")
                continue
            rel = f.relative_to(racine).as_posix()
            ligne = lien_fichier(f'../{rel}', image=True)
            note = f.with_suffix(".md")
            if note.exists() and note != f:
                ligne += '\n' + lien_fichier(f'../{note.relative_to(racine).as_posix()}', titre)
            else:
                ligne += f"\n{titre}"
            out.append(ligne)
        return out

    def _porteurs(self, tree: Tree) -> dict[str, list[str]]:
        """Patronyme -> personnes affichables qui le portent (nom principal) ; personnes masquées exclues."""
        out: dict[str, list[str]] = {}
        for pid in sorted(tree.personnes):
            pat = patronyme(tree.personnes[pid])
            if pat and not self._masked(tree, pid):
                out.setdefault(pat, []).append(pid)
        return out

    def surname(self, tree: Tree, key: str, porteurs: dict[str, list[str]],
                private_paths: set[Path] | None = None) -> tuple[dict, dict[str, str], str]:
        """(frontmatter, blocs, titre) d'un patronyme : personnes, variantes, berceau, pièces, requête Dataview."""
        pids = porteurs.get(key, [])
        if not pids:
            return ({"type": "patronyme", "nom": key, "personnes": 0},
                    {"personnes": "Aucune personne affichable (personnes présumées vivantes ou privées masquées)."},
                    key)

        def naissance(pid):
            e = next(iter(tree.personnes[pid].events("BIRT", "CHR", "BAPM")), None)
            g = parse_date(e.date) if e else None
            return (g.start.bounds()[0] if g and g.start else float("inf"), pid)  # année déclarée

        pids = sorted(pids, key=naissance)
        gens = [f"- {self.link(tree, 'personne', x)}" for x in pids]
        variantes: set[str] = set()
        for x in pids:
            p = tree.personnes[x]
            variantes |= {_part(n.nom).upper() for n in p.noms[1:] if n.nom}
            variantes |= {_part(n.surnom).upper() for n in p.noms if n.surnom}
            variantes |= set(normalize_surname(p.nom_principal.nom)["dit"])
        variantes.discard(key)
        variantes.discard("")
        phon = normalize_surname(key)["phonetique"]
        proches = sorted(k for k in porteurs if k != key and phon and normalize_surname(k)["phonetique"] == phon)
        communes = Counter(e.lieu.nom.split(",")[0].strip() for x in pids for e in tree.personnes[x].evenements
                           if e.lieu and e.lieu.nom.strip())
        berceau = [c for c, _ in communes.most_common(5) if c]
        var_lines = [f"- {v}" for v in sorted(variantes)] + [f"- {self.link(tree, 'patronyme', k)} (même phonétique)"
                                                             for k in proches]
        var_lines.append(f"- Clé phonétique : `{phon}`" if phon else "")
        fm = {"type": "patronyme", "nom": key, "personnes": len(pids), "variantes": sorted(variantes) + proches,
              "berceau": berceau}
        requete = ("```dataview\nTABLE naissance, deces, statut, sosa\nFROM \"personnes\"\n"
                   f"WHERE patronyme = {_yaml(key)}\nSORT naissance ASC\n```")
        blocks = {
            "personnes": f"## Porteurs ({len(pids)})\n\n" + "\n".join(gens),
            "variantes": "## Variantes\n\n" + ("\n".join(x for x in var_lines if x) or "- (aucune)"),
            "berceau": "## Berceau\n\n" + ("\n".join(f"- {c} ({n} faits)" for c, n in communes.most_common(5) if c)
                                             or "- (aucun lieu)"),
            "pieces": "## Pièces\n\n" + ("\n".join(self._pieces_patronyme(tree, key, private_paths)) or "- (aucune)"),
            "requete": "## Requête Dataview\n\n" + requete,
        }
        return fm, blocks, key

    def _pieces_patronyme(self, tree: Tree, key: str, private_paths: set[Path] | None = None) -> list[str]:
        """Pièces rangées sous documents/*/<NOM>/, photographies/<NOM>/ et photographies/Sépultures/<NOM>/ ;
        celles dont le nom désigne une personne masquée sont omises."""
        racine = self._require()
        private_paths = self._private_media_paths(tree) if private_paths is None else private_paths
        dossier = _part(key).upper()
        if not dossier:
            return []
        dossiers = [*(d / dossier for d in sorted((racine / "documents").glob('*'))),
                    racine / "photographies" / dossier, racine / "photographies" / "Sépultures" / dossier]
        hidden = {x for x in tree.personnes if self._masked(tree, x)}
        # La convention des pièces nettoie aussi noms/prénoms : reconnaître les deux
        # graphies, y compris les accents décomposés utilisés par certains systèmes.
        alias = Tree(personnes={pid: replace(tree.personnes[pid], noms=[
            replace(n, nom=unicodedata.normalize('NFC', _part(n.nom)),
                    prenoms=unicodedata.normalize('NFC', _part(n.prenoms)))
            for n in tree.personnes[pid].noms]) for pid in hidden})
        patterns = identifying_patterns(tree, hidden) + identifying_patterns(alias, hidden)
        out = []
        for d in dossiers:
            if not d.is_dir() or d.is_symlink():
                continue
            for f in sorted(d.rglob("*")):
                rel = f.relative_to(racine)
                if not f.is_file() or f.is_symlink() or f.suffix.lower() == ".md" \
                        or f.resolve() in private_paths \
                        or not f.resolve().is_relative_to(racine.resolve()) \
                        or any(part.startswith(".") for part in rel.parts):
                    continue
                if any(p.search(unicodedata.normalize('NFC', rel.as_posix())) for p in patterns):
                    continue
                # lien Markdown encodé : les crochets de « [1820] » casseraient un wikilink
                out.append('- ' + lien_fichier(f'../{rel.as_posix()}', f.name))
        return out

    def family(self, tree: Tree, fid: str) -> tuple[dict, dict[str, str], str]:
        f = tree.familles[fid]
        sides = {r: (self.link(tree, "personne", x) if x and x in tree.personnes else "") for r, x in
                 (("epoux", f.epoux), ("epouse", f.epouse))}
        marr = next((e for e in f.evenements if e.type == "MARR"), None)
        lines = [f"- **Époux** : {sides['epoux'] or 'inconnu'}", f"- **Épouse** : {sides['epouse'] or 'inconnue'}"]
        if marr:
            lines.append(f"- **Mariage** : {_fmt_date(marr.date)}" + (f" à {marr.lieu.nom}" if marr.lieu else ""))
        kids = [f"- {self.link(tree, 'personne', c.enfant)}" + (f" ({c.filiation})" if c.filiation not in ("", "BIRTH")
                                                                 else "")
                for c in f.enfants if c.enfant in tree.personnes]
        srcs = sorted({c.source for e in f.evenements for c in e.citations} | {c.source for c in f.citations}
                      | {c.source for k in f.enfants for c in k.citations})
        src_links = [self.link(tree, "source", s) for s in srcs if s in tree.sources
                     and not est_objet_interface(tree.sources[s])]  # billet, tâche (#261, #263) : pas de fiche
        fm = {"id": fid, "type": "famille", "epoux": sides["epoux"], "epouse": sides["epouse"],
              "mariage": marr.date if marr else "", "sources": src_links}
        blocks = {"identite": "\n".join(lines), "enfants": "## Enfants\n\n" + ("\n".join(kids) or "- (aucun)"),
                  "sources": "## Sources\n\n" + ("\n".join(f"- {x}" for x in src_links) or "- (aucune)")}
        return fm, blocks, f"Famille {fid}"

    def source(self, tree: Tree, sid: str) -> tuple[dict, dict[str, str], str]:
        s = tree.sources[sid]
        repo = tree.depots.get(s.depot) if s.depot else None
        users = []
        for pid, p in sorted(tree.personnes.items()):
            if any(c.source == sid for e in p.evenements for c in e.citations) or \
               any(c.source == sid for c in p.citations) or any(c.source == sid for n in p.noms for c in n.citations):
                users.append(self.link(tree, "personne", pid))
        lines = [f"- **Titre** : {s.titre}"]
        for label, v in (("Auteur", s.auteur), ("Publication", s.publication),
                         ("Dépôt", (repo.sigle or repo.nom) if repo else ""), ("Cote", s.cote), ("URL", s.url),
                         ("Nature", s.type_source if s.type_source != "indeterminee" else "")):
            if v:
                lines.append(f"- **{label}** : {v}")
        if s.original and s.original in tree.sources:
            lines.append(f"- **Dérivée de** : {self.link(tree, 'source', s.original)}")
        fm = {"id": sid, "type": "source", "titre": s.titre, "depot": (repo.sigle or repo.nom) if repo else "",
              "cote": s.cote, "url": s.url, "nature": s.type_source, "cite_par": users}
        blocks = {"identite": "\n".join(lines),
                  "citations": "## Cité par\n\n" + ("\n".join(f"- {u}" for u in users) or "- (personne)")}
        return fm, blocks, f"{sid} — {s.titre}"

    # ------------------------------------------------------------------ fusion avec le fichier existant
    def _render(self, path: Path, fm: dict, blocks: dict[str, str], title: str) -> tuple[str, bool]:
        """(texte, modifié ?) : sections générées remplacées, texte libre et clés manuelles conservés."""
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        old_fm, body = _split(old)
        keep = _manual_keys(old_fm, set(fm) | GENERATED_KEYS)
        if not old:
            parts = [f"# {title}", ""] + [marqueurs.bloc(k, v, self.forme) + "\n" for k, v in blocks.items()]
            body = "\n".join(parts) + f"\n{FREE}\n\n{FREE_HINT}\n"
        else:
            seen = set()

            def repl(m):
                k = m.group("name")
                if k in seen:  # même section sous les deux formes (fiche mixte) : un seul bloc, régénéré
                    return ""
                seen.add(k)
                # bloc généré absent du nouveau contenu (ex. fiche remasquée) : retiré, jamais conservé
                return marqueurs.bloc(k, blocks[k], self.forme) if k in blocks else ""

            body = re.sub(r"\n{3,}", "\n\n", _BLOCK.sub(repl, body))
            body = re.sub(r"\A(\s*)# [^\n]*", lambda m: f"{m.group(1)}# {title}", body, count=1)  # titre généré
            missing = [k for k in blocks if k not in seen]
            if missing:
                add = "\n".join(marqueurs.bloc(k, blocks[k], self.forme) + "\n" for k in missing)
                i = body.find(FREE)
                body = body[:i] + add + "\n" + body[i:] if i != -1 else body.rstrip("\n") + "\n\n" + add
        prev = next((ln.split(":", 1)[1].strip().strip('"') for ln in old_fm if ln.startswith("mis_a_jour:")), "")
        text = _frontmatter({**fm, "mis_a_jour": prev or self.today().isoformat()}, keep) + body
        if old and text == old:
            return old, False
        return _frontmatter({**fm, "mis_a_jour": self.today().isoformat()}, keep) + body, True

    def _write(self, path: Path, fm: dict, blocks: dict[str, str], title: str) -> bool:
        if path.is_symlink() or not path.resolve().is_relative_to(self._require().resolve()):
            raise NotesError('Fiche hors du répertoire des notes ou lien symbolique : écriture refusée.')
        text, changed = self._render(path, fm, blocks, title)
        if changed:
            path.parent.mkdir(parents=True, exist_ok=True)
            ecrire_atomique(path, text)
        return changed

    # ------------------------------------------------------------------ opérations
    def _surname_files(self) -> dict[Path, str]:
        """Identité enregistrée dans les fiches gérées, jamais déduite d'un nom de fichier tronqué."""
        out = {}
        root = self._require()
        folder = root / FOLDERS['patronyme']
        if not folder.resolve().is_relative_to(root.resolve()):
            raise NotesError('Dossier patronymique hors du répertoire des notes : génération refusée.')
        for path in sorted(folder.glob('*.md')):
            if path.is_symlink() or not path.is_file():
                continue
            lines, body = _split(path.read_text(encoding='utf-8'))
            fields = {}
            for line in lines:
                key, _, value = line.partition(':')
                if key in {'type', 'nom'}:
                    try:
                        fields[key] = json.loads(value)
                    except ValueError:
                        pass
            if fields.get('type') == 'patronyme' and isinstance(fields.get('nom'), str) and _BLOCK.search(body):
                out[path] = fields['nom']
        return out

    def _prepare_surnames(self, tree: Tree, porteurs: dict[str, list[str]]) -> tuple[list[tuple[str, str]], dict[Path, str]]:
        """Prépare et valide toute la réconciliation, avant la première écriture de fiche."""
        root = self._require()
        existants = self._surname_files()
        keys = set(porteurs) | {key for path, key in existants.items()
                                if _nfc(path.name) == _nfc(self.path(tree, 'patronyme', key).name)}
        par_nom = {_nfc(path.name): key for path, key in existants.items()}
        chemins = {}
        ids = [('patronyme', key) for key in sorted(keys)]
        paths = {self.path(tree, 'patronyme', key) for key in keys} | set(existants)
        for path in paths:
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise NotesError('Fiche patronymique hors du répertoire des notes ou lien symbolique : génération refusée.')
        for _, oid in ids:
            path = self.path(tree, 'patronyme', oid)
            portable = unicodedata.normalize('NFC', path.name).casefold()
            if portable in chemins and chemins[portable] != oid:
                raise NotesError('Collision de fichiers patronymiques : génération refusée sans écrasement.')
            chemins[portable] = oid
            if path.exists() and par_nom.get(_nfc(path.name)) != oid:
                raise NotesError(f'{path.name} : fichier préexistant non reconnu pour ce patronyme ; aucun écrasement.')
        return ids, existants

    def _retire_surnames(self, tree: Tree, existants: dict[Path, str]) -> tuple[list[str], list[str]]:
        """Nettoie les anciennes sections générées ; conserve les fichiers et tous leurs textes manuels."""
        written, alertes = [], []
        for path, key in existants.items():
            if _nfc(path.name) == _nfc(self.path(tree, 'patronyme', key).name):
                continue
            if self._write(path, *self.surname(tree, key, {})):
                written.append(str(path.relative_to(self._require())))
            alertes.append(f'{path.relative_to(self._require())} : ancienne fiche non canonique, données générées retirées ; '
                           'texte et propriétés saisis à la main conservés, vérifier les liens et le contenu privé.')
        return written, alertes

    def _person_renames(self, tree: Tree, ids: list[tuple[str, str]]) -> dict[Path, Path]:
        """Plan sans écriture : seules les fiches reconnues portant leur nom généré sont renommées, y compris au
        passage de vivant (fiche masquée) à décédé et au remasquage (#247)."""
        root = self._require().resolve()
        renames = {}
        for kind, oid in ids:
            if kind != "personne":
                continue
            folder = self._require() / FOLDERS[kind]
            if not folder.resolve().is_relative_to(root):
                raise NotesError("Dossier de personnes hors du répertoire des notes : renommage refusé.")
            hits = sorted(folder.glob(f"{oid} - *.md"))
            if len(hits) > 1:
                raise NotesError(f"{oid} : plusieurs fiches existent ; renommage refusé sans écrasement.")
            if not hits:
                continue
            old = hits[0]
            if old.is_symlink() or not old.is_file():
                raise NotesError("Fiche liée ou non régulière : renommage refusé.")
            lines, body = _split(old.read_text(encoding="utf-8"))
            fields = {}
            for line in lines:
                key, _, value = line.partition(":")
                if key in {"id", "type", "nom"}:
                    try:
                        fields[key] = json.loads(value)
                    except ValueError:
                        pass
            if fields.get("id") != oid or fields.get("type") != "personne" or not _BLOCK.search(body):
                continue
            stem = _nfc(old.stem)
            if "nom" not in fields and stem == f"{oid} - personne vivante":
                generated = True  # fiche masquée (sans nom dans ses propriétés)
            else:
                label = fields.get("nom") or "(sans nom)"
                prefix = _safe(f"{oid} - {_nfc(label)}", 120)
                generated = re.fullmatch(re.escape(prefix) + r"(?: \([0-9 ?~apv.à/–-]*\)?)?", stem)
            if not generated:
                continue  # nom personnalisé : conserver le choix de l'utilisateur
            new = old.with_name(self.fresh_name(tree, kind, oid) + ".md")
            def portable(path):
                return unicodedata.normalize("NFC", path.name).casefold()
            if portable(old) == portable(new):
                continue
            if new.exists() or new.is_symlink() or any(portable(p) == portable(new) for p in folder.iterdir()):
                raise NotesError(f"{new.name} : destination déjà occupée ; aucun écrasement.")
            renames[old.resolve()] = folder.resolve() / new.name
        return renames

    def _rename_people(self, renames: dict[Path, Path]) -> list[str]:
        if not renames:
            return []
        root = self._require().resolve()
        files = [p for p in root.rglob("*.md") if not p.is_symlink() and p.is_file()
                 and p.resolve().is_relative_to(root)
                 and not any(part.startswith(".") for part in p.relative_to(root).parts)]
        counts = Counter(p.stem for p in files)
        uniques = {stem for stem, count in counts.items() if count == 1}
        updates = []
        for path in files:
            before = path.read_text(encoding="utf-8")
            after = renommer_liens(before, path, root, renames, uniques)
            if after != before:
                updates.append((path, before, after))
        created, written = [], []
        try:
            # Un lien physique réserve sans écraser la destination ; les originaux restent disponibles
            # jusqu'à la fin des mises à jour. Les deux chemins sont dans le même dossier.
            for old, new in renames.items():
                os.link(old, new)
                created.append(new)
            for path, before, after in updates:
                destination = renames.get(path, path)
                ecrire_atomique(destination, after)
                written.append((destination, before))
        except BaseException:
            for path, before in reversed(written):
                ecrire_atomique(path, before)
            for path in created:
                path.unlink()
            raise
        for old in renames:
            old.unlink()
        return [str(path.relative_to(root)) for path in [*renames.values(), *(p for p, _ in written)]]

    def generate(self, tree: Tree, target: str | list[str] = "tout") -> dict:
        """Génère « tout », un objet, ou un lot d'objets (une seule passe : calculs de l'arbre, patronymes
        concernés et index faits une fois). Dans un lot, un identifiant inconnu est signalé dans « erreurs »."""
        with verrou(self._require()):
            self._generation, self._cache_patronymes = True, None
            try:
                return self._generate(tree, target)
            finally:
                self._cache_fiches = None
                self._generation, self._cache_patronymes = False, None

    def _generate(self, tree: Tree, target: str | list[str]) -> dict:
        root = self._require()
        self._cache_fiches = None
        cibles = [target] if isinstance(target, str) else list(dict.fromkeys(target))
        sosa = self._sosa(tree)
        porteurs = self._porteurs(tree)
        ids, erreurs, supprimees = [], [], []
        for cible in cibles:
            if cible == "tout":
                supprimees += self._sources_supprimees(tree)
            elif (fiche := self._source_supprimee(tree, cible)) is not None:
                supprimees.append(fiche)  # source retirée de l'arbre (#248)
                continue
            try:
                ids += self._targets(tree, cible, porteurs)
            except NotesError as exc:
                if isinstance(target, str):
                    raise
                erreurs.append(f"{cible} : {exc}")
        surname_ids, existants = self._prepare_surnames(tree, porteurs)
        if cibles != ["tout"]:
            surname_ids = [x for x in surname_ids if x[1] in self._patronymes_concernes(ids, existants)]
        ids = list(dict.fromkeys([(kind, oid) for kind, oid in ids if kind != 'patronyme'] + surname_ids))
        private_paths = self._private_media_paths(tree)
        renames = self._person_renames(tree, ids)
        try:
            written = self._rename_people(renames)
        except OSError as exc:
            raise NotesError(f"Renommage des fiches impossible : {exc}") from exc
        self._cache_fiches = {}
        unchanged, alertes = 0, []
        extra = {"personne": (sosa, private_paths), "patronyme": (porteurs, private_paths)}
        for kind, oid in ids:
            fm, blocks, title = getattr(self, METHODS[kind])(tree, oid, *extra.get(kind, ()))
            path = self.path(tree, kind, oid)
            if self._write(path, fm, blocks, title):
                written.append(str(path.relative_to(root)))
            else:
                unchanged += 1
            alertes += self._alertes(tree, kind, oid, path, porteurs)
        retired, retire_alerts = self._retire_surnames(tree, existants)
        written += retired
        alertes += retire_alerts
        for sid, path in dict(supprimees).items():
            rel = str(path.relative_to(root))
            if _manual_text(path):
                if self._write(path, {"id": sid, "type": "source", "supprimee": True}, {},
                               f"{sid} (source supprimée)"):
                    written.append(rel)
                alertes.append(f"{rel} : source supprimée de l'arbre ; sections générées retirées, texte saisi à la "
                               "main conservé (supprimer la fiche à la main une fois relu).")
            else:
                path.unlink()
                written.append(rel)
        if target == "tout" or (root / 'index.md').exists():
            self._index(tree, porteurs)
        out = {"repertoire": str(root), "ecrites": list(dict.fromkeys(written)), "inchangees": unchanged}
        if target == "tout" and self.kit:
            try:
                out["kit"] = obsidian_kit.deployer(root)
            except OSError as exc:
                out["kit"] = {"erreur": f"Kit Obsidian non déposé : {exc}"}
        if erreurs:
            out["erreurs"] = erreurs
        if renames:
            out["renommees"] = [{"ancien": str(old.relative_to(root.resolve())),
                                 "nouveau": str(new.relative_to(root.resolve()))} for old, new in renames.items()]
        if alertes:
            out["alertes"] = alertes
        if w := self.git_warning():
            out["avertissement"] = w
        return out

    def _source_supprimee(self, tree: Tree, sid: str) -> tuple[str, Path] | None:
        """Fiche générée d'une source absente de l'arbre (supprimée ou fondue, #248) ; None sinon."""
        if sid in tree.sources or sid in tree.personnes or sid in tree.familles:
            return None
        path = self._existing("source", sid)
        if path is None or path.is_symlink() or not path.is_file():
            return None
        fields = {}
        for line in _split(path.read_text(encoding="utf-8"))[0]:
            key, _, value = line.partition(":")
            if key in {"id", "type"}:
                try:
                    fields[key] = json.loads(value)
                except ValueError:
                    pass
        return (sid, path) if fields == {"id": sid, "type": "source"} else None

    def _sources_supprimees(self, tree: Tree) -> list[tuple[str, Path]]:
        folder = self._require() / FOLDERS["source"]
        noms = sorted(folder.glob("* - *.md")) if folder.exists() else []
        return [x for x in (self._source_supprimee(tree, p.name.split(" - ", 1)[0]) for p in noms) if x]

    def _alertes(self, tree: Tree, kind: str, oid: str, path: Path, porteurs: dict | None = None) -> list[str]:
        """Ce qui reste d'une personne masquée et que l'outil ne touche pas : nom de fichier, texte manuel."""
        if kind == "patronyme":
            if porteurs is not None and oid not in porteurs:
                return [f"{path.relative_to(self._require())} : plus aucune personne affichable ; le nom du fichier "
                        "et le texte saisi à la main peuvent identifier une personne masquée (supprimer à la main ?)."]
            if any(patronyme(p) == oid and self._masked(tree, pid) for pid, p in tree.personnes.items()) \
                    and _manual_text(path):
                return [f'{path.relative_to(self._require())} : texte ou propriétés saisis à la main conservés ; '
                        'vérifier les données sur les porteurs masqués.']
            return []
        masked = (kind == "personne" and self._masked(tree, oid)) or (kind == "famille" and any(
            x in tree.personnes and self._masked(tree, x) for x in (tree.familles[oid].epoux, tree.familles[oid].epouse)))
        if not masked:
            return []
        out = []
        rel = path.relative_to(self._require())
        fresh = self.fresh_name(tree, kind, oid)
        if _nfc(path.stem) != _nfc(fresh):
            out.append(f"{rel} : le nom du fichier peut identifier une personne masquée ; le renommer à la main en "
                       f"« {fresh}.md » (les liens Obsidian suivent un renommage fait dans Obsidian).")
        if _manual_text(path):
            out.append(f"{rel} : texte ou propriétés saisis à la main conservés ; vérifier qu'ils ne contiennent "
                       "pas de données sur la personne masquée.")
        return out

    def _patronymes_concernes(self, ids: list[tuple[str, str]], existants: dict[Path, str]) -> set[str]:
        """Patronymes à régénérer pour un lot : ceux des personnes visées, et ceux dont la page cite déjà l'une
        d'elles (changement de nom de famille, retrait d'un porteur)."""
        out = {oid for kind, oid in ids if kind == "patronyme"}
        personnes = [oid for kind, oid in ids if kind == "personne"]
        if personnes:
            marques = [f"[[{oid} - " for oid in personnes]
            for path, key in existants.items():
                try:
                    texte = path.read_text(encoding="utf-8")
                except OSError:
                    continue
                if any(m in texte for m in marques):
                    out.add(key)
        return out

    def _targets(self, tree: Tree, target: str, porteurs: dict | None = None) -> list[tuple[str, str]]:
        porteurs = self._porteurs(tree) if porteurs is None else porteurs
        if target == "tout":
            return ([("personne", x) for x in sorted(tree.personnes)] + [("famille", x) for x in sorted(tree.familles)]
                    + [("source", x) for x in sorted(tree.sources) if not est_objet_interface(tree.sources[x])]
                    + [("patronyme", k) for k in sorted(porteurs)])
        if est_billet(tree.sources.get(target)):
            raise NotesError(f"{target} est un billet du blog de Gramps Web (source étiquetée Blog, #261) : pas de "
                             "fiche dans les notes de recherche (un billet n'est pas une source de preuve).")
        if est_objet_interface(tree.sources.get(target)):
            raise NotesError(f"{target} est une tâche de Gramps Web (source étiquetée ToDo, #263) : pas de fiche "
                             "dans les notes de recherche (une tâche est un plan de recherche, pas une source).")
        for kind, coll in (("personne", tree.personnes), ("famille", tree.familles), ("source", tree.sources)):
            if target in coll:
                out = [(kind, target)]
                pat = patronyme(tree.personnes[target]) if kind == "personne" else ""
                if pat in porteurs and target in porteurs[pat]:
                    out.append(("patronyme", pat))  # fiche du patronyme tenue à jour avec ses porteurs
                return out
        if _surname_key(target) in porteurs:
            return [("patronyme", _surname_key(target))]
        raise NotesError(f"Identifiant inconnu dans l'arbre : {target!r} (personne, famille, source, patronyme "
                         "ou « tout »)")

    def _index(self, tree: Tree, porteurs: dict[str, list[str]]) -> None:
        path = self._require() / "index.md"
        lines = ["## Personnes", ""] + [f"- {self.link(tree, 'personne', x)}" for x in sorted(tree.personnes)]
        lines += ["", "## Familles", ""] + [f"- {self.link(tree, 'famille', x)}" for x in sorted(tree.familles)]
        lines += ["", "## Sources", ""] + [f"- {self.link(tree, 'source', x)}" for x in sorted(tree.sources)
                                           if not est_objet_interface(tree.sources[x])]
        lines += ["", "## Patronymes", ""] + [f"- {self.link(tree, 'patronyme', k)} ({len(v)})" for k, v in sorted(porteurs.items())]
        fm = {"type": "index", "personnes": len(tree.personnes), "familles": len(tree.familles),
              "sources": len(tree.sources), "patronymes": len(porteurs)}
        self._write(path, fm, {"index": "\n".join(lines)}, "Index des notes de recherche")

    def read(self, tree: Tree, oid: str) -> dict:
        kind, oid = self._targets(tree, oid)[0]
        path = self.path(tree, kind, oid)
        if not path.exists():
            self.generate(tree, oid)
        return {"fichier": str(path), "contenu": path.read_text(encoding="utf-8")}

    def add(self, tree: Tree, oid: str, texte: str, section: str = "note") -> dict:
        """Entrée datée ajoutée dans le texte libre, sous « ### <section> » (créée au besoin)."""
        if section not in SECTIONS:
            raise NotesError(f"section : {', '.join(SECTIONS)}")
        if not texte.strip():
            raise NotesError("texte vide")
        kind, oid = self._targets(tree, oid)[0]
        if kind == "personne" and self._masked(tree, oid):
            raise NotesError("Personne présumée vivante : fiche masquée (GENEALOGISTE_NOTES_VIVANTS=complet).")
        path = self.path(tree, kind, oid)
        if not path.exists():
            self.generate(tree, oid)
        text = path.read_text(encoding="utf-8")
        entry = f"- {self.today().isoformat()} : {texte.strip()}"
        heading = f"### {SECTIONS[section]}"
        if FREE not in text:
            text = text.rstrip("\n") + f"\n\n{FREE}\n"
        free_at = text.index(FREE)
        head, free = text[:free_at], text[free_at:]
        if heading in free:
            i = free.index(heading) + len(heading)
            nxt = re.search(r"\n#{2,3} ", free[i:])
            end = i + nxt.start() if nxt else len(free)
            free = free[:end].rstrip("\n") + "\n" + entry + "\n" + ("\n" + free[end:].lstrip("\n") if nxt else "")
        else:
            free = free.rstrip("\n") + f"\n\n{heading}\n\n{entry}\n"
        path.write_text(head + free, encoding="utf-8")
        return {"fichier": str(path), "ajoute": entry, "section": SECTIONS[section]}

    # ------------------------------------------------------------------ migration des marqueurs (#182)
    def _fiches_md(self) -> list[Path]:
        root = self._require()
        out = []
        for path in sorted(root.rglob("*.md")):
            rel = path.relative_to(root)
            if any(part.startswith(".") for part in rel.parts) or path.is_symlink() or not path.is_file():
                continue
            if path.resolve().is_relative_to(root.resolve()):
                out.append(path)
        return out

    def plan_marqueurs(self, forme: str = "genealogiste") -> dict:
        """Fiches dont les balises générées ne sont pas dans la forme cible : nouveau texte, empreinte, diff.
        Seules les balises changent ; une section en double divergente est signalée (à régénérer)."""
        import difflib
        root = self._require()
        fichiers, a_regenerer, diffs = [], [], []
        for path in self._fiches_md():
            old = path.read_text(encoding="utf-8")
            if "sosa:" not in old and "genealogiste:" not in old:
                continue
            new, divergents = marqueurs.migrer_texte_notes(old, forme)
            rel = str(path.relative_to(root))
            if divergents:
                a_regenerer.append(rel)
            if new != old:
                fichiers.append({"fichier": rel, "empreinte": hashlib.sha256(old.encode()).hexdigest(),
                                 "texte": new})
                diffs.append("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                          f"a/{rel}", f"b/{rel}", n=0)))
        return {"fichiers": fichiers, "a_regenerer": a_regenerer, "diff": "\n".join(diffs)}

    def appliquer_marqueurs(self, fichiers: list[dict], message: str) -> dict:
        """Écrit les fiches migrées (refus si une fiche a changé depuis la proposition), puis un commit des seuls
        fichiers migrés si le répertoire des notes est dans un dépôt Git."""
        root = self._require()
        with verrou(root):
            for f in fichiers:
                path = root / f["fichier"]
                if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                    raise NotesError(f"{f['fichier']} : hors du répertoire des notes ou lien symbolique.")
                cur = path.read_bytes() if path.is_file() else b""
                if hashlib.sha256(cur).hexdigest() != f["empreinte"]:
                    raise NotesError(f"{f['fichier']} a été modifiée depuis la proposition : rien n'a été écrit ; "
                                     "relancer marqueurs_migrer_proposer.")
            for f in fichiers:
                ecrire_atomique(root / f["fichier"], f["texte"])
        out = {"ecrites": [f["fichier"] for f in fichiers], "commit": None}
        from .tree.store import git_non_interactif
        try:
            if git_non_interactif(["-C", str(root), "rev-parse", "--is-inside-work-tree"], 10).returncode != 0:
                out["avertissement"] = "Répertoire des notes hors d'un dépôt Git : fiches migrées sans commit."
                return out
            noms = [f["fichier"] for f in fichiers]
            add = git_non_interactif(["-C", str(root), "add", "--", *noms], 30)
            com = git_non_interactif(["-C", str(root), "commit", "-q", "-m", message, "--", *noms], 30)
            if add.returncode or com.returncode:
                out["avertissement"] = ("Fiches migrées, mais commit impossible : "
                                        f"{(add.stderr or com.stderr or com.stdout).strip()[:300]}")
                return out
            out["commit"] = git_non_interactif(["-C", str(root), "rev-parse", "HEAD"], 10).stdout.strip()
        except (OSError, subprocess.SubprocessError) as exc:
            out["avertissement"] = f"Fiches migrées, mais commit impossible : {exc}"
        return out

    def git_warning(self) -> str:
        root = self._require()
        try:
            from .tree.store import git_non_interactif
            out = git_non_interactif(["-C", str(root), "remote", "-v"], 10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
        if out:
            return ("Le répertoire des notes est dans un dépôt Git avec un dépôt distant : vérifier qu'il est PRIVÉ "
                    "(données de personnes, y compris vivantes si GENEALOGISTE_NOTES_VIVANTS=complet).")
        return ""


def touched(before: Tree, after: Tree) -> list[str]:
    """Personnes, familles et sources modifiées entre deux états de l'arbre (régénération après écriture), plus
    les sources supprimées (fiche à retirer, #248)."""
    out = []
    for coll in ("personnes", "familles", "sources"):
        a, b = getattr(before, coll), getattr(after, coll)
        for oid, obj in b.items():
            if coll == "sources" and est_objet_interface(obj):  # billet, tâche (#261, #263) : jamais de fiche
                continue
            if oid not in a or a[oid].to_dict() != obj.to_dict():
                out.append(oid)
    out += [sid for sid in before.sources if sid not in after.sources]
    return out


class NotesIndisponibles(Notes):
    """Coffre demandé mais inutilisable (configuration distante incomplète) : le serveur démarre, l'arbre reste
    disponible et chaque accès aux notes répond par le motif, sans repli vers un autre coffre."""

    def __init__(self, motif: str, journal=None):
        super().__init__(None, journal=journal, kit=False)
        self.motif = motif

    def _require(self) -> Path:
        raise NotesError(self.motif)

    def executer(self, fonction, **_):
        raise NotesError(self.motif)

    def synchronisation(self, action="etat", chemin=""):
        raise NotesError(self.motif)
