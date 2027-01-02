"""Coffre Markdown SimpleSync : sessions privées, versions conservées et conflits visibles."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import unicodedata
from pathlib import Path, PurePosixPath

from . import simple_sync
from .fichiers import ecrire_atomique, verrou
from .notes import FOLDERS, SECTIONS, Notes, NotesError, _split

MAX_FICHIERS = 5000
MAX_TOTAL = 64 * 1024 * 1024
MAX_NOTE = 2 * 1024 * 1024


class _EnAttente(NotesError):
    pass


def _empreinte(texte: str) -> str:
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def _copie_conflit(path) -> bool:
    return " (conflict" in Path(path).name.casefold()


def _relatif(nom: str) -> str:
    if not isinstance(nom, str) or not nom or len(nom) > 1024:
        raise NotesError("Chemin de note distante invalide.")
    p = PurePosixPath(nom)
    if (p.is_absolute() or str(p) != nom or not nom.endswith(".md")
            or any(c in nom for c in '\\:*?"<>|') or any(ord(c) < 32 or ord(c) == 127 for c in nom)
            or any(part.startswith(".") for part in p.parts)
            or unicodedata.normalize("NFC", nom) != nom):
        raise NotesError("Chemin de note distante invalide ou non normalisé.")
    return nom


class _NotesStables(Notes):
    """Même rendu que le local, noms stables et aucun renommage automatique."""

    def fresh_name(self, tree, kind, oid):
        if kind != "patronyme" and not re.fullmatch(r"[A-Za-z0-9_-]+", oid):
            raise NotesError("Identifiant de fiche distante invalide.")
        return super().fresh_name(tree, kind, oid) if kind == "patronyme" else oid

    def _existing(self, kind, oid):
        if kind == "patronyme":
            return super()._existing(kind, oid)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", oid):
            raise NotesError("Identifiant de fiche distante invalide.")
        folder = self._require() / FOLDERS[kind]
        direct = folder / f"{oid}.md"
        hits = ([direct] if direct.exists() else []) + [p for p in sorted(folder.glob(f"{oid} - *.md"))
                                                     if not _copie_conflit(p)]
        if len(hits) > 1:
            raise NotesError("Plusieurs fiches distantes pour le même identifiant : résolution requise.")
        return hits[0] if hits else None

    def _person_renames(self, tree, ids):
        return {}

    def _sources_supprimees(self, tree):
        folder = self._require() / FOLDERS["source"]
        return [fiche for p in sorted(folder.glob("*.md"))
                if not _copie_conflit(p) and (fiche := self._source_supprimee(tree, p.stem.split(" - ", 1)[0])) is not None]

    def _surname_files(self):
        return {p: key for p, key in super()._surname_files().items() if not _copie_conflit(p)}

    def _fiches_md(self):
        return [p for p in super()._fiches_md() if not _copie_conflit(p)]

    def git_warning(self):
        return ""

    def _write(self, path, fm, blocks, title):
        if _copie_conflit(path):
            raise NotesError("Copie de conflit réservée à la relecture : aucune modification automatique.")
        self._reconnue(path, fm)
        texte, _ = self._render(path, fm, blocks, title)
        if len(texte.encode("utf-8")) > MAX_NOTE:
            raise NotesError("Note distante trop volumineuse : fichier conservé sans modification.")
        return super()._write(path, fm, blocks, title)

    def _reconnue(self, path, fm):
        if path.exists():
            champs = {}
            for ligne in _split(path.read_text(encoding="utf-8"))[0]:
                k, sep, valeur = ligne.partition(":")
                if sep and k in {"id", "type", "nom"}:
                    if k in champs:
                        raise NotesError("Fiche distante ambiguë : aucun écrasement.")
                    try:
                        champs[k] = json.loads(valeur)
                    except ValueError:
                        champs[k] = valeur.strip()
            identite = {k: fm[k] for k in ("type", "id") if k in fm}
            if fm.get("type") == "patronyme":
                identite["nom"] = fm["nom"]
            if not identite or any(champs.get(k) != v for k, v in identite.items()):
                raise NotesError("Fiche distante préexistante non reconnue : aucun écrasement.")

    def add(self, tree, oid, texte, section="note"):
        if section not in SECTIONS or not texte.strip():
            raise NotesError("Section de note invalide ou texte vide.")
        if len(texte.encode("utf-8")) >= MAX_NOTE:
            raise NotesError("Ajout trop volumineux : note distante conservée sans modification.")
        kind, identifiant = self._targets(tree, oid)[0]
        if kind == "personne" and self._masked(tree, identifiant):
            raise NotesError("Personne présumée vivante : ajout refusé sur la fiche masquée.")
        fm = {"type": kind}
        fm["nom" if kind == "patronyme" else "id"] = identifiant
        path = self.path(tree, kind, identifiant)
        self._reconnue(path, fm)
        if not path.exists():
            self.generate(tree, oid)
        # Réserver aussi les balises de section, la date et les séparateurs ajoutés par Notes.add.
        if path.stat().st_size + len(texte.encode("utf-8")) + 512 > MAX_NOTE:
            raise NotesError("Ajout trop volumineux : note distante conservée sans modification.")
        return super().add(tree, oid, texte, section)

    def appliquer_marqueurs(self, fichiers, message):
        # Le staging n'est jamais commité dans le dépôt Git de l'arbre.
        for f in fichiers:
            path = self._require() / _relatif(f["fichier"])
            if not path.is_file() or _empreinte(path.read_text(encoding="utf-8")) != f["empreinte"]:
                raise NotesError("Une note a changé depuis la proposition : relancer la migration.")
        for f in fichiers:
            ecrire_atomique(self._require() / f["fichier"], f["texte"])
        return {"ecrites": [f["fichier"] for f in fichiers], "commit": None}


class NotesDistantes:
    def __init__(self, config, journal=None, client_factory=None):
        try:
            simple_sync.verifier_backend(config)
            identite = simple_sync.identite_backend(config)
        except simple_sync.SimpleSyncError as exc:
            raise NotesError(str(exc)) from None
        self.config, self.journal = config, journal
        self._factory = client_factory or simple_sync.Client
        self._private = config.data_dir / "coffre-simple-sync" / identite
        self.dir = self._private / "notes"
        self._intentions = self._private / "intentions"
        self._archive = self._private / "resolues"
        self._lock = threading.RLock()
        self._active = False
        self._local = _NotesStables(self.dir, config.notes_vivants, config.strict_evidence,
                                   config.sosa_racine, journal, data_dir=config.data_dir, kit=False,
                                   marqueurs=config.marqueurs, media_racines=lambda: config.media_racines)
        self._securiser()

    def __getattr__(self, nom):
        return getattr(self._local, nom)

    def enabled(self):
        return True

    def _securiser(self):
        racine = self.config.data_dir.resolve()
        for path in (self._private.parent, self._private, self.dir, self._intentions, self._archive):
            if path.is_symlink() or not path.resolve().is_relative_to(racine):
                raise NotesError("Espace de travail distant hors des données ou lien symbolique.")
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.chmod(0o700)
        if any(p.is_symlink() for p in self._private.rglob("*")):
            raise NotesError("Lien symbolique dans le coffre de travail : opération refusée.")

    def _fichiers(self):
        fichiers, vus, taille = {}, set(), 0
        for p in self.dir.rglob("*.md"):
            nom = _relatif(p.relative_to(self.dir).as_posix())
            cle = nom.casefold()
            if p.is_symlink() or cle in vus or not p.resolve().is_relative_to(self.dir.resolve()):
                raise NotesError("Collision ou lien symbolique dans le coffre de travail.")
            vus.add(cle)
            if not p.is_file() or p.stat().st_size > MAX_NOTE:
                raise NotesError("Note distante trop volumineuse.")
            texte = p.read_text(encoding="utf-8")
            taille += len(texte.encode("utf-8"))
            if len(fichiers) >= MAX_FICHIERS or taille > MAX_TOTAL:
                raise NotesError("Coffre distant hors des limites de taille.")
            fichiers[nom] = texte
        return fichiers

    def _intention_path(self, chemin):
        return self._intentions / (_empreinte(_relatif(chemin)) + ".json")

    def _lire_intentions(self):
        out = {}
        for p in self._intentions.glob("*.json"):
            try:
                if p.stat().st_size > 16 * MAX_NOTE:
                    raise ValueError
                obj = json.loads(p.read_text(encoding="utf-8"))
                nom = _relatif(obj["chemin"])
                if (p != self._intention_path(nom) or len(out) >= MAX_FICHIERS
                        or obj.get("etat") not in {"preparee", "operation_interrompue", "suppression_differee",
                                                   "conflit", "indeterminee", "refusee"}
                        or "empreinte" not in obj or "contenu" not in obj):
                    raise ValueError
                if obj.get("contenu") is not None and _empreinte(obj["contenu"]) != obj["empreinte"]:
                    raise ValueError
                out[nom] = obj
            except (OSError, ValueError, KeyError, TypeError):
                raise NotesError("Journal de synchronisation illisible : récupération manuelle requise.") from None
        return out

    def _enregistrer(self, obj):
        ecrire_atomique(self._intention_path(obj["chemin"]), json.dumps(obj, ensure_ascii=False))

    def _memoriser_cache(self):
        ecrire_atomique(self._private / "base-cache.json", json.dumps(
            {nom: _empreinte(texte) for nom, texte in self._fichiers().items()}, ensure_ascii=False))

    def _recuperer_cache(self):
        """Une interruption avant publication ne transforme jamais le cache en miroir à envoyer."""
        path = self._private / "base-cache.json"
        try:
            if path.exists() and path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError
            connus = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            if (not isinstance(connus, dict) or len(connus) > MAX_FICHIERS
                    or any(_relatif(k) != k or not isinstance(v, str) or not re.fullmatch("[0-9a-f]{64}", v)
                           for k, v in connus.items())):
                raise ValueError
        except (OSError, ValueError, TypeError):
            raise NotesError("État du cache distant illisible : récupération manuelle requise.") from None
        fichiers, intentions = self._fichiers(), self._lire_intentions()
        for nom in set(connus) | set(fichiers):
            texte = fichiers.get(nom)
            h = _empreinte(texte) if texte is not None else None
            if nom not in intentions and connus.get(nom) != h:
                self._enregistrer({"chemin": nom, "contenu": texte, "empreinte": h, "base": connus.get(nom),
                                   "etat": "operation_interrompue" if texte is not None else "suppression_differee"})

    def _charger(self, client):
        self._securiser()
        inventaire = client.inventaire()
        if not isinstance(inventaire, dict) or len(inventaire) > MAX_FICHIERS:
            raise NotesError("Inventaire distant incomplet ou hors limites.")
        vus, taille = set(), 0
        for nom, note in inventaire.items():
            _relatif(nom)
            if nom.casefold() in vus or note.chemin != nom or _empreinte(note.contenu) != note.empreinte:
                raise NotesError("Inventaire distant ambigu ou empreinte invalide.")
            vus.add(nom.casefold())
            octets = len(note.contenu.encode("utf-8"))
            taille += octets
            if octets > MAX_NOTE or taille > MAX_TOTAL:
                raise NotesError("Coffre distant hors des limites de taille.")
        # Les copies du serveur sont des preuves à relire, jamais des fiches actives de courrier/répertoire.
        inventaire = {nom: note for nom, note in inventaire.items() if not _copie_conflit(nom)}
        # Seuls les Markdown sont remplacés. Les pièces jointes restent durablement locales.
        for nom in self._fichiers():
            if nom not in inventaire:
                (self.dir / nom).unlink()
        for nom, note in inventaire.items():
            ecrire_atomique(self.dir / nom, note.contenu)
        self._memoriser_cache()
        return inventaire

    def _preparer(self, base, fichiers, etat="preparee"):
        intentions = []
        for nom in sorted(set(base) | set(fichiers)):
            texte = fichiers.get(nom)
            if nom in base and texte == base[nom].contenu:
                continue
            obj = {"chemin": nom, "contenu": texte, "empreinte": _empreinte(texte) if texte is not None else None,
                   "base": base[nom].empreinte if nom in base else None,
                   "etat": etat if texte is not None else "suppression_differee"}
            self._enregistrer(obj)  # toutes les intentions durables AVANT la première mutation
            intentions.append(obj)
        return intentions

    def _publier(self, client, base, fichiers):
        rapport = {k: [] for k in ("enregistrees", "fusions", "conflits", "indeterminees",
                                   "suppressions_differees", "bloquees")}
        for obj in self._preparer(base, fichiers):
            nom, texte = obj["chemin"], obj["contenu"]
            if texte is None:
                rapport["suppressions_differees"].append(nom)
                ecrire_atomique(self.dir / nom, base[nom].contenu)
                continue
            try:
                resultat = client.ecrire(nom, texte, base.get(nom))
                if resultat.etat not in ("enregistre", "fusion", "conflit"):
                    raise simple_sync.IssueIndeterminee("Résultat d'écriture distante non confirmé.")
                ecrire_atomique(self.dir / nom, resultat.note.contenu)
                if resultat.etat == "conflit":
                    obj.update(etat="conflit", copie=resultat.copie.chemin if resultat.copie else None)
                    self._enregistrer(obj)
                    rapport["conflits"].append(nom)
                else:
                    rapport["fusions" if resultat.etat == "fusion" else "enregistrees"].append(nom)
                    self._intention_path(nom).unlink()
            except simple_sync.IssueIndeterminee:
                obj["etat"] = "indeterminee"
                self._enregistrer(obj)
                rapport["indeterminees"].append(nom)
            except simple_sync.SimpleSyncError:
                obj["etat"] = "refusee"
                self._enregistrer(obj)
                rapport["bloquees"].append(nom)
        return rapport

    def _resultat(self, resultat, rapport):
        def nettoyer(x, cle=""):
            if isinstance(x, dict):
                return {k: nettoyer(v, k) for k, v in x.items()}
            if isinstance(x, list):
                return [nettoyer(v, cle) for v in x]
            if isinstance(x, str) and cle not in {"contenu", "texte"}:
                return x.replace(str(self.dir), "<coffre distant>")
            return x
        out = nettoyer(resultat) if isinstance(resultat, dict) else {"resultat": resultat}
        if "fichier" in out and isinstance(resultat.get("fichier"), str):
            path = Path(resultat["fichier"])
            if path.is_relative_to(self.dir):
                out["fichier"] = path.relative_to(self.dir).as_posix()
                if "contenu" in out and path.is_file():
                    out["contenu"] = path.read_text(encoding="utf-8")
        out.update(mode="distant", synchronisation=rapport)
        if "ecrites" in out:
            out["ecrites"] = rapport["enregistrees"] + rapport["fusions"]
        erreurs = [f"{nom} : {raison}" for cle, raison in (
            ("conflits", "conflit conservé, voir notes_synchronisation"),
            ("indeterminees", "issue indéterminée, aucun rejeu automatique"),
            ("bloquees", "écriture refusée, proposition conservée localement"),
            ("suppressions_differees", "suppression distante manuelle requise")) for nom in rapport[cle]]
        if erreurs:
            out["erreurs"] = out.get("erreurs", []) + erreurs
            out.pop("ajoute", None)
        if rapport["fusions"]:
            out["alertes"] = out.get("alertes", []) + ["Éditions concurrentes fusionnées et vérifiées : "
                                                       + ", ".join(rapport["fusions"])]
        if self.journal:
            self.journal.add(source="simple_sync", operation="notes", parametres={},
                             statut="negatif" if erreurs else "positif", nb_resultats=len(out.get("ecrites", [])),
                             resume="Synchronisation Markdown : " + ", ".join(f"{k}={len(v)}" for k, v in rapport.items()),
                             references=[])
        return out

    def executer(self, fonction, *, permettre_conflits=False):
        with self._lock:
            if self._active:
                return fonction()
            self._securiser()
            try:
                with verrou(self._private, ".session.lock"):
                    self._recuperer_cache()
                    if self._lire_intentions() and not permettre_conflits:
                        raise _EnAttente("Synchronisation en attente : vérifier ou abandonner les propositions avec notes_synchronisation.")
                    with self._factory(self.config) as client:
                        base = self._charger(client)
                        self._active = True
                        try:
                            resultat = fonction()
                        except BaseException:
                            self._preparer(base, self._fichiers(), "operation_interrompue")
                            self._memoriser_cache()
                            raise
                        finally:
                            self._active = False
                        if isinstance(resultat, dict) and ("erreur" in resultat or "refus" in resultat):
                            self._preparer(base, self._fichiers(), "operation_interrompue")
                            rapport = {k: [] for k in ("enregistrees", "fusions", "conflits", "indeterminees",
                                                       "suppressions_differees", "bloquees")}
                            rapport["bloquees"] = list(self._lire_intentions())
                        elif permettre_conflits and self._lire_intentions():
                            rapport = {k: [] for k in ("enregistrees", "fusions", "conflits", "indeterminees",
                                                       "suppressions_differees", "bloquees")}
                            rapport["bloquees"] = list(self._lire_intentions())
                        else:
                            rapport = self._publier(client, base, self._fichiers())
                        self._memoriser_cache()
                        return self._resultat(resultat, rapport)
            except simple_sync.SimpleSyncError as exc:
                raise NotesError(str(exc)) from None
            except (OSError, UnicodeError, ValueError):
                raise NotesError("Espace de synchronisation illisible ou écriture locale impossible ; propositions conservées.") from None

    def generate(self, tree, target="tout"):
        try:
            return self.executer(lambda: self._local.generate(tree, target))
        except _EnAttente:
            rapport = {k: [] for k in ("enregistrees", "fusions", "conflits", "indeterminees",
                                       "suppressions_differees", "bloquees")}
            rapport["bloquees"] = list(self._lire_intentions())
            return self._resultat({"ecrites": []}, rapport)

    def read(self, tree, oid):
        def lire():
            kind, identifiant = self._local._targets(tree, oid)[0]
            if self._lire_intentions() and not self._local.path(tree, kind, identifiant).exists():
                raise NotesError("Note absente : résoudre les synchronisations en attente avant de la générer.")
            return self._local.read(tree, oid)
        return self.executer(lire, permettre_conflits=True)

    def add(self, tree, oid, texte, section="note"):
        return self.executer(lambda: self._local.add(tree, oid, texte, section))

    def plan_marqueurs(self, forme="genealogiste"):
        return self.executer(lambda: self._local.plan_marqueurs(forme))

    def appliquer_marqueurs(self, fichiers, message):
        return self.executer(lambda: self._local.appliquer_marqueurs(fichiers, message))

    def synchronisation(self, action="etat", chemin=""):
        if action not in {"etat", "verifier", "abandonner"}:
            raise NotesError("Action de synchronisation : etat, verifier ou abandonner.")
        with self._lock, verrou(self._private, ".session.lock"):
            self._securiser()
            self._recuperer_cache()
            intentions = self._lire_intentions()
            if action == "etat":
                return {"mode": "distant", "conflits": [{k: obj[k] for k in ("chemin", "etat", "copie") if k in obj}
                                                         for obj in intentions.values()]}
            chemin = _relatif(chemin)
            obj = intentions.get(chemin)
            if obj is None:
                return {"mode": "distant", "conflits": [], "note": "Aucune proposition en attente pour ce chemin."}
            if action == "abandonner":
                import uuid

                ecrire_atomique(self._archive / (uuid.uuid4().hex + ".json"), json.dumps(obj, ensure_ascii=False))
                self._intention_path(chemin).unlink()
                self._memoriser_cache()
                return {"mode": "distant", "abandonne": chemin, "note": "Proposition archivée localement ; aucune mutation distante."}
            try:
                with self._factory(self.config) as client:
                    note = client.lire(chemin)
            except simple_sync.SimpleSyncError as exc:
                raise NotesError(str(exc)) from None
            if obj["empreinte"] is None:  # suppression différée : close dès que la note a disparu du coffre distant
                if note is None:
                    (self.dir / chemin).unlink(missing_ok=True)
                    self._intention_path(chemin).unlink()
                    self._memoriser_cache()
                    return {"mode": "distant", "confirme": chemin, "suppression": True, "conflits": []}
                return {"mode": "distant", "conflits": [{k: obj[k] for k in ("chemin", "etat", "copie") if k in obj}],
                        "note": "La note distante existe encore : la supprimer à la main dans Obsidian puis relancer "
                                "verifier, ou abandonner pour la conserver. Aucune suppression distante n'est émise."}
            if note is not None and obj["empreinte"] == note.empreinte:
                ecrire_atomique(self.dir / chemin, note.contenu)
                self._intention_path(chemin).unlink()
                self._memoriser_cache()
                return {"mode": "distant", "confirme": chemin, "conflits": []}
            return {"mode": "distant", "conflits": [{k: obj[k] for k in ("chemin", "etat", "copie") if k in obj}],
                    "note": "Le contenu voulu n'est pas confirmé : relire la note et la copie éventuelle, puis abandonner explicitement pour régénérer."}
