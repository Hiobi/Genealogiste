"""Backend « gramps » : Gramps Web est la source de vérité, Sosa y écrit en direct par transactions.

Même contrat qu'en mode fichier : proposition -> diff -> accord explicite -> écriture.
- Session : chargement complet au premier besoin, puis rafraîchissement incrémental (au plus toutes les
  ``ttl`` secondes en lecture, toujours avant de proposer et d'appliquer). Preuve, cohérence, ascendance
  sont calculées localement sur l'arbre lu.
- Une proposition validée = une transaction atomique dont le message = justification + sources.
- Conflit (objet modifié dans l'interface depuis la proposition) : refus, rechargement, nouveau diff,
  nouvel accord ; jamais ``force``.
- Annulation : transaction inverse (``undo``) de la transaction enregistrée, après accord.
- Notes de preuve ``Genealogiste:auto`` (historique ``Sosa:auto``) recalculées à chaque écriture (et sur demande).
- Types personnalisés qui doublonnent un type standard normalisés par une transaction explicite
  (:meth:`GrampsBackend.propose_types`, #273).
- Marqueurs ``Sosa-*`` / ``Sosa:auto`` migrés vers ``Genealogiste-*`` / ``Genealogiste:auto`` par une transaction
  explicite (:meth:`GrampsBackend.propose_marqueurs`, #182).
- Réglages de la base écrits hors transaction Gramps (fiche du chercheur, signets : #282) : même contrat, par jeton,
  journal d'intention et annulation, mais l'annulation est celle de Genealogiste (état antérieur mémorisé, conflit
  détecté), pas celle de l'historique du serveur (:meth:`GrampsBackend.propose_chercheur`,
  :meth:`GrampsBackend.propose_signets`).
- Vivants marqués privés (#264) : pose et retrait du drapeau privé toujours par proposition
  (:meth:`GrampsBackend.propose_protection` ; ``prive_vivants="propose"`` ou ``marquer_vivant`` ``prive`` : ajoutée
  au diff de la proposition en cours) ; trace dans le journal local (module ``vivants``).
- Journal local ``gramps-transactions.jsonl`` (pour l'annulation) ; miroir Git optionnel de l'arbre.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from contextlib import ExitStack
from datetime import UTC, date, datetime
from pathlib import Path

from ..chemins import CheminAmbigu, CheminRefuse, localiser
from ..coherence import check_tree as alertes_coherence
from ..etiquettes import lignes_arbres
from ..fichiers import LecteurJsonl, ajouter_jsonl
from ..gedcom.mapping import write_gedcom
from ..models import Tree
from ..taches import lignes as lignes_taches
from ..tree.ops import avis_exclusion_perdue, ligne_exclusion_perdue
from ..tree.proposals import (
    CONSIGNE,
    REMEDE_ANNULATION,
    TTL_SECONDS,
    ProposalError,
    TokenStore,
    _verrou_registre_visage,
    exiger_type,
    new_alerts,
    prepare,
    targets,
    tree_diff,
    validated,
    verifier_garde_visage,
)
from ..tree.store import TreeStore
from . import reglages as rg
from .client import ConflictError, GrampsClient, GrampsError
from .mapping import (
    A_FICHIER,
    GrampsDb,
    ReadInfo,
    _attr_value,
    _strip_change,
    apply_items,
    dater_lieux,
    diff,
    est_commune,
    etiquettes_en_double,
    etiquettes_gerees,
    gramps_to_tree,
    liens_internes_changes,
    lignes_doublons,
    lignes_etiquettes,
    personne_exclue,
    migrer_marqueurs,
    normaliser_types,
    proof_only,
    summarize,
    touched_keys,
    tree_to_gramps,
)

MAX_PREVIEW_OBJECTS = 40


def _racines_media(data_dir: Path, media_dir) -> tuple:
    """Racines d'un média : le répertoire de données puis media_dir (un dossier, ou la suite des racines de
    Config.media_racines après les données : répertoire des médias, arborescence des pièces)."""
    if media_dir is None:
        return (data_dir,)
    if isinstance(media_dir, (str, Path)):
        return (data_dir, Path(media_dir))
    return (data_dir, *media_dir)


def _local_media(local: str, data_dir: Path, media_dir=None) -> Path:
    """Fichier d'un média : confiné aux racines autorisées, résolu par la règle unique de chemins.localiser
    (#192, #193 : relatif essayé dans l'ordre, refusé s'il désigne des fichiers différents sous deux racines)."""
    return localiser(_racines_media(data_dir, media_dir), local)


def media_pending(db: GrampsDb, data_dir: Path, handles: set[str] | None = None,
                  media_dir=None) -> tuple[list[dict], list[str]]:
    """Fichiers locaux à envoyer (somme MD5 différente de celle de Gramps) et fichiers locaux absents."""
    todo, missing = [], []
    for h, m in sorted(db.all("Media").items()):
        if handles is not None and h not in handles:
            continue
        local = _attr_value(m, A_FICHIER) or m.get("path") or ""
        if local:
            try:
                p = _local_media(local, data_dir, media_dir)
            except CheminAmbigu as exc:
                missing.append(f"{m.get('gramps_id') or h} : {local} ({exc})")
                continue
            except CheminRefuse:
                missing.append(f"{m.get('gramps_id') or h} : {local} (hors du répertoire de données, refusé)")
                continue
        if not local or not p.is_file():
            if local and not m.get("checksum"):
                missing.append(f"{m.get('gramps_id') or h} : {local}")
            continue
        md5 = hashlib.md5(p.read_bytes()).hexdigest()
        if md5 != (m.get("checksum") or ""):
            todo.append({"handle": h, "id": m.get("gramps_id") or h, "fichier": local, "chemin": str(p),
                         "mime": m.get("mime") or "", "checksum": m.get("checksum") or "",
                         "taille_octets": p.stat().st_size})
    return todo, missing


def media_upload(client: GrampsClient, todo: list[dict]) -> dict:
    sent, errors = [], []
    for t in todo:
        try:
            client.upload_media(t["handle"], Path(t["chemin"]).read_bytes(), t["mime"], t["checksum"])
            sent.append(f"{t['id']} : {t['fichier']}")
        except (GrampsError, OSError) as exc:
            errors.append(f"{t['id']} : {exc}")
    return {"envoyes": sent, "erreurs": errors}


TREE_FILE = "GRAMPS_ARBRE.json"


def check_tree(client: GrampsClient, data_dir: Path) -> str:
    """Un répertoire de données = un arbre Gramps Web : l'arbre du compte est enregistré à la première connexion,
    puis tout autre arbre est refusé (journal, propositions, miroir Git et notes ne doivent jamais se mélanger)."""
    tree = client.tree()
    if not tree:
        return ""  # serveur qui n'indique pas l'arbre : rien à comparer
    path = Path(data_dir) / TREE_FILE
    if path.exists():
        known = json.loads(path.read_text(encoding="utf-8"))
        if known.get("tree") != tree:
            raise GrampsError(
                f"Ce répertoire de données ({data_dir}) appartient à l'arbre Gramps Web {known.get('tree')!r} "
                f"(compte {known.get('compte', '?')}), pas à l'arbre {tree!r} du compte {client._user!r}. Un arbre = "
                "un répertoire de données : définir un autre GENEALOGISTE_DATA_DIR pour cet arbre (docs/gramps-web.md, "
                f"« Plusieurs arbres »). Si le changement est voulu, supprimer {TREE_FILE} après avoir vérifié.")
        return tree
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"tree": tree, "url": client.base.removesuffix("/api"), "compte": client._user,
                                "date": _now()}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return tree


def exiger_ecriture(client: GrampsClient) -> None:
    """Point commun des propositions et écritures : compte sans droit d'écriture refusé avant tout calcul (#265)."""
    try:
        client.exiger_ecriture()
    except GrampsError as exc:
        raise ProposalError(str(exc)) from exc


MASSIVE_OBJECTS = 50  # au-delà, pour moins de MASSIVE_OPERATIONS opérations : avertissement explicite
MASSIVE_OPERATIONS = 5


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _label(item: dict) -> str:
    o = item.get("new") or item.get("old") or {}
    gid = o.get("gramps_id") or o.get("name") or item["handle"]
    return f"{item['type']} {item['_class']} {gid}"


class GitMirror:
    """Miroir Git optionnel : arbre Gramps exporté en GEDCOM 7 dans le dépôt des données, un commit par
    transaction ; les modifications faites hors de Genealogiste sont commitées à la synchronisation suivante."""

    def __init__(self, store: TreeStore):
        self.store = store

    def sync(self, tree: Tree, message: str) -> str:
        self.store.ensure()
        text = write_gedcom(tree)
        if self.store.path.read_text(encoding="utf-8") == text:
            return ""
        self.store.commit_internes()
        self.store.write_text(text)
        return self.store.commit(message)


