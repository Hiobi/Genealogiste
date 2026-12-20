"""Propositions de modification : diff présenté → validation explicite → écriture.

Flux : proposer(ops) renvoie un diff et un jeton à usage unique ; appliquer(jeton) n'écrit que si
l'arbre n'a pas changé depuis (empreinte SHA-256 en mode fichier, état ``old`` des objets en mode Gramps)
et que le jeton n'a pas expiré. Le contenu écrit est exactement celui qui a été montré.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import secrets
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from ..coherence import check_tree, lignes_doublons
from ..etiquettes import lignes_arbres
from ..fichiers import verrou
from ..gedcom.mapping import read_gedcom, write_gedcom
from .ops import Ctx, OpError, apply_ops, avis_exclusion_perdue, ligne_exclusion_perdue
from .store import GitError, TreeStore

TTL_SECONDS = 3600
MAX_DIFF_LINES = 400
MAX_DIFF_LINE_CHARS = 300
_XREF = re.compile(r"@([^@\s]+)@")
CONSIGNE = "Présenter ce diff à l'utilisateur et n'appeler arbre_appliquer qu'après son accord explicite."


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@contextmanager
def _verrou_registre_visage(garde: dict):
    """Empêche la révocation d'une décision entre sa vérification et le commit."""
    import fcntl

    chemin = Path(garde["registre"]).with_suffix(".lock")
    fd = os.open(chemin, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        yield
    finally:
        os.close(fd)


def verifier_garde_visage(garde: dict) -> None:
    """Recontrôle les fichiers locaux d'une identification déjà revue."""
    from ..chemins import localiser

    if localiser(garde["racines"], garde["reference_media"]) != Path(garde["photo"]):
        raise ValueError("référence du média modifiée")
    for nom in ("photo", "registre"):
        with open(garde[nom], "rb") as fichier:
            obtenu = hashlib.file_digest(fichier, "sha256").hexdigest()
        if obtenu != garde[f"{nom}_sha256"]:
            raise ValueError("contenu modifié")


class ProposalError(RuntimeError):
    pass


# Outil qui applique chaque type de jeton : tous partagent le répertoire des propositions (#364).
APPLICATEURS = {
    "modification": "arbre_appliquer", "annulation": "arbre_appliquer",
    "transaction": "arbre_appliquer (mode gramps)", "reglage": "arbre_appliquer (mode gramps)",
    "annulation_reglage": "arbre_appliquer (mode gramps)",
    "organisation": "pieces_appliquer", "marqueurs": "marqueurs_migrer_appliquer",
    "bascule": "gramps_bascule_appliquer", "cassini": "cassini_installer",
}


def exiger_type(record: dict, *types: str) -> None:
    """Refuse un jeton émis par un autre outil en deux temps, avant tout effet : le jeton reste valable."""
    kind = record.get("type")
    if kind in types:
        return
    outil = APPLICATEURS.get(kind)
    detail = f"{kind}, à appliquer avec {outil}" if outil else f"type inconnu : {kind!r}"
    raise ProposalError(f"Jeton d'un autre type ({detail}) : rien n'a été écrit, le jeton reste valable.")


class TokenStore:
    """Jetons de proposition (fichiers JSON dans <données>/.propositions, hors Git)."""

    def __init__(self, directory: Path):
        self.dir = Path(directory)

    def _path(self, token: str) -> Path:
        if not token.isalnum():
            raise ProposalError("Jeton invalide")
        return self.dir / f"{token}.json"

    def create(self, record: dict) -> str:
        token = record.get("jeton") or secrets.token_hex(8)
        record.update(jeton=token, cree=time.time())
        self.dir.mkdir(parents=True, exist_ok=True)
        self._path(token).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        return token

    def take(self, token: str) -> dict:
        """Retire le jeton (usage unique)."""
        record = self.peek(token)
        self.consume(token)
        return record

    def peek(self, token: str) -> dict:
        """Lit le jeton sans le consommer ; un jeton expiré est retiré."""
        path = self._path(token)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ProposalError("Jeton inconnu ou déjà utilisé.") from None
        if time.time() - record["cree"] > TTL_SECONDS:
            path.unlink(missing_ok=True)
            raise ProposalError("Proposition expirée : la reformuler.")
        return record

    def consume(self, token: str) -> None:
        """Consommation atomique : un seul appelant y parvient (le renommage échoue pour les autres)."""
        path = self._path(token)
        pris = path.with_suffix(f".pris-{os.getpid()}-{threading.get_ident()}")
        try:
            os.rename(path, pris)
        except FileNotFoundError:
            raise ProposalError("Jeton inconnu ou déjà utilisé.") from None
        pris.unlink(missing_ok=True)

    def cancel(self, token: str) -> bool:
        path = self._path(token)
        if path.exists():
            path.unlink()
            return True
        return False

    def _lire_tous(self) -> list[tuple[Path, dict]]:
        if not self.dir.exists():
            return []
        out = []
        for p in sorted(self.dir.glob("*.json")):
            try:
                out.append((p, json.loads(p.read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                continue  # pris par un autre appel entre-temps, ou illisible
        return out

    def expirees(self) -> list[str]:
        """Jetons expirés, sans rien supprimer (lecture seule)."""
        maintenant = time.time()
        return [r["jeton"] for _, r in self._lire_tous() if maintenant - r.get("cree", 0) > TTL_SECONDS]

    def purger_expirees(self) -> int:
        """Supprime les propositions expirées : elles ne sont plus applicables (#151)."""
        n = 0
        maintenant = time.time()
        for p, r in self._lire_tous():
            if maintenant - r.get("cree", 0) > TTL_SECONDS:
                p.unlink(missing_ok=True)
                n += 1
        return n

    def pending(self) -> list[dict]:
        """Propositions encore applicables ; les expirées sont purgées au passage."""
        self.purger_expirees()
        out = []
        for _, r in self._lire_tous():
            resume = ["Proposition privée de rattachement d'une photographie"] if r.get("garde_visage") else r.get("resume", [])
            out.append({"jeton": r["jeton"], "type": r.get("type", "modification"), "resume": resume,
                        "age_minutes": round((time.time() - r["cree"]) / 60, 1)})
        return out


def new_token() -> str:
    return secrets.token_hex(8)


def _records(text: str) -> dict[str, tuple[str, list[str]]]:
    """Enregistrements GEDCOM de niveau 0 : xref sans « @ » (ou étiquette : HEAD, TRLR) -> (type, lignes)."""
    out: dict[str, tuple[str, list[str]]] = {}
    lines: list[str] = []
    for line in text.splitlines():
        if line.startswith("0 ") or not lines:
            parts = line.split()
            if len(parts) > 2 and parts[1].startswith("@"):
                key, kind = parts[1].strip("@"), parts[2]
            else:
                key = kind = parts[1] if len(parts) > 1 else line
            lines = []
            out[key] = (kind, lines)
        lines.append(line)
    return out


def _uids(lines: list[str]) -> set[str]:
    """UID des sous-structures (événements) : une opération peut viser un événement par son UID."""
    return {p[2] for p in (line.split(maxsplit=2) for line in lines) if len(p) == 3 and p[1] in ("UID", "_UID")}


def _cap(line: str) -> str:
    extra = len(line) - MAX_DIFF_LINE_CHARS
    return line if extra <= 0 else f"{line[:MAX_DIFF_LINE_CHARS]}… (+{extra} car.)"


def targets(ctx: Ctx, operations: list[dict]) -> set[str] | None:
    """Xrefs et UID visés : chaînes des opérations (« $x » résolues) et objets créés.
    None sans opération (recalcul global) : tout le diff est alors détaillé."""
    if not operations:
        return None
    out = {v.strip("@") for v in ctx.refs.values()}

    def walk(value) -> None:
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str):
            out.add(ctx.refs.get(value[1:], value) if value.startswith("$") else value.strip("@"))

    walk(operations)
    return out


def tree_diff(before: str, after: str, label: str = "arbre.ged", cibles: set[str] | None = None,
              etiquettes: list[str] | None = None) -> str:
    """Diff par enregistrement de niveau 0 (contexte confiné à l'enregistrement).

    Avec ``cibles``, seuls sont détaillés les enregistrements visés, ceux qui contiennent un événement visé (UID)
    et ceux dont les lignes modifiées citent une cible (famille d'une personne fusionnée, citation d'une source
    visée). Les notes (NOTE, SNOTE) non visées sont seulement comptées et nommées ; les autres enregistrements
    modifiés tiennent sur une ligne ``+a/-b``.
    Sans ``cibles``, tout est détaillé. Chaque ligne est plafonnée à MAX_DIFF_LINE_CHARS caractères.
    ``etiquettes`` : diff concis des étiquettes (#262), une ligne ``@@ étiquettes I12 : +Blog −ToDo @@`` par objet."""
    old, new = _records(before), _records(after)
    out = [f"--- {label} (actuel)", f"+++ {label} (proposé)"]
    notes: list[str] = []
    for key in list(new) + [k for k in old if k not in new]:
        kind = (new.get(key) or old[key])[0]
        b = old[key][1] if key in old else []
        a = new[key][1] if key in new else []
        if a == b:
            continue
        xref = f"@{key}@ {kind}" if kind != key else key
        changed = [h for h in difflib.unified_diff(b, a, lineterm="", n=0) if h[:1] in ("+", "-")][2:]
        cited = set(_XREF.findall("\n".join(changed)))
        if cibles is None or key in cibles or (_uids(a + b) | cited) & cibles:
            out.append(f"@@ {xref} @@")
            hunks = list(difflib.unified_diff(b, a, lineterm="", n=2))[3:]
            out += [" …" if h.startswith("@@") else _cap(h) for h in hunks]
        elif kind in ("NOTE", "SNOTE"):
            notes.append(f"@{key}@")
        else:
            plus = sum(h.startswith("+") for h in changed)
            out.append(f"@@ {xref} (hors cible, détail omis) : +{plus}/-{len(changed) - plus} @@")
    if notes:
        out.append(f"@@ {len(notes)} note(s) hors cible modifiée(s), contenu omis : {', '.join(notes)} @@")
    out += [_cap(f"@@ {x} @@") for x in etiquettes or []]
    truncated = len(out) > MAX_DIFF_LINES
    return "\n".join(out[:MAX_DIFF_LINES]) + ("\n… (diff tronqué)" if truncated else "")


def new_alerts(before_tree, after_tree, avant: list[dict] | None = None) -> list[dict]:
    """Alertes de cohérence nouvelles ; ``avant`` : ``check_tree(before_tree)`` s'il est déjà calculé (#447)."""
    old = {(i["code"], i["message"]) for i in (check_tree(before_tree) if avant is None else avant)}
    return [i for i in check_tree(after_tree) if (i["code"], i["message"]) not in old]


def commit_message(ctx: Ctx, titre: str, justification: str, sources: list[str] | None, token: str) -> str:
    """Message de commit / de transaction : justification, opérations, sources, accord."""
    cited = sorted(set(sources or []) | ctx.sources_cited)
    src_lines = []
    for sid in cited:
        s = ctx.tree.sources.get(sid)
        if s:
            repo = ctx.tree.depots.get(s.depot) if s.depot else None
            src_lines.append(f"- {sid} : " + ", ".join(x for x in (
                (repo.sigle or repo.nom) if repo else "", s.cote, s.titre, s.url) if x))
        else:
            src_lines.append(f"- {sid}")
    return (
        f"{titre.strip() or 'Modification de l arbre'}\n\n"
        f"Justification : {justification.strip()}\n\n"
        "Opérations :\n" + ("\n".join(f"- {s}" for s in ctx.summary) or "- (recalcul)") + "\n\n"
        "Sources :\n" + ("\n".join(src_lines) if src_lines else "- (aucune source citée : données non sourcées)")
    )


def validated(message: str, token: str) -> str:
    """Mention de l'accord, ajoutée seulement au moment de l'écriture (jamais dans l'aperçu de la proposition)."""
    return f"{message}\n\nValidé explicitement par l'utilisateur (proposition {token})"


REMEDE_ANNULATION = ("Renoncer à l'annulation, ou reposer le marqueur ensuite (marquer_exclu) si la personne "
                     "reste dans l'arbre.")


def prepare(tree, operations: list[dict], titre: str, justification: str, sources: list[str] | None,
            exiger_source: bool, media=None, backend: str = "", taches_actives: bool = False,
            registre=None) -> tuple[Ctx, str, str]:
    """Applique les opérations sur une copie : (contexte, jeton, message). Commun aux deux backends."""
    if not justification.strip():
        raise ProposalError("Justification obligatoire (raisonnement + sources).")
    try:
        ctx = apply_ops(tree, operations, exiger_source, media, backend, taches_actives, registre)
    except OpError as exc:
        raise ProposalError(str(exc)) from exc
    token = new_token()
    return ctx, token, commit_message(ctx, titre, justification, sources, token)


class Proposals:
    """Backend « fichier » : arbre GEDCOM 7 dans un dépôt Git, un commit par proposition validée."""

    name = "fichier"

    def __init__(self, store: TreeStore, directory: Path, exiger_source: bool = True, media=None, registre=None):
        self.store = store
        self.registre = registre  # références consultées : contrôle du contexte d'un billet (#291)
        self.media = media
        self.tokens = TokenStore(directory)
        self.dir = self.tokens.dir
        self.exiger_source = exiger_source

    def _frozen(self) -> None:
        if self.store.frozen():
            raise ProposalError("Arbre figé : la bascule vers Gramps Web a eu lieu (BASCULE.json). L'arbre de "
                                "référence est dans Gramps Web : GENEALOGISTE_BACKEND=gramps.")

    def propose(self, operations: list[dict], titre: str, justification: str,
                sources: list[str] | None = None, *, garde_visage: dict | None = None) -> dict:
        self._frozen()
        before = self.store.text()  # un seul instantané : diff et empreinte portent sur le même état (#38)
        tree = read_gedcom(before)[0]
        ctx, token, message = prepare(tree, operations, titre, justification, sources, self.exiger_source,
                                      self.media, self.name, registre=self.registre)
        after = write_gedcom(ctx.tree)
        if after == before:
            raise ProposalError("La proposition ne modifie rien.")
        if ctx.tree.styles:  # #279 : le GEDCOM ne porte que le texte des notes
            ctx.warnings.append(
                f"format_texte markdown : {len(ctx.tree.styles)} note(s) mise(s) en forme (gras, italique, liens) "
                "enregistrée(s) en texte brut, sans leur mise en forme : le backend fichier (GEDCOM) ne la conserve "
                "pas ; seul le backend gramps l'écrit dans Gramps Web.")
        record = {
            "jeton": token, "type": "modification", "empreinte_base": _digest(before), "resultat": after,
            "message": message, "operations": operations, "resume": ctx.summary, "references": ctx.refs}
        if garde_visage is not None:
            record["garde_visage"] = garde_visage
        self.tokens.create(record)
        return {
            "jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, "resume": ctx.summary,
            "references_creees": ctx.refs, "diff": tree_diff(before, after, cibles=targets(ctx, operations),
                                                             etiquettes=lignes_arbres(tree, ctx.tree)
                                                             + lignes_doublons(tree, ctx.tree)),
            "nouvelles_alertes_coherence": new_alerts(tree, ctx.tree), "avertissements": ctx.warnings,
            "message_de_commit": message, "consigne": CONSIGNE,
        }

    def propose_undo(self, reference: str) -> dict:
        """Annulation d'un commit (git revert) : même contrat, diff puis accord explicite."""
        self._frozen()
        entry = next((e for e in self.store.log(200, "arbre.ged") if e["commit"].startswith(reference)), None)
        if not entry or not reference:
            raise ProposalError(f"Commit introuvable dans l'historique de l'arbre : {reference!r}")
        base = self.store.text()
        diff = self.store.show(entry["commit"])
        fichiers = self.store.files(entry["commit"])
        perdues = self._exclusions_defaites(entry["commit"], base)
        token = self.tokens.create({"type": "annulation", "commit": entry["commit"],
                                    "empreinte_base": _digest(base), "fichiers": fichiers,
                                    "resume": [f"Annulation du commit {entry['commit']} : "
                                               f"{entry['message'].splitlines()[0]}",
                                               *(ligne_exclusion_perdue(p) for p in perdues)]})
        out = {"jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, "annule": entry,
               "fichiers_annules": fichiers, "diff_annule": diff[:20000], "consigne": CONSIGNE,
               "avertissements": [avis_exclusion_perdue(p, "ne le sera plus après cette annulation",
                                                        REMEDE_ANNULATION) for p in perdues]}
        autres = [f for f in fichiers if f != "arbre.ged"]
        if autres:
            out["attention"] = (f"L'annulation défait tout le commit, y compris {', '.join(autres)} "
                                "(voir diff_annule).")
        return out

    def _exclusions_defaites(self, commit: str, base: str) -> list:
        """Personnes (par uid) dont le commit à annuler a posé le marqueur d'exclusion (ou qu'il a ajoutées avec) et
        qui le portent encore : l'annulation le leur retire, ou les retire, sans marquer_exclu."""
        def exclus(texte: str) -> set[str]:
            try:
                return {p.uid for p in read_gedcom(texte)[0].personnes.values() if p.exclu} if texte.strip() else set()
            except ValueError:
                return set()
        poses = exclus(self.store.text_at(commit)) - exclus(self.store.text_at(f"{commit}^"))
        return [p for p in read_gedcom(base)[0].personnes.values() if p.exclu and p.uid in poses] if poses else []

    def apply(self, token: str) -> dict:
        """Sous verrou : vérification, écriture atomique, commit, puis seulement consommation du jeton (#38, #44).
        Si le commit échoue, l'arbre précédent est restauré et le jeton reste valable (reprise possible)."""
        with verrou(self.store.dir), ExitStack() as pile:
            record = self.tokens.peek(token)
            exiger_type(record, "modification", "annulation")
            self._frozen()
            avant = self.store.text()
            if _digest(avant) != record["empreinte_base"]:
                self.tokens.consume(token)
                raise ProposalError("L'arbre a changé depuis la proposition : la reformuler sur l'état actuel.")
            if garde := record.get("garde_visage"):
                from ..visages_git import TreeStoreSansReseau

                if not isinstance(self.store, TreeStoreSansReseau):
                    raise ProposalError("Rattachement refusé : Git doit s'exécuter dans le processus local isolé.")
                if self.store.remote:
                    raise ProposalError("Rattachement local refusé : un envoi Git distant est configuré.")
                try:
                    pile.enter_context(_verrou_registre_visage(garde))
                    verifier_garde_visage(garde)
                except (ImportError, OSError, KeyError, TypeError, ValueError) as exc:
                    self.tokens.consume(token)
                    raise ProposalError("La photographie ou les décisions ont changé : reformuler la proposition.") from exc
            if record.get("type") == "annulation":
                try:
                    commit = self.store.revert(record["commit"])
                except GitError as exc:
                    raise ProposalError(f"Annulation impossible ({exc}) : rien n'a changé, le jeton reste "
                                        "valable.") from exc
                self.tokens.consume(token)
                return {"commit": commit, "ecrit": True, "commite": True, "resume": record["resume"]}
            self.store.commit_internes()
            self.store.write_text(record["resultat"])
            try:
                commit = self.store.commit(validated(record["message"], token))
            except GitError as exc:
                self.store.write_text(avant)
                raise ProposalError(f"Échec du commit ({exc}) : arbre restauré à l'état précédent, jeton "
                                    "toujours valable ; corriger le dépôt Git puis relancer arbre_appliquer.") from exc
            self.tokens.consume(token)
        return {"commit": commit, "ecrit": True, "commite": True, "resume": record["resume"],
                "references_creees": record["references"]}

    def cancel(self, token: str) -> bool:
        return self.tokens.cancel(token)

    def pending(self) -> list[dict]:
        return self.tokens.pending()

    def history(self, limit: int = 20) -> list[dict]:
        return self.store.log(limit)