class GrampsBackend:
    name = "gramps"

    def __init__(self, client: GrampsClient, data_dir: Path, proposals_dir: Path, exiger_source: bool = True,
                 strict: bool = False, ttl: float = 30.0, mirror: GitMirror | None = None,
                 clock=time.monotonic, notes_auto: str = "true", media_dir=None,
                 media=None, forme: str = "genealogiste", notes_liens: bool = False, taches: bool = False,
                 prive_vivants: str = "off", registre=None):
        self.registre = registre  # références consultées : contrôle du contexte d'un billet (#291)
        self.prive_vivants = prive_vivants  # off | propose (GENEALOGISTE_GRAMPS_PRIVE_VIVANTS, #264)
        self.taches = taches  # tâches de Gramps Web lues et écrites (GENEALOGISTE_GRAMPS_TACHES, #263)
        self.notes_liens = notes_liens  # liens internes gramps:// dans les notes générées (#279)
        self.forme = forme  # forme écrite des marqueurs (GENEALOGISTE_MARQUEURS, #182)
        self.client = client
        self.media = media  # résolution des fichiers d'ajouter_media (Config.media_reference)
        # racines des médias après les données (dossier, ou suite de Config.media_racines : #193)
        self.media_dir = (Path(media_dir) if isinstance(media_dir, (str, Path)) else tuple(media_dir)) \
            if media_dir else None
        self.tokens = TokenStore(proposals_dir)
        self.data_dir = Path(data_dir)
        self.log_path = self.data_dir / "gramps-transactions.jsonl"
        # lecture incrémentale du journal (#447) : il n'est relu et réanalysé que pour ses lignes nouvelles
        self._lecteur_log = LecteurJsonl(self.log_path)
        self.lignes_corrompues: list[int] = []
        self.exiger_source = exiger_source
        self.strict = strict
        self.ttl = ttl
        self.mirror = mirror
        self.clock = clock
        self.notes_auto = notes_auto  # true | modifies | false (GENEALOGISTE_GRAMPS_NOTES_AUTO)
        self.db: GrampsDb | None = None
        # Lecture de self.db (arbre, ReadInfo), liée à l'objet base dont elle est tirée : une base remplacée
        # (rafraîchissement, écriture) n'est jamais servie avec la lecture d'une autre (#447).
        self._lu: tuple[GrampsDb, Tree, ReadInfo] | None = None
        self._cache_derives: tuple | None = None  # (arbre lu, jour, {gedcom, alertes}) : _derives
        self._read_at = -1e18
        self.last_refresh: dict = {}
        # État de session partagé (self.db, self._lu, rafraîchissement) : les outils de lecture et les gardes des
        # outils réseau lisent l'arbre pendant qu'un outil d'arbre propose ou applique (#151, #447). La base n'est
        # jamais modifiée sur place : chaque changement en produit une nouvelle (copie sur écriture), publiée
        # sous ce verrou avec sa lecture.
        self.verrou = threading.RLock()

    @property
    def _tree(self) -> Tree | None:
        """Arbre lu de la base courante, s'il est déjà calculé (compatibilité)."""
        lu = self._lu
        return lu[1] if lu is not None and lu[0] is self.db else None

    # ------------------------------------------------------------------ lecture
    def snapshot(self, fresh: bool = True) -> GrampsDb:
        """Base Gramps de la session (chargée une fois, puis rafraîchie de façon incrémentale)."""
        with self.verrou:
            if self.db is None:
                check_tree(self.client, self.data_dir)
                self.db = self.client.load_all()
                self._read_at = self.clock()
                self.last_refresh = {"chargement_complet": self.db.count()}
                self._changed("Miroir de Gramps Web (synchronisation)")
            elif fresh or self.clock() - self._read_at > self.ttl:
                # base inchangée : même objet, lecture (arbre) conservée ; sinon nouvel objet (copie sur écriture)
                self.db, report = self.client.refresh(self.db)
                self._read_at = self.clock()
                self.last_refresh = report
                if report:
                    self._changed("Modifications externes (Gramps Web)")
            return self.db

    def _changed(self, title: str) -> None:
        """Modifications constatées hors de Genealogiste : commitées dans le miroir Git à la synchronisation."""
        if self.mirror:
            self.mirror.sync(self._lecture(self.db)[1], f"{title}\n\nÉtat de l'arbre Gramps Web constaté le {_now()} "
                             f"(modifications hors de Genealogiste : interface ou autre client) : "
                             f"{json.dumps(self.last_refresh, ensure_ascii=False)}")

    def _lecture(self, db: GrampsDb) -> tuple[GrampsDb, Tree, ReadInfo]:
        """(base, arbre, ReadInfo) de ``db``, calculés une fois par objet base (sous le verrou)."""
        with self.verrou:
            lu = self._lu
            if lu is None or lu[0] is not db:
                tree, info = gramps_to_tree(db, self.taches)
                lu = (db, tree, info)
                if db is self.db:
                    self._lu = lu
            return lu

    def _derives(self, tree: Tree) -> dict:
        """GEDCOM et alertes de cohérence de l'arbre lu (base du diff de chaque proposition), calculés une fois par
        arbre et par jour (#447). L'arbre lu n'est jamais modifié : prepare travaille sur une copie."""
        cle = (tree, date.today())
        with self.verrou:
            if self._cache_derives is not None and self._cache_derives[0] is tree and self._cache_derives[1] == cle[1]:
                return self._cache_derives[2]
        out = {"gedcom": write_gedcom(tree), "alertes": alertes_coherence(tree)}
        with self.verrou:
            self._cache_derives = (*cle, out)
        return out

    def _publier(self, db: GrampsDb) -> None:
        """Remplace la base de session (écriture, médias relus) ; sa lecture sera recalculée à la demande."""
        with self.verrou:
            self.db = db

    def etat(self, fresh: bool = True) -> tuple[GrampsDb, Tree, ReadInfo]:
        """Base et arbre lu cohérents (même instant), rafraîchis si demandé : propositions."""
        with self.verrou:
            return self._lecture(self.snapshot(fresh=fresh))

    def load(self, fresh: bool = False) -> Tree:
        return self.etat(fresh=fresh)[1]  # rafraîchie seulement si périmée (ttl) ou demandée

    def info(self) -> dict:
        return {"url": self.client.base.removesuffix("/api"), "objets": self.db.count() if self.db else None,
                "dernier_rafraichissement": self.last_refresh, "miroir_git": bool(self.mirror),
                "transactions_journalisees": len(self.transactions(1000))}

    # ------------------------------------------------------------------ propositions
    def _preview(self, items: list[dict], db: GrampsDb | None = None) -> dict:
        out = {"bilan": summarize(items), "objets": [_label(i) for i in items[:MAX_PREVIEW_OBJECTS]]
               + ([f"… {len(items) - MAX_PREVIEW_OBJECTS} autre(s)"] if len(items) > MAX_PREVIEW_OBJECTS else [])}
        if db is not None:
            gerees = etiquettes_gerees(db, items)
            out["dont_notes_de_preuve_seules"] = sum(proof_only(i, gerees) for i in items)
            if lignes := lignes_etiquettes(db, items):  # #262 : une ligne par objet étiqueté
                out["etiquettes"] = lignes
        if liens := liens_internes_changes(items):  # #279 : notes dont les liens internes gramps:// changent
            out["liens_internes"] = liens
        return out

    @staticmethod
    def _doublons(db: GrampsDb, items: list[dict]) -> list[str]:
        """Avertissement : étiquette posée dont le nom est porté par plusieurs objets Tag de Gramps Web."""
        doubles = etiquettes_en_double(db)
        poses = {h for it in items if it["_class"] != "Tag" and it.get("new")
                 for h in set(it["new"].get("tag_list") or []) - set((it.get("old") or {}).get("tag_list") or [])}
        return [f"Étiquette « {nom} » présente {len(hs)} fois dans Gramps Web (handles {', '.join(hs)}) : la première "
                "dans l'ordre de priorité est utilisée ; rien n'est fusionné (à corriger dans Gramps Web si voulu)."
                for nom, hs in sorted(doubles.items()) if hs[0] in poses]

    def _massive(self, items: list[dict], preview: dict, n_ops: int) -> str:
        if len(items) <= MASSIVE_OBJECTS or n_ops >= MASSIVE_OPERATIONS:
            return ""
        proof = preview.get("dont_notes_de_preuve_seules", 0)
        return (f"Transaction massive : {len(items)} objets Gramps pour {n_ops} opération(s), dont {proof} portant "
                f"seulement sur des notes de preuve générées (Genealogiste:auto) et {len(items) - proof} réellement modifiés. "
                "Cause probable : première écriture sur cette base, recalcul global des notes de preuve ou "
                "changement de GENEALOGISTE_GRAMPS_NOTES_LIENS (liens internes ajoutés ou retirés par ce recalcul). "
                "Pour l'éviter : GENEALOGISTE_GRAMPS_NOTES_AUTO=modifies (recalcul limité aux objets touchés) "
                "ou false (aucune note générée).")

    def propose(self, operations: list[dict], titre: str, justification: str,
                sources: list[str] | None = None, all_notes: bool = False, structure: bool = False,
                *, garde_visage: dict | None = None) -> dict:
        if garde_visage:
            with self.verrou, self.client.arbre_verrouille(garde_visage["arbre_gramps"]):
                return self._proposer(operations, titre, justification, sources, all_notes, structure, garde_visage)
        return self._proposer(operations, titre, justification, sources, all_notes, structure, None)

    def _proposer(self, operations: list[dict], titre: str, justification: str,
                  sources: list[str] | None, all_notes: bool, structure: bool, garde_visage: dict | None) -> dict:
        exiger_ecriture(self.client)  # avant la lecture de l'arbre et le calcul du diff
        db, tree, info = self.etat(fresh=True)
        etat_original = self._verifier_contexte_visage(garde_visage, db, tree) if garde_visage else ""
        ctx, token, message = prepare(tree, operations, titre, justification, sources, self.exiger_source,
                                      self.media, self.name, self.taches, self.registre)
        only = touched_keys(tree, ctx.tree) if self.notes_auto == "modifies" and not all_notes else None
        avis: list[str] = []
        new = tree_to_gramps(ctx.tree, base=db, strict=self.strict, generated=self.notes_auto != "false", only=only,
                             structure=structure, forme=self.forme, liens=self.notes_liens, recalcul=all_notes,
                             avis=avis, taches=self.taches, lecture=(tree, info))
        base = self._derives(tree)
        protection = None
        if ctx.proteger or self.prive_vivants == "propose":
            new, protection = self._proteger_dans(db, tree, ctx, new)
        items = diff(db, new, info=info if not self.taches else None)  # diff lit la base sans les tâches
        if not items:
            raise ProposalError("La proposition ne modifie rien.")
        if garde_visage:
            self._verifier_effets_visage(garde_visage, db, items)
        preview = self._preview(items, db)
        if protection and protection["lignes"]:
            preview["prive_vivants"] = protection["lignes"]
        medias = {i["handle"] for i in items if i["_class"] == "Media" and i["type"] != "delete"}
        if medias:
            todo, missing = media_pending(new, self.data_dir, medias, self.media_dir)
            preview["fichiers_a_envoyer"] = [f"{t['id']} : {t['fichier']} ({t['taille_octets']} octets)" for t in todo]
            if missing:
                preview["fichiers_absents"] = missing
        warnings = list(ctx.warnings) + avis + self._doublons(db, items)
        if protection:
            warnings += protection["avertissements"]
        if w := self._massive(items, preview, len(operations)):
            warnings.append(w)
        record = {"jeton": token, "type": "transaction", "items": items, "message": message,
                  "operations": operations, "resume": ctx.summary, "references": ctx.refs}
        if garde_visage:
            record["garde_visage"] = garde_visage
            preview["original"] = etat_original
        if protection and protection["enregistrement"]:
            record["protection"] = protection["enregistrement"]
        self.tokens.create(record)
        out = {
            "jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, "resume": ctx.summary,
            "references_creees": ctx.refs, "transaction_gramps": preview,
            "diff": tree_diff(base["gedcom"], write_gedcom(ctx.tree), "Gramps Web", targets(ctx, operations),
                              lignes_arbres(tree, ctx.tree) + lignes_taches(tree, ctx.tree) + lignes_doublons(items)),
            "nouvelles_alertes_coherence": new_alerts(tree, ctx.tree, base["alertes"]),
            "avertissements": warnings, "message_de_transaction": message, "consigne": CONSIGNE,
        }
        if protection:
            out["prive_vivants"] = protection["bilan"]
        return out

    def _verifier_contexte_visage(self, garde: dict, db: GrampsDb, tree: Tree) -> str:
        """Refuse les effets automatiques et tout changement d'arbre ou de fichier.

        Renvoie l'état de l'original sur le serveur : « present » (relu, identique) ou « absent » (envoi
        explicitement autorisé dans la garde)."""
        if (self.mirror is not None or self.notes_auto != "false" or self.notes_liens or self.taches
                or self.prive_vivants != "off"):
            raise ProposalError("Rattachement refusé : notes, tâches, protection ou miroir automatiques actifs.")
        if (self.client.base != garde.get("destination") or self.client._user != garde.get("compte")
                or not self.client.tree_id or self.client.tree_id != garde.get("arbre_gramps")):
            raise ProposalError("Destination ou arbre Gramps Web modifié.")
        if hashlib.sha256(write_gedcom(tree).encode()).hexdigest() != garde.get("arbre_sha256"):
            raise ProposalError("L'arbre Gramps Web a changé depuis la revue.")
        try:
            verifier_garde_visage(garde)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise ProposalError("La photographie ou les décisions ont changé depuis la revue.") from exc
        medias = [m for m in db.all("Media").values() if m.get("gramps_id") == garde.get("media")]
        if len(medias) != 1 or medias[0].get("private"):
            raise ProposalError("Le média Gramps Web doit exister et être non privé.")
        try:
            chemin = _local_media(_attr_value(medias[0], A_FICHIER) or medias[0].get("path") or "",
                                  self.data_dir, self.media_dir)
            if chemin != Path(garde["photo"]):
                raise ValueError("référence du média différente")
        except (OSError, ValueError) as exc:
            raise ProposalError("La référence du média Gramps Web diffère de la photographie revue.") from exc
        todo, absents = media_pending(db, self.data_dir, {medias[0]["handle"]}, self.media_dir)
        if absents or (todo and (len(todo) != 1 or Path(todo[0]["chemin"]) != Path(garde["photo"]))):
            raise ProposalError("Le fichier local Gramps Web n'est pas disponible ou ne correspond pas.")
        if todo:
            raise ProposalError(
                "Le média n'a aucune somme enregistrée dans Gramps Web : l'envoyer d'abord avec gramps_envoyer_medias."
                if not todo[0]["checksum"] else
                "La somme enregistrée dans Gramps Web diffère de la photographie revue : remplacement refusé.")
        etat = self.etat_original(medias[0]["handle"], Path(garde["photo"]), garde["photo_sha256"])
        if etat == "absent" and garde.get("envoi_original") is not True:
            raise ProposalError("Le fichier original est absent du serveur Gramps Web : son envoi exige un accord "
                                "explicite distinct.")
        return etat

    def etat_original(self, handle: str, chemin: Path, sha256: str) -> str:
        """Compare le fichier du serveur à la photographie locale : « present » s'il est relu identique octet
        pour octet, « absent » si l'objet existe avec la bonne somme mais sans fichier. Lecture seule."""
        try:
            local = chemin.read_bytes()
        except OSError as exc:
            raise ProposalError("Photographie locale illisible.") from exc
        if hashlib.sha256(local).hexdigest() != sha256:
            raise ProposalError("La photographie a changé depuis la revue.")
        try:
            objet = self.client.get("Media", handle)
            if objet is None or objet.get("checksum") != hashlib.md5(local).hexdigest():
                raise ProposalError("Le média a été modifié ou supprimé dans Gramps Web.")
            distant = self.client.empreinte_fichier_media(handle, len(local))
        except GrampsError as exc:
            raise ProposalError(f"Présence du fichier sur le serveur Gramps Web non vérifiable : {exc}") from exc
        if distant is None:
            return "absent"
        if distant["octets"] != len(local) or distant["sha256"] != sha256:
            raise ProposalError("Le fichier présent sur le serveur Gramps Web diffère de la photographie revue.")
        return "present"

    def _envoyer_original_visage(self, garde: dict, db: GrampsDb) -> dict:
        """Dépose l'original absent, sans remplacement possible, puis le relit pour confirmer l'identité."""
        media = next(m for m in db.all("Media").values() if m.get("gramps_id") == garde["media"])
        chemin = Path(garde["photo"])
        try:
            contenu = chemin.read_bytes()
        except OSError as exc:
            raise ProposalError("Photographie locale illisible ; aucun envoi.") from exc
        if hashlib.sha256(contenu).hexdigest() != garde["photo_sha256"]:
            raise ProposalError("La photographie a changé depuis la revue ; aucun envoi.")
        md5 = hashlib.md5(contenu).hexdigest()
        trace = {"media": garde["media"], "handle": media["handle"], "md5": md5, "octets": len(contenu)}
        try:
            self.client.upload_media_manquant(media["handle"], contenu, media.get("mime") or "", md5)
        except ConflictError as exc:
            raise ProposalError(f"{exc} Aucune transaction envoyée.") from exc
        except GrampsError as exc:
            raise ProposalError(f"Envoi de l'original non confirmé ({exc}). Aucune transaction envoyée ; la présence "
                                "du fichier sera revérifiée au prochain essai.") from exc
        if self.etat_original(media["handle"], chemin, garde["photo_sha256"]) != "present":
            raise ProposalError("L'original envoyé n'a pas été retrouvé sur le serveur ; aucune transaction envoyée.")
        return trace

    def _verifier_effets_visage(self, garde: dict, db: GrampsDb, items: list[dict]) -> None:
        """Accepte uniquement l'ajout d'une référence média aux personnes validées."""
        medias = [m for m in db.all("Media").values() if m.get("gramps_id") == garde["media"]]
        if len(medias) != 1:
            raise ProposalError("Média Gramps Web introuvable.")
        handle = medias[0]["handle"]
        personnes = set(garde["personnes"])
        for item in items:
            if item.get("_class") != "Person" or item.get("type") != "update":
                raise ProposalError("Effets annexes Gramps Web non maîtrisés, proposition refusée.")
            ancien, nouveau = dict(item["old"]), dict(item["new"])
            if ancien.get("gramps_id") not in personnes or nouveau.get("gramps_id") != ancien.get("gramps_id"):
                raise ProposalError("Personne inattendue dans la proposition.")
            anciennes = ancien.pop("media_list", [])
            nouvelles = nouveau.pop("media_list", [])
            if ancien != nouveau or any(ref not in nouvelles for ref in anciennes):
                raise ProposalError("Modification annexe de personne ou de régions de média refusée.")
            ajouts = list(nouvelles)
            for ref in anciennes:
                if ref not in ajouts:
                    raise ProposalError("Suppression d'une référence média existante refusée.")
                ajouts.remove(ref)
            if len(ajouts) != 1 or ajouts[0].get("ref") != handle:
                raise ProposalError("Références média inattendues dans la proposition.")

    # ------------------------------------------------------------------ vivants et privé (#264)
    def _proteger_dans(self, db: GrampsDb, tree: Tree, ctx, new: GrampsDb) -> tuple[GrampsDb, dict | None]:
        """Pose du privé ajoutée au diff de la proposition en cours : vivants désignés par ``marquer_vivant``
        ``prive: true`` et, en mode ``propose``, vivants touchés par la proposition (personnes modifiées, membres des
        familles modifiées). Seuls des objets non privés dans Gramps sont marqués ; ligne par ligne dans le diff."""
        from .. import privacy
        from . import vivants as vv

        presumes = privacy.living_ids(ctx.tree)
        touches = {k[1] for k in touched_keys(tree, ctx.tree) if k[0] == "Person"}
        concernes = set(ctx.proteger)
        if self.prive_vivants == "propose":
            concernes |= touches
        gh = {o.get("gramps_id"): h for h, o in new.all("Person").items()}
        cibles = {gh[p]: p for p in sorted(concernes & presumes) if p in gh}
        avis = []
        actives = vv.protections_actives(self.transactions(1_000_000))
        anciens = sorted({m for k, x in actives.items() for m in x.get("motifs") or []
                          if k[0] == "Person" and m in touches and m not in presumes})
        if anciens:
            avis.append(f"{', '.join(anciens)} : plus présumé(e)(s) vivant(e)(s) ; le privé posé par Genealogiste "
                        "n'est pas retiré par cette proposition : gramps_proteger_vivants propose son retrait.")
        if not cibles:
            return new, ({"lignes": [], "enregistrement": [], "avertissements": avis, "bilan": {"personnes": []}}
                         if avis else None)
        per = vv.perimetre(new, cibles, billets=False,
                           vivants={h: o.get("gramps_id") for h, o in new.all("Person").items()
                                    if o.get("gramps_id") in presumes})
        poser = dict(per["poser"])
        for h, p in cibles.items():  # personne déjà marquée privée par l'opération : posée par le plugin aussi
            b = db.get("Person", h)
            if (b is None or not b.get("private")) and new.get("Person", h).get("private"):
                poser.setdefault(("Person", h), [p])
        out = vv.avec_prive(new, poser) if poser else new
        for k, m in vv.notes_generees(out, ctx.tree, set(cibles.values()),
                                      lambda c: bool((out.get(*c) or {}).get("private"))).items():
            poser.setdefault(k, m)
        out = vv.avec_prive(new, poser) if poser else new
        lignes = vv.lignes(out, poser, "privé posé")
        avis += [f"{c} {vv.gid(out, k)} : {r}" for k, r in sorted(per["partages"].items())
                 for c in [k[0]]]
        avis += [f"{k[0]} {vv.gid(out, k)} rendu privé : {r}" for k, r in sorted(per["masques"].items())]
        notes = [k for k in poser if k[0] == "Note"]
        if notes:
            avis.append(vv.NOTES_HORS_MODELE.format(n=len(notes)))
        bilan = {"personnes": sorted(cibles.values()), "objets": len(poser),
                 "par_classe": vv.par_classe(poser), "partages": len(per["partages"])}
        return out, {"lignes": lignes, "enregistrement": vv.enregistrement(out, poser), "avertissements": avis,
                     "bilan": bilan}

    def propose_protection(self, personnes: list[str] | None = None, limite: int = 100,
                           retraits: bool = True) -> dict:
        """Pose (et retrait, au décès) du drapeau privé des personnes présumées vivantes et de leurs données propres
        (#264) : bilan, puis une transaction (jeton, accord explicite, journalisée et annulable). Idempotent : rien à
        faire, pas de jeton. ``limite`` : personnes par lot (relancer pour la suite)."""
        from .. import privacy
        from . import vivants as vv

        exiger_ecriture(self.client)
        if limite < 1:
            raise ProposalError("limite : 1 personne au moins par lot")
        db, tree, _ = self.etat(fresh=True)
        presumes = privacy.living_ids(tree)
        inconnus = sorted(set(personnes or []) - set(tree.personnes))
        if inconnus:
            raise ProposalError(f"Personnes inconnues : {', '.join(inconnus)}")
        gh = {o.get("gramps_id"): h for h, o in db.all("Person").items()}
        tous = {gh[p]: p for p in sorted(presumes) if p in gh and (personnes is None or p in personnes)}
        lies = {gh[p]: p for p in presumes if p in gh}
        per = vv.perimetre(db, tous, billets=personnes is None, vivants=lies)
        # ordre des lots : personnes encore publiques d'abord (une personne déjà privée n'y figure que pour une
        # famille ou une donnée propre restée publique)
        qui = sorted({m for v in per["poser"].values() for m in v if m in presumes},
                     key=lambda p: (("Person", gh[p]) not in per["poser"], p))
        reste = 0
        garde = set(tous.values())
        if len(qui) > limite:
            garde = set(qui[:limite])
            complet = per["poser"]
            per = vv.perimetre(db, {h: p for h, p in tous.items() if p in garde}, billets=personnes is None,
                               vivants=lies)
            qui = qui[:limite]
            reste = len({p for k, v in complet.items() if k not in per["poser"] for p in v if p in presumes})
        poser = dict(per["poser"])
        qui = sorted(qui)
        apres0 = vv.avec_prive(db, poser, True)
        for k, m in vv.notes_generees(db, tree, garde, lambda c: bool((apres0.get(*c) or {}).get("private"))
                                      ).items():
            poser.setdefault(k, m)
        retirer: dict = {}
        if retraits and personnes is None:
            actives = vv.protections_actives(self.transactions(1_000_000))
            retirer = vv.a_retirer(db, actives, presumes)
            if retirer:  # jamais retiré s'il masque encore un vivant
                encore = vv.perimetre(vv.avec_prive(db, retirer, False), tous, billets=True, vivants=lies)["poser"]
                retirer = {k: v for k, v in retirer.items() if k not in encore}
        apres = vv.avec_prive(vv.avec_prive(db, poser, True), retirer, False)
        cibles_txt = set(tous.values())

        def masques_apres(k) -> bool:
            return bool((apres.get(*k) or {}).get("private"))

        out: dict = {
            "personnes_presumees_vivantes": len(presumes),
            "vivants_non_prives": sum(1 for p in presumes if not tree.personnes[p].prive),
            "a_proteger": {"personnes": qui, "objets": len(poser), "par_classe": vv.par_classe(poser),
                           "reste_apres_ce_lot": reste},
            "partages": [{"classe": k[0], "gramps_id": vv.gid(db, k), "raison": r}
                         for k, r in sorted(per["partages"].items())],
            "references_masquees": [{"classe": k[0], "gramps_id": vv.gid(db, k), "effet": r}
                                    for k, r in sorted(per["masques"].items())],
            "residus": [{k: v for k, v in x.items() if k != "handle"}
                        for x in vv.residus(db, tree, cibles_txt, masques_apres)],
            "retraits": {"personnes": sorted({p for v in retirer.values() for p in v}), "objets": len(retirer)},
            "non_masquable": vv.NON_MASQUABLE,
        }
        if out["residus"]:
            out["residus_conseil"] = ("Objets restant visibles d'un Invité dont le texte nomme une personne masquée : "
                                      "rien n'est modifié ; corriger le texte, ou rendre l'objet privé dans Gramps Web "
                                      "si voulu.")
        notes = [k for k in poser if k[0] == "Note"]
        if notes:
            out["notes_hors_modele"] = vv.NOTES_HORS_MODELE.format(n=len(notes))
        if not poser and not retirer:
            out["note"] = ("Rien à faire : vivants et données propres déjà privés, aucun retrait à proposer."
                           if not reste else "")
            return out
        items = [{"type": "update", "_class": c, "handle": h, "old": db.get(c, h), "new": apres.get(c, h)}
                 for (c, h) in sorted(set(poser) | set(retirer), key=lambda k: (vv.ORDRE.get(k[0], 9), k[1]))]
        message = (f"Protection des vivants dans Gramps Web (#264)\n\n{len(poser)} objet(s) rendu(s) privé(s) pour "
                   f"{len(qui)} personne(s) présumée(s) vivante(s)"
                   + (f" ; {len(retirer)} privé(s) posé(s) par Genealogiste retiré(s) (personnes plus présumées "
                      "vivantes)" if retirer else "")
                   + ". Seul le drapeau privé change.")
        resume = ([f"Privé posé : {len(poser)} objet(s), personnes {', '.join(qui)}"] if poser else []) + \
            ([f"Privé retiré : {len(retirer)} objet(s), personnes {', '.join(out['retraits']['personnes'])}"]
             if retirer else [])
        token = self.tokens.create({"type": "transaction", "items": items, "message": message, "operations": [],
                                    "resume": resume, "references": {},
                                    "protection": vv.enregistrement(db, poser),
                                    "retrait_protection": [{"classe": c, "handle": h} for c, h in sorted(retirer)]})
        preview = self._preview(items)
        preview["prive_vivants"] = vv.lignes(db, poser, "privé posé") + vv.lignes(db, retirer, "privé retiré")
        return {**out, "jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, "transaction_gramps": preview,
                "message_de_transaction": message, "consigne": CONSIGNE}

    def etat_vivants(self) -> dict:
        """Comptes pour le diagnostic et arbre_coherence (#264) : vivants, vivants non privés, privés posés par
        Genealogiste à retirer (personnes plus présumées vivantes). Lecture seule, aucune requête de plus."""
        from .. import privacy
        from . import vivants as vv

        db = self.snapshot(fresh=False)
        tree = self.load()
        presumes = privacy.living_ids(tree)
        retirer = vv.a_retirer(db, vv.protections_actives(self.transactions(1_000_000)), presumes)
        return {"vivants": len(presumes),
                "vivants_non_prives": sorted(p for p in presumes if not tree.personnes[p].prive),
                "a_retirer": sorted({p for v in retirer.values() for p in v}), "objets_a_retirer": len(retirer)}

    def propose_places(self) -> dict:
        """Lieux à plat (titre « Commune, Département, Pays ») rattachés à une hiérarchie Gramps (#11)."""
        return self.propose([], "Hiérarchie des lieux (commune → département → pays)",
                            "Lieux à plat rattachés à leurs lieux englobants, créés ou réutilisés ; les noms relus "
                            "sont identiques et aucun événement n'est modifié.",
                            structure=True)

    def propose_notes(self) -> dict:
        """Recalcul des notes de preuve générées (après des modifications faites dans l'interface)."""
        if self.notes_auto == "false":
            raise ProposalError("Notes de preuve générées désactivées (GENEALOGISTE_GRAMPS_NOTES_AUTO=false).")
        return self.propose([], "Recalcul des notes de preuve (Genealogiste:auto)",
                            "Notes et étiquettes de preuve générées recalculées sur l'état actuel de l'arbre ; "
                            "les notes manuelles ne sont pas touchées.", all_notes=True)

    def propose_marqueurs(self) -> dict:
        """Migration des marqueurs Sosa-* / Sosa:auto vers Genealogiste-* / Genealogiste:auto (#182) : une
        transaction (jeton, accord explicite, journalisée et annulable), sans changement d'identifiant ni de
        valeur. Renvoie {jeton?, bilan, objets, incoherences}."""
        exiger_ecriture(self.client)
        db = self.snapshot(fresh=True)
        items, incoherences = migrer_marqueurs(db)
        out: dict = {"incoherences": incoherences}
        if incoherences:
            out["incoherences_conseil"] = ("Objets portant le même marqueur sous les deux formes avec des valeurs "
                                           "différentes : la nouvelle forme est lue, l'ancienne est conservée "
                                           "intacte. Corriger à la main dans Gramps Web (garder la bonne valeur).")
        if not items:
            return out
        message = ("Migration des marqueurs Sosa → Genealogiste (#182)\n\nAttributs Sosa-* renommés en "
                   "Genealogiste-* et étiquette Sosa:auto en Genealogiste:auto ; valeurs, handles et identifiants "
                   "inchangés.")
        token = self.tokens.create({"type": "transaction", "marqueurs": True, "items": items, "message": message,
                                    "operations": [], "resume": ["Migration des marqueurs Sosa → Genealogiste"],
                                    "references": {}})
        return {**out, "jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, **self._preview(items)}

    def propose_types(self, classes: list[str] | None = None) -> dict:
        """Normalisation des types personnalisés qui doublonnent un type standard (#273) : une transaction (jeton,
        accord explicite, journalisée et annulable) où seul le type change. Renvoie {jeton?, bilan_types, ambigus,
        transaction_gramps}. Sans rien à normaliser : pas de jeton."""
        exiger_ecriture(self.client)
        db = self.snapshot(fresh=True)
        try:
            items, bilan = normaliser_types(db, classes)
        except ValueError as exc:
            raise ProposalError(str(exc)) from exc
        out: dict = {"bilan_types": bilan["par_classe"], "ambigus": bilan["ambigus"]}
        if bilan["ambigus"]:
            out["ambigus_conseil"] = ("Libellés qui désignent plusieurs types standard (ex. « Officiant » : Celebrant "
                                      "ou Officiator) : laissés tels quels, jamais tranchés. Choisir le type dans "
                                      "Gramps Web si voulu.")
        if not items:
            out["note"] = "Rien à normaliser : aucun type personnalisé ne doublonne un type standard."
            return out
        n = sum(len(v) for v in bilan["par_classe"].values())
        message = (f"Normalisation des types personnalisés (#273)\n\n{n} libellé(s) personnalisé(s) remplacé(s) par "
                   "le type standard de Gramps qu'ils désignent ; seul le type change (handles, identifiants, "
                   "valeurs, citations et positions inchangés).")
        resume = [f"Normalisation des types : {cls} « {s} » -> {x['standard']} ({x['objets']} objet(s))"
                  for cls, v in sorted(bilan["par_classe"].items()) for s, x in sorted(v.items())]
        token = self.tokens.create({"type": "transaction", "items": items, "message": message, "operations": [],
                                    "resume": resume, "references": {}})
        return {**out, "jeton": token, "expire_dans_minutes": TTL_SECONDS // 60,
                "transaction_gramps": self._preview(items, db), "message_de_transaction": message,
                "consigne": CONSIGNE}

    # ------------------------------------------------------------------ groupes de noms (#276), LECTURE SEULE
    def groupes_noms(self) -> dict[str, str]:
        """Regroupements globaux de patronymes de Gramps (``GET /api/name-groups/``) : {patronyme: groupe}."""
        return self.client.name_groups()

    def bilan_groupes_noms(self, patronymes: list[str] | None = None, candidats: bool = True) -> dict:
        """Regroupements à proposer d'après les patronymes attestés (:func:`groupes_noms.proposer`), sans jeton et
        sans rien écrire : Gramps Web n'inscrit pas l'écriture d'un groupe de noms dans son historique et ne sait pas
        la défaire (docs/gramps-web.md, « Groupes de noms »), donc elle ne passe pas par proposition -> accord ->
        application -> annulation. La liste ``a_appliquer`` est à poser à la main (procédure) ou par import XML."""
        from . import groupes_noms as gn

        db = self.snapshot(fresh=True)
        existants = self.groupes_noms()
        attestes, propres = gn.patronymes_attestes(db)
        out = gn.proposer(attestes, existants, propres, patronymes, candidats)
        out["groupes_existants"] = [{"patronyme": k, "groupe": v} for k, v in sorted(existants.items())]
        out["patronymes_examines"] = len(attestes)
        out["personnes"] = sum(attestes.values())
        return out

    # ------------------------------------------------------------------ réglages de la base (#282)
    def lire_reglages(self) -> dict:
        """Fiche du chercheur (champs renseignés seulement, jamais les valeurs), signets (identifiants Gramps) et
        formats de nom personnalisés de la base Gramps, en lecture seule."""
        db = self.snapshot(fresh=True)
        fiche = self.client.chercheur()
        etat = self.client.signets_tous()
        perms = self.client.permissions()
        signets = {}
        for espace, handles in etat.items():
            cible = rg.CIBLES[espace]
            signets[cible] = [{"id": rg.gramps_id_de(db, cible, h) or "(objet absent)", "handle": h} for h in handles]
        return {
            "chercheur": {"renseigne": rg.chercheur_renseigne(fiche), "champs_renseignes": rg.champs_renseignes(fiche)},
            "signets": {c: v for c, v in signets.items() if v},
            "formats_noms": [{"numero": n, "nom": nom, "format": fmt, "actif": act}
                             for n, nom, fmt, act in self.client.formats_noms()],
            "droits": {"chercheur_modifiable": perms is None or "EditTree" in perms,
                       "signets_modifiables": perms is None or "EditObject" in perms},
        }

    @staticmethod
    def _nature() -> str:
        return ("Écriture HORS transaction Gramps : elle n'apparaît pas dans l'historique de Gramps Web (onglet "
                "Révisions) et ce dernier ne peut pas l'annuler. L'annulation est celle de Genealogiste "
                "(arbre_annuler_modification) : l'état antérieur est mémorisé et restauré tel quel, et l'annulation "
                "est refusée si l'état a changé depuis (conflit).")

    def propose_chercheur(self, champs: dict) -> dict:
        """Fiche du chercheur : proposition (jeton, accord explicite) -> ``PUT /api/metadata/researcher/`` -> relecture.
        Valeurs fournies par l'utilisateur seulement. Droit EditTree (Owner) requis, vérifié avant tout calcul."""
        try:
            champs = rg.valider_chercheur(champs)
        except rg.ReglageError as exc:
            raise ProposalError(str(exc)) from exc
        exiger_ecriture(self.client)
        perms = self.client.permissions()
        if perms is not None and "EditTree" not in perms:
            raise ProposalError("Écriture de la fiche du chercheur impossible : elle exige le rôle Owner (droit "
                                "EditTree) ; le compte de Genealogiste est Editor. Utiliser un compte Owner, ou saisir "
                                "la fiche dans Gramps (Desktop : Édition > Préférences > Chercheur).")
        avant = self.client.chercheur()
        apres = {**avant, **champs}
        diff_ch = rg.diff_chercheur(avant, apres)
        if not diff_ch:
            raise ProposalError("La proposition ne modifie rien : la fiche a déjà ces valeurs.")
        noms = ", ".join(x["champ"] for x in diff_ch)
        message = (f"Fiche du chercheur de la base Gramps (#282)\n\nChamps modifiés : {noms}. Valeurs fournies par "
                   "l'utilisateur.")
        token = self.tokens.create({"type": "reglage", "reglage": "chercheur", "avant": avant, "apres": apres,
                                    "message": message, "resume": [f"Fiche du chercheur : {noms}"]})
        return {"jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, "reglage": "chercheur",
                "diff": diff_ch, "champs_modifies": [x["champ"] for x in diff_ch],
                "avertissements": ["La fiche du chercheur est une donnée personnelle (nom, adresse, courriel) : elle "
                                   "n'est jamais envoyée à une source externe, jamais écrite dans le diagnostic ni "
                                   "dans les journaux de recherche, et n'entre dans un export que privé ou sur "
                                   "demande (arbre_exporter, paramètre chercheur)."],
                "nature": self._nature(), "consigne": CONSIGNE}

    def operations_enquete(self, db: GrampsDb, personnes: list[str], action: str,
                           trace: list[dict]) -> tuple[list[dict], list[str]]:
        """Opérations de signets pour les personnes d'une enquête (ids de l'arbre = identifiants Gramps).

        ``poser`` : un ajout par personne absente des signets (un signet existant n'est PAS à nous : jamais
        compté, jamais retiré) ; ``retirer`` : seulement les signets de la trace du plugin encore présents.
        Renvoie (opérations, notes)."""
        etat = self.client.signets("people")
        notes: list[str] = []
        ops: list[dict] = []
        if action == "poser":
            for pid in personnes:
                h = rg.handle_de(db, "person", pid)
                if h is None:
                    notes.append(f"{pid} : personne introuvable dans l'arbre Gramps, ignorée")
                elif h in etat:
                    notes.append(f"{pid} : déjà en signet (signet de l'utilisateur, non touché)")
                else:
                    ops.append({"action": "ajouter", "cible": "person", "id": pid, "handle": h})
        else:
            for t in trace:
                if t.get("handle") in etat:
                    ops.append({"action": "retirer", "cible": "person", "id": t.get("id") or t["handle"],
                                "handle": t["handle"]})
                else:
                    notes.append(f"{t.get('id') or t.get('handle')} : déjà absent des signets, rien à retirer")
        return ops, notes

    def propose_signets(self, ajouter=None, retirer=None, operations: list[dict] | None = None,
                        enquete: str = "", notes: list[str] | None = None) -> dict:
        """Signets : proposition (jeton, accord explicite) -> PUT/DELETE par signet -> relecture. ``ajouter`` et
        ``retirer`` : couples {cible, id} (identifiant Gramps) ; ``operations`` : déjà résolues (signets d'enquête).
        L'ajout va en fin de liste ; l'annulation d'un retrait remet le signet en fin de liste (ordre non restitué)."""
        exiger_ecriture(self.client)
        db = self.snapshot(fresh=True)
        try:
            ops = operations if operations is not None else rg.resoudre_operations(db, ajouter, retirer)
            if not ops:
                raise ProposalError("La proposition ne modifie rien" + (" : " + " ; ".join(notes) if notes else "."))
            avant = self.client.signets_tous()
            apres = rg.appliquer_operations(avant, ops)
        except rg.ReglageError as exc:
            raise ProposalError(str(exc)) from exc
        lignes = rg.lignes_signets(ops)
        message = ("Signets de la base Gramps (#282)\n\n" + "\n".join(lignes)
                   + (f"\nEnquête {enquete}." if enquete else ""))
        record = {"type": "reglage", "reglage": "signets", "operations": ops, "avant": avant, "apres": apres,
                  "message": message, "resume": lignes}
        if enquete:
            record["enquete"] = enquete
        token = self.tokens.create(record)
        avert = ["Ces signets sont ceux de la BASE Gramps : visibles dans Gramps Desktop (menu Signets), partagés par "
                 "tout client de la base. L'interface de Gramps Web ne les affiche PAS : ses propres signets sont un "
                 "réglage du navigateur (localStorage), que Genealogiste ne lit ni n'écrit. L'ajout se place en fin "
                 "de liste."]
        if any(o["action"] == "retirer" for o in ops):
            avert.append("L'annulation d'un retrait remet le signet en fin de liste : l'ordre des signets de "
                         "l'utilisateur n'est pas restitué.")
        return {"jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, "reglage": "signets",
                "diff": lignes, "ajouts": sum(o["action"] == "ajouter" for o in ops),
                "retraits": sum(o["action"] == "retirer" for o in ops), **({"enquete": enquete} if enquete else {}),
                **({"notes": notes} if notes else {}), "avertissements": avert, "nature": self._nature(),
                "consigne": CONSIGNE}

    def _etat_reglage(self, reglage: str):
        return self.client.chercheur() if reglage == "chercheur" else self.client.signets_tous()

    @staticmethod
    def _meme_etat(reglage: str, a, b) -> bool:
        return a == b if reglage == "chercheur" else rg.etats_egaux(a, b)

    def _ecrire_reglage(self, record: dict, faites: list) -> None:
        """Écrit l'état cible, une opération à la fois (``faites`` : celles déjà acceptées). Jamais rejouée."""
        if record["reglage"] == "chercheur":
            self.client.chercheur_ecrire(record["apres"])
            faites.append("chercheur")
            return
        for op in record["operations"]:
            (self.client.signet_poser if op["action"] == "ajouter" else self.client.signet_retirer)(
                rg.ESPACES[op["cible"]], op["handle"])
            faites.append(op["handle"])

    def _apply_reglage(self, token: str, record: dict) -> dict:
        """Application d'une proposition de réglage (fiche, signets) ou de son annulation : journal d'intention AVANT
        l'envoi, conflit refusé si l'état de la base n'est plus celui de la proposition, relecture après l'écriture."""
        undo = record["type"] == "annulation_reglage"
        reglage = record["reglage"]
        exiger_ecriture(self.client)  # avant de consommer le jeton : un refus de droits ne le brûle pas
        if reglage == "chercheur":
            perms = self.client.permissions()
            if perms is not None and "EditTree" not in perms:
                raise ProposalError("Écriture de la fiche du chercheur impossible : rôle Owner (droit EditTree) requis.")
        self.recover()
        courant = self._etat_reglage(reglage)
        if not self._meme_etat(reglage, courant, record["avant"]):
            self.tokens.consume(token)
            raise ProposalError(
                f"Conflit : {'la fiche du chercheur' if reglage == 'chercheur' else 'les signets'} a changé dans la "
                "base Gramps depuis la proposition (Gramps Desktop ou Web). Reformuler la proposition (nouvel état, "
                "nouvel accord) ; rien n'a été écrit.")
        message = f"{record['message']}, validée explicitement par l'utilisateur (jeton {token})."
        base = {"id": token, "type": record["type"], "reglage": reglage, "message": message,
                "resume": record["resume"], "avant": record["avant"], "apres": record["apres"], "items": []}
        for cle in ("operations", "annule", "enquete"):
            if cle in record:
                base[cle] = record[cle]
        self._log({**base, "etat": "intention"})
        self.tokens.consume(token)
        faites: list = []
        try:
            self._ecrire_reglage(record, faites)
        except GrampsError as exc:
            # statut HTTP connu et aucune opération acceptée : rien n'est écrit ; sinon issue incertaine (reprise)
            etat = "refusee" if exc.status is not None and not faites else "indeterminee"
            self._log({"id": token, "etat": etat, "erreur": str(exc)[:500]})
            raise ProposalError(str(exc) + ("" if etat == "refusee" else
                                            " Écriture partielle ou incertaine : relire les signets ; "
                                            "arbre_statut_transaction donne l'état.")) from exc
        except BaseException as exc:  # interruption : issue inconnue, reprise par recover()
            self._log({"id": token, "etat": "indeterminee", "erreur": str(exc)[:500]})
            raise
        self._log({"id": token, "etat": "envoyee"})
        out: dict = {"transaction": token, "reglage": reglage, "nature": self._nature()}
        try:
            relu = self._etat_reglage(reglage)
            exact = self._meme_etat(reglage, relu, record["apres"])
            memes = exact or (reglage == "signets" and rg.memes_signets(relu, record["apres"]))
            out["relecture"] = "conforme" if exact else "ECART"
            self._log({"id": token, "etat": "terminee", "verification": out["relecture"]})
            if not memes:
                out["avertissement"] = ("Écriture acceptée par Gramps Web mais la relecture diffère de l'état attendu : "
                                        "vérifier dans Gramps (journalisée, annulable).")
        except GrampsError as exc:
            self._log({"id": token, "etat": "terminee", "verification": f"non relue : {exc}"[:300]})
            out["relecture"] = "non relue"
        if reglage == "chercheur":
            out["champs_modifies"] = [x["champ"] for x in rg.diff_chercheur(record["avant"], record["apres"])]
        else:
            ops = record["operations"]
            out["signets"] = {"ajoutes": [o["id"] for o in ops if o["action"] == "ajouter"],
                              "retires": [o["id"] for o in ops if o["action"] == "retirer"]}
            if record.get("enquete"):
                out["trace_enquete"] = {"enquete": record["enquete"],
                                        "poses": [{"handle": o["handle"], "id": o["id"]} for o in ops
                                                  if o["action"] == "ajouter"],
                                        "retires": [o["handle"] for o in ops if o["action"] == "retirer"]}
        if undo:
            out["annule"] = record["annule"]
        return out

    def _propose_undo_reglage(self, entry: dict) -> dict:
        reference = entry["id"]
        reglage = entry["reglage"]
        courant = self._etat_reglage(reglage)
        if not self._meme_etat(reglage, courant, entry["apres"]):
            raise ProposalError(
                f"Annulation impossible : {'la fiche du chercheur' if reglage == 'chercheur' else 'les signets'} "
                f"n'est plus dans l'état écrit par {reference} (modifié depuis, dans Gramps). Rien n'est annulé ; "
                "reformuler une modification.")
        titre = entry["message"].splitlines()[0] if entry.get("message") else reference
        message = f"Annulation : {titre}\n\nAnnulation de la modification {reference}"
        record = {"type": "annulation_reglage", "reglage": reglage, "annule": reference, "message": message,
                  "avant": entry["apres"], "apres": entry["avant"],
                  "resume": [f"Annulation de {reference} : {titre}"]}
        out = {"annule": {"id": reference, "titre": titre}, "reglage": reglage, "nature": self._nature()}
        if reglage == "chercheur":
            out["diff"] = rg.diff_chercheur(entry["apres"], entry["avant"])
        else:
            ops = rg.inverse(entry["operations"])
            cible = rg.appliquer_operations(entry["apres"], ops)
            record.update(operations=ops, apres=cible)
            out["diff"] = rg.lignes_signets(ops)
            out["ordre_restitue"] = rg.etats_egaux(cible, entry["avant"])
            if not out["ordre_restitue"]:
                out["avertissement"] = ("Un signet retiré revient en fin de liste : mêmes signets, ordre différent "
                                        "de celui d'avant (Gramps n'a pas d'API pour réordonner).")
        if entry.get("enquete"):
            record["enquete"] = entry["enquete"]
        token = self.tokens.create(record)
        return {"jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, **out, "consigne": CONSIGNE}

    def propose_place_history(self, chronologies, ignorer_non_dates: bool = False) -> dict:
        """Noms et rattachements datés des communes (#277) d'après le COG : ``chronologies(codes INSEE)`` renvoie
        l'enveloppe de :func:`sources.geo.chronologies` (requête journalisée). Une transaction (jeton, accord
        explicite, journalisée et annulable) ; événements et noms relus inchangés. Sans rien à dater : pas de jeton.
        COG injoignable : erreur, rien n'est préparé. Effet sur les événements sans date annoncé avant le jeton
        (``evenements_non_dates``, ``avertissement``) ; ``ignorer_non_dates`` : lieux concernés laissés hors de la
        proposition (``lieux_exclus``)."""
        exiger_ecriture(self.client)
        db = self.snapshot(fresh=True)
        codes = sorted({p["code"].strip() for p in db.all("Place").values() if est_commune(p)})
        if not codes:
            return {"communes_examinees": 0,
                    "note": "Aucune commune identifiée (code INSEE et type commune) : rien à dater, aucune requête."}
        env = chronologies(codes)
        if env.get("erreur"):
            raise ProposalError(f"COG injoignable : {env['erreur']} (journal {env.get('journal')}). Rien n'est "
                                "préparé ni écrit ; réessayer plus tard.")
        items, rapport = dater_lieux(db, {r["code_insee"]: r for r in env.get("resultats") or []},
                                     ignorer_non_dates)
        out: dict = {"communes_examinees": len(codes), "journal": env.get("journal"),
                     **{k: v for k, v in rapport.items() if v},
                     "nombre_evenements_non_dates": rapport["nombre_evenements_non_dates"]}
        if env.get("inconnus"):
            out["codes_inconnus_du_cog"] = env["inconnus"]
        if rapport["conflits"]:
            out["conflits_conseil"] = ("Nom ou rattachement déjà saisi sur la même période (ou nom du lieu différent "
                                       "du nom actuel du COG) : le lieu est laissé tel quel pour ce volet, rien "
                                       "n'est tranché. Corriger dans Gramps Web si voulu, puis relancer.")
        if not items:
            out["note"] = "Rien à dater : noms et rattachements déjà présents, ou aucun changement connu du COG."
            return out
        message = (f"Noms et rattachements datés des communes (#277)\n\nD'après le Code officiel géographique de "
                   f"l'INSEE (journal {env.get('journal')}) : noms anciens datés, nom principal et rattachement actuel "
                   "datés, anciens départements ; noms relus et événements inchangés.")
        resume = [f"Lieux datés (COG) : {x}" for x in rapport["lieux"]]
        token = self.tokens.create({"type": "transaction", "items": items, "message": message, "operations": [],
                                    "resume": resume, "references": {}})
        return {**out, "jeton": token, "expire_dans_minutes": TTL_SECONDS // 60,
                "transaction_gramps": self._preview(items, db), "message_de_transaction": message,
                "consigne": CONSIGNE}

    def _check(self, db: GrampsDb, items: list[dict], side: str = "old") -> None:
        """Conflit si un objet a changé depuis la proposition (comparaison locale, puis par le serveur)."""
        for it in items:
            cur = db.get(it["_class"], it["handle"])
            want = it.get(side)
            if (cur is None) != (want is None) or (cur is not None and _strip_change(cur) != _strip_change(want)):
                raise ProposalError(
                    f"Conflit : {_label(it)} a été modifié dans Gramps Web depuis la proposition. "
                    "L'arbre a été rechargé : reformuler la proposition (nouveau diff, nouvel accord).")

    def _write(self, items: list[dict], message: str, undo: bool = False,
               *, conserver_incertain: bool = False) -> list[dict]:
        try:
            written = self.client.transaction(items, message, undo=undo)
        except ConflictError as exc:
            self.snapshot(fresh=True)
            raise ProposalError(f"{exc} L'arbre a été rechargé.") from exc
        except GrampsError as exc:
            if conserver_incertain and (exc.status is None or exc.status >= 500):
                raise
            raise ProposalError(str(exc)) from exc
        with self.verrou:  # base publiée avec l'écriture ; sa lecture (arbre) sera recalculée à la demande
            self._publier(apply_items(self.db, written if written else (
                items if not undo else [{"type": {"add": "delete", "delete": "add"}.get(i["type"], "update"),
                                         "_class": i["_class"], "handle": i["handle"], "old": i["new"],
                                         "new": i["old"]} for i in items])))
        return written or items

    def apply(self, token: str, *, accord_local_visage: bool = False) -> dict:
        """Journal d'intention (#49) : « intention » écrite AVANT l'envoi, « envoyee » dès la réponse du serveur,
        puis l'état des étapes complémentaires (médias, miroir Git). Une transaction acceptée par Gramps Web est
        donc toujours retrouvable pour l'annulation, même si la suite échoue ou si le processus s'arrête."""
        record = self.tokens.peek(token)
        garde = record.get("garde_visage")
        if not garde:
            return self._apply_transaction(token)
        if accord_local_visage is not True:
            raise ProposalError("Cette proposition privée doit être approuvée dans le parcours local des visages.")
        with self.verrou, ExitStack() as pile:
            try:
                pile.enter_context(_verrou_registre_visage(garde))
                pile.enter_context(self.client.arbre_verrouille(garde["arbre_gramps"]))
                verifier_garde_visage(garde)
            except (ImportError, OSError, KeyError, TypeError, ValueError) as exc:
                self.tokens.consume(token)
                raise ProposalError("La photographie ou les décisions ont changé : reformuler la proposition.") from exc
            return self._apply_transaction(token)

    def _apply_transaction(self, token: str) -> dict:
        record = self.tokens.peek(token)
        kind = record.get("type")
        if kind in ("reglage", "annulation_reglage"):  # fiche du chercheur, signets (#282) : hors transaction Gramps
            return self._apply_reglage(token, record)
        exiger_type(record, "annulation", "transaction")
        exiger_ecriture(self.client)  # avant de consommer le jeton : un refus de droits ne le brûle pas
        self.recover()
        db = self.snapshot(fresh=True)
        etat_original = ""
        if garde := record.get("garde_visage"):
            tree, _ = gramps_to_tree(db)
            try:
                etat_original = self._verifier_contexte_visage(garde, db, tree)
                self._verifier_effets_visage(garde, db, record["items"])
            except ProposalError:
                self.tokens.consume(token)
                raise
        undo = kind == "annulation"
        try:
            self._check(db, record["items"], side="new" if undo else "old")
        except ProposalError:
            self.tokens.consume(token)
            raise
        message = (f"{record['message']}, validée explicitement par l'utilisateur (jeton {token})." if undo
                   else validated(record["message"], token))
        base = {"id": token, "type": kind, "message": message}
        for cle in ("protection", "retrait_protection"):  # trace du privé posé ou retiré « parce que vivant » (#264)
            if record.get(cle):
                base[cle] = record[cle]
        if undo:
            base["annule"] = record["annule"]
        else:
            base["resume"] = record["resume"]
        self._log({**base, "etat": "intention", "items": record["items"]})
        self.tokens.consume(token)
        original: dict | None = None
        if etat_original == "absent":  # accord d'envoi porté par la garde ; jamais de remplacement (uploadmissing)
            try:
                original = self._envoyer_original_visage(garde, db)
            except BaseException as exc:
                self._log({"id": token, "etat": "refusee", "erreur": str(exc)[:500],
                           "original": {"media": garde["media"], "etat": "non confirmé"}})
                raise
            self._log({"id": token, "etat": "intention", "original": {**original, "etat": "envoyé"}})
        suite = " L'original a été envoyé au serveur avant cet échec et y reste, sans nouveau lien." if original else ""
        try:
            if record.get("garde_visage"):
                written = self._write(record["items"], message, undo=undo, conserver_incertain=True)
            else:
                written = self._write(record["items"], message, undo=undo)
        except ProposalError as exc:
            self._log({"id": token, "etat": "refusee", "erreur": str(exc)})
            if suite:
                raise ProposalError(str(exc) + suite) from exc
            raise
        except BaseException as exc:  # réseau coupé, interruption : issue inconnue, reprise par recover()
            self._log({"id": token, "etat": "indeterminee", "erreur": str(exc)[:500]})
            if suite:
                exc.add_note(suite.strip())
            raise
        self._log({"id": token, "etat": "envoyee", "items": written})
        out = {"transaction": token, "objets": summarize(written)}
        out.update({"annule": record["annule"]} if undo else
                   {"resume": record["resume"], "references_creees": record["references"]})
        if original:
            out["original_envoye"] = original
        etapes: dict[str, str] = {}
        apres_envoi: dict[str, dict] = {}
        if not undo and not record.get("garde_visage"):
            medias = {i["handle"] for i in written if i["_class"] == "Media" and i["type"] != "delete"}
            if medias:  # fichiers des médias de la proposition acceptée (annoncés dans fichiers_a_envoyer)
                try:
                    todo, _ = media_pending(self.db, self.data_dir, medias, self.media_dir)
                    if todo:
                        out["medias"] = media_upload(self.client, todo)
                        self._reload_media(todo)
                        # état après envoi (somme et chemin attribués par le serveur) : l'annulation le compare à
                        # l'état courant au lieu de celui de la transaction (#261 : billet avec image annulable)
                        apres_envoi = {t["handle"]: self.db.get("Media", t["handle"]) for t in todo
                                       if self.db.get("Media", t["handle"]) is not None}
                    etapes["medias"] = "ok"
                except Exception as exc:  # noqa: BLE001
                    etapes["medias"] = f"échec : {exc}"
        if record.get("garde_visage"):
            attendus = {(i["_class"], i["handle"]) for i in record["items"]}
            recus = {(i.get("_class"), i.get("handle")) for i in written}
            if recus != attendus:
                etapes["effets_serveur"] = "objets supplémentaires ou manquants dans la réponse"
        try:
            commit = self.mirror.sync(self.load(fresh=False), message) if self.mirror else ""
            out["miroir_git"] = commit or None
            etapes["miroir_git"] = "ok"
        except Exception as exc:  # noqa: BLE001
            out["miroir_git"] = None
            etapes["miroir_git"] = f"échec : {exc}"
        echecs = {k: v for k, v in etapes.items() if v != "ok"}
        self._log({"id": token, "etat": "terminee" if not echecs else "complements_en_echec", "etapes": etapes,
                   **({"medias_apres_envoi": apres_envoi} if apres_envoi else {})})
        if echecs:
            out["avertissement"] = ("Transaction enregistrée dans Gramps Web et journalisée (annulable), mais "
                                    f"étapes complémentaires en échec : {echecs}. " + (
                                        "Vérifier le média et la transaction avant toute nouvelle action."
                                        if record.get("garde_visage") else
                                        "Relancer : gramps_envoyer_medias / gramps_synchroniser."))
        return out

    def recover(self) -> list[dict]:
        """Reprise après interruption : chaque transaction restée « intention » ou « indeterminee » est comparée
        à l'état de Gramps Web (appliquée, non appliquée ou partielle) et son état est mis à jour."""
        pending = [e for e in self.transactions(10_000) if e.get("etat") in ("intention", "indeterminee")]
        if not pending:
            return []
        db = self.snapshot(fresh=True)
        out = []
        for e in pending:
            if e["type"] in ("reglage", "annulation_reglage"):  # état de la base comparé à l'état avant / après
                courant = self._etat_reglage(e["reglage"])
                if self._meme_etat(e["reglage"], courant, e["apres"]):
                    etat = "envoyee"
                elif self._meme_etat(e["reglage"], courant, e["avant"]):
                    etat = "non_envoyee"
                else:
                    etat = "partielle"
                self._log({"id": e["id"], "etat": etat, "reprise": True})
                out.append({"transaction": e["id"], "etat": etat})
                continue
            side = "old" if e["type"] == "annulation" else "new"
            other = "new" if side == "old" else "old"
            def same(it, key):
                cur = db.get(it["_class"], it["handle"])
                want = it.get(key)
                return (cur is None) == (want is None) and (cur is None or _strip_change(cur) == _strip_change(want))
            if all(same(it, side) for it in e.get("items", [])):
                etat = "envoyee"
            elif all(same(it, other) for it in e.get("items", [])):
                etat = "non_envoyee"
            else:
                etat = "partielle"
            self._log({"id": e["id"], "etat": etat, "reprise": True})
            out.append({"transaction": e["id"], "etat": etat})
        return out

    def _reload_media(self, todo: list[dict]) -> None:
        """Relit les médias envoyés : le serveur a changé somme et chemin, parfois dans la même seconde que la
        transaction (``change`` identique), ce que la relecture incrémentale ne verrait pas."""
        relus = [o for t in todo if (o := self.client.get("Media", t["handle"])) is not None]
        with self.verrou:
            db = self.snapshot(fresh=True).copie_legere()  # copie sur écriture : jamais la base publiée modifiée
            for obj in relus:
                db.put(obj)
            self._publier(db)

    def media_checksums(self) -> dict[str, str]:
        """Somme MD5 connue de Gramps Web par identifiant de média (même règle d'identifiant que la lecture)."""
        return {o.get("gramps_id") or f"O{h}": o.get("checksum") or ""
                for h, o in self.snapshot(fresh=True).all("Media").items()}

    def media_status(self) -> dict:
        todo, missing = media_pending(self.snapshot(fresh=True), self.data_dir, None, self.media_dir)
        return {"a_envoyer": [f"{t['id']} : {t['fichier']} ({t['taille_octets']} octets)" for t in todo],
                "absents_en_local": missing}

    def media_send(self) -> dict:
        todo, missing = media_pending(self.snapshot(fresh=True), self.data_dir, None, self.media_dir)
        if not todo:
            return {"envoyes": [], "erreurs": [], "absents_en_local": missing, "note": "Rien à envoyer."}
        out = media_upload(self.client, todo)
        self._reload_media(todo)
        return {**out, "absents_en_local": missing}

    def propose_undo(self, reference: str) -> dict:
        exiger_ecriture(self.client)
        self.recover()
        entry = next((e for e in reversed(self.transactions(1000)) if e["id"] == reference
                      and e["type"] in ("transaction", "reglage") and self._effective(e)), None)
        if not entry:
            raise ProposalError(f"Transaction inconnue dans gramps-transactions.jsonl : {reference!r}")
        if any(e.get("annule") == reference and self._effective(e) for e in self.transactions(1000)):
            raise ProposalError(f"La transaction {reference} a déjà été annulée.")
        db = self.snapshot(fresh=True)
        if entry["type"] == "reglage":  # fiche du chercheur, signets (#282) : annulation propre à Genealogiste
            return self._propose_undo_reglage(entry)
        title = entry["message"].splitlines()[0] if entry.get("message") else reference
        message = f"Annulation : {title}\n\nAnnulation de la transaction {reference}"
        envoyes = entry.get("medias_apres_envoi") or {}
        items = [{**i, "new": envoyes[i["handle"]]} if i["_class"] == "Media" and i.get("new") is not None
                 and i["handle"] in envoyes else i for i in entry["items"]]
        perdues = self._exclusions_defaites(db, entry["items"])
        if perdues:
            message += "\n\n" + "\n".join(ligne_exclusion_perdue(p) for p in perdues)
        token = self.tokens.create({"type": "annulation", "annule": reference, "items": items,
                                    "message": message, "resume": [f"Annulation de {reference} : {title}",
                                                                   *(ligne_exclusion_perdue(p) for p in perdues)]})
        inverse = self._preview(entry["items"])
        rev = {"add": "delete", "delete": "add"}
        if lignes := lignes_etiquettes(db, [{**i, "type": rev.get(i["type"], "update"), "old": i.get("new"),
                                             "new": i.get("old")} for i in entry["items"]]):
            inverse["etiquettes"] = lignes  # étiquettes restaurées par l'annulation (#262)
        return {"jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, "annule": {"id": reference, "titre": title},
                "transaction_inverse": inverse, "consigne": CONSIGNE,
                "avertissements": [avis_exclusion_perdue(p, "ne le sera plus après cette annulation",
                                                        REMEDE_ANNULATION) for p in perdues]}

    def _exclusions_defaites(self, db: GrampsDb, items: list[dict]) -> list:
        """Personnes dont la transaction à annuler a posé le marqueur d'exclusion (ou qu'elle a créées avec) et qui
        le portent encore : l'annulation le leur retire, ou les retire, sans marquer_exclu."""
        poses = {i["handle"] for i in items if i["_class"] == "Person" and personne_exclue(i.get("new"))
                 and not personne_exclue(i.get("old"))}
        ids = {(db.get("Person", h) or {}).get("gramps_id") for h in poses if personne_exclue(db.get("Person", h))}
        if not ids:
            return []
        tree = gramps_to_tree(db, self.taches)[0]
        return [p for pid, p in tree.personnes.items() if pid in ids]

    def cancel(self, token: str) -> bool:
        return self.tokens.cancel(token)

    def pending(self) -> list[dict]:
        return self.tokens.pending()

    # ------------------------------------------------------------------ journal des transactions
    def _log(self, entry: dict) -> None:
        entry["date"] = _now()
        ajouter_jsonl(self.log_path, entry)

    def transactions(self, limit: int = 20) -> list[dict]:
        """Transactions, une par identifiant : les lignes successives (intention, envoyee, terminee…) fusionnées.
        Journal lu de façon incrémentale (#447) ; les entrées imbriquées (``items``…) sont partagées d'un appel à
        l'autre : ne pas les modifier (les dictionnaires de premier niveau sont neufs)."""
        lines, self.lignes_corrompues = self._lecteur_log.lire()
        merged: dict[str, dict] = {}
        for e in lines:
            merged.setdefault(e.get("id", ""), {}).update(e)
        return list(merged.values())[-limit:]

    @staticmethod
    def _effective(e: dict) -> bool:
        """Transaction réellement écrite dans Gramps Web (anciens journaux : sans état = écrite)."""
        return e.get("etat", "envoyee") in ("envoyee", "terminee", "complements_en_echec")

    def history(self, limit: int = 20) -> list[dict]:
        out = []
        for e in reversed(self.transactions(limit)):
            out.append({"transaction": e["id"], "type": e["type"], "date": e["date"], "message": e.get("message", ""),
                        "objets": summarize(e.get("items", [])), "annule": e.get("annule"),
                        "etat": e.get("etat", "envoyee"), **({"etapes": e["etapes"]} if e.get("etapes") else {}),
                        **({"reglage": e["reglage"], "resume": e.get("resume", [])} if e.get("reglage") else {})})
        return out


# ============================================================================ bascule fichier -> Gramps Web

def bascule_preview(client: GrampsClient, store: TreeStore, tokens: TokenStore, strict: bool,
                    generated: bool = True, forme: str = "genealogiste", liens: bool = False) -> dict:
    """Prépare l'envoi de l'arbre local complet dans un arbre Gramps Web vide (vivants inclus : instance
    privée). Après accord, Gramps Web devient la référence et arbre.ged est figé."""
    if store.frozen():
        raise ProposalError("Bascule déjà faite : " + json.dumps(store.frozen(), ensure_ascii=False))
    exiger_ecriture(client)
    check_tree(client, store.dir)
    remote = client.load_all()
    occupied = {c: n for c, n in remote.count().items() if c not in ("Tag",)}
    if occupied:
        raise ProposalError(f"L'arbre Gramps Web n'est pas vide ({occupied}) : la bascule exige un arbre vide "
                            "(pas de synchronisation bidirectionnelle).")
    tree = store.load()
    new = tree_to_gramps(tree, base=remote, strict=strict, generated=generated, forme=forme, liens=liens)
    items = diff(remote, new)
    if not items:
        raise ProposalError("Arbre local vide : rien à basculer.")
    token = tokens.create({"type": "bascule", "items": items, "empreinte_base": store.digest(),
                           "resume": [f"Bascule : {len(tree.personnes)} personnes, {len(tree.familles)} familles, "
                                      f"{len(tree.sources)} sources vers Gramps Web"]})
    return {"jeton": token, "expire_dans_minutes": TTL_SECONDS // 60, "personnes": len(tree.personnes),
            "familles": len(tree.familles), "sources": len(tree.sources), "objets_gramps": summarize(items),
            "apres": "Gramps Web devient l'arbre de référence ; arbre.ged est figé (dernier commit « Bascule vers "
                     "Gramps Web ») ; journal.jsonl reste local. Passer ensuite GENEALOGISTE_BACKEND=gramps.",
            "consigne": "Présenter ce bilan à l'utilisateur et n'appeler gramps_bascule_appliquer qu'après son "
                        "accord explicite."}


def bascule_apply(client: GrampsClient, store: TreeStore, tokens: TokenStore, token: str, media_dir=None) -> dict:
    exiger_type(tokens.peek(token), "bascule")
    record = tokens.take(token)
    if store.digest() != record["empreinte_base"]:
        raise ProposalError("arbre.ged a changé depuis la proposition : refaire gramps_bascule_proposer.")
    check_tree(client, store.dir)
    remote = client.load_all()
    if any(n for c, n in remote.count().items() if c != "Tag"):
        raise ProposalError("L'arbre Gramps Web n'est plus vide : bascule refusée.")
    try:
        written = client.transaction(record["items"], "Bascule depuis Genealogiste (arbre.ged)\n\n" + record["resume"][0])
    except GrampsError as exc:
        raise ProposalError(str(exc)) from exc
    info = {"date": _now(), "gramps_url": client.base.removesuffix("/api"), "objets": summarize(record["items"]),
            "transaction": token}
    commit = store.freeze(info)
    todo, _ = media_pending(client.load_all(), store.dir, None, media_dir)
    if todo:
        info["medias"] = media_upload(client, todo)
    log = Path(store.dir) / "gramps-transactions.jsonl"
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"id": token, "type": "bascule", "date": info["date"], "message": "Bascule vers Gramps Web",
                             "items": written or record["items"]}, ensure_ascii=False) + "\n")
    return {"bascule": info, "commit": commit,
            "suite": "Redémarrer le serveur MCP avec GENEALOGISTE_BACKEND=gramps (variable d'environnement)."}
