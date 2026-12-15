"""Registre expérimental chiffré des décisions humaines sur les visages.

La clé et le fichier sont fournis par l'appelant. Ce registre ne modifie pas
l'arbre et ne conserve ni photographie ni vecteur biométrique.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True)
class Decision:
    zone: str
    empreinte_photo: str
    personne: str
    choix: str
    auteur: str
    justification: str
    date: str
    cadre: tuple[float, float, float, float] | None = None
    references: tuple[str, ...] = ()
    moteur: str = ""
    score: float | None = None
    media: str = ""
    parametres: str = ""
    commit: str = ""
    transaction: str = ""

    def __post_init__(self) -> None:
        if not self.zone or not self.personne or not self.auteur or not self.justification.strip():
            raise ValueError("Décision incomplète")
        if not re.fullmatch(r"[a-f0-9]{64}", self.empreinte_photo):
            raise ValueError("Empreinte de photographie invalide")
        if self.choix not in {"accepte", "rejete", "indetermine"}:
            raise ValueError("Choix invalide")
        if self.cadre is not None:
            import math

            if (len(self.cadre) != 4 or not all(math.isfinite(x) for x in self.cadre)
                    or self.cadre[0] < 0 or self.cadre[1] < 0 or self.cadre[2] <= 0 or self.cadre[3] <= 0):
                raise ValueError("Cadre invalide")
        if self.score is not None:
            import math

            if not math.isfinite(self.score) or not -1 <= self.score <= 1 or not self.moteur:
                raise ValueError("Score ou moteur invalide")
        try:
            date = datetime.fromisoformat(self.date)
        except ValueError as exc:
            raise ValueError("Date invalide") from exc
        if date.tzinfo is None or date.utcoffset() is None:
            raise ValueError("La date doit préciser son fuseau horaire")

    @classmethod
    def creer(cls, zone: str, empreinte_photo: str, personne: str, choix: str,
              auteur: str, justification: str) -> Decision:
        return cls(zone, empreinte_photo, personne, choix, auteur, justification,
                   datetime.now(UTC).isoformat())


class Registre:
    """Registre isolé par identifiant d'arbre, chiffré avec une clé externe Fernet.

    Le répertoire doit déjà exister, être privé et situé hors des espaces
    synchronisés. Sa localisation et la gestion de la clé restent à l'appelant.
    """

    def __init__(self, repertoire: Path, arbre: str, cle: bytes):
        from cryptography.fernet import Fernet

        if not re.fullmatch(r"[a-f0-9]{64}", arbre):
            raise ValueError("Identifiant d'arbre invalide")
        repertoire = Path(repertoire)
        if repertoire.is_symlink() or not repertoire.is_dir():
            raise ValueError("Répertoire privé inexistant ou lien symbolique")
        infos = repertoire.stat()
        if infos.st_mode & 0o077 or (hasattr(os, "geteuid") and infos.st_uid != os.geteuid()):
            raise ValueError("Le répertoire doit être accessible uniquement à son propriétaire")
        self._dossier = repertoire
        self._fichier = repertoire / f"{arbre}.fernet"
        self._verrou = repertoire / f"{arbre}.lock"
        self._chiffrement = Fernet(cle)
        self._arbre = arbre

    @contextmanager
    def _exclusif(self) -> Iterator[None]:
        try:
            import fcntl
        except ImportError as exc:
            raise RuntimeError("Registre disponible uniquement sur un système compatible POSIX") from exc
        drapeaux = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self._verrou, drapeaux, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _lire_document(self) -> dict:
        try:
            fd = os.open(self._fichier, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        except FileNotFoundError:
            return {"version": 1, "arbre": self._arbre, "decisions": [], "exclusions": []}
        with os.fdopen(fd, "rb") as fichier:
            document = json.loads(self._chiffrement.decrypt(fichier.read()))
        if document.get("arbre") != self._arbre or document.get("version") != 1:
            raise ValueError("Registre incompatible")
        return document

    @staticmethod
    def _decisions(document: dict) -> list[Decision]:
        resultat = []
        for ligne in document["decisions"]:
            if ligne.get("cadre") is not None:
                ligne["cadre"] = tuple(ligne["cadre"])
            if "references" in ligne:
                ligne["references"] = tuple(ligne["references"])
            resultat.append(Decision(**ligne))
        return resultat

    def historique(self) -> list[Decision]:
        with self._exclusif():
            return self._decisions(self._lire_document())

    def instantane(self) -> tuple[list[Decision], Path, str]:
        """Lit les décisions et l'empreinte du registre sous le même verrou."""
        with self._exclusif():
            document = self._lire_document()
            if not self._fichier.exists():
                raise ValueError("Aucune décision enregistrée")
            with self._fichier.open("rb") as fichier:
                empreinte = hashlib.file_digest(fichier, "sha256").hexdigest()
            return self._decisions(document), self._fichier.resolve(), empreinte

    def ajouter(self, decision: Decision) -> None:
        with self._exclusif():
            document = self._lire_document()
            decisions = self._decisions(document)
            if decision.choix == "accepte":
                derniers = {}
                for ancienne in decisions:
                    if (ancienne.zone, ancienne.empreinte_photo) == (decision.zone, decision.empreinte_photo):
                        derniers[ancienne.personne] = ancienne.choix
                if any(personne != decision.personne and choix == "accepte" for personne, choix in derniers.items()):
                    raise ValueError("Une autre identité est déjà acceptée pour cette zone")
                self._refuser_personne_en_double(decisions, decision)
            decisions.append(decision)
            document["decisions"] = [asdict(d) for d in decisions]
            self._ecrire(document)

    @staticmethod
    def _refuser_personne_en_double(decisions: list[Decision], decision: Decision, sauf: str = "") -> None:
        """Une personne n'apparaît qu'une fois sur un cliché : refuse une seconde zone acceptée pour elle."""
        ailleurs: dict[str, str] = {}
        for ancienne in decisions:
            if (ancienne.empreinte_photo == decision.empreinte_photo and ancienne.personne == decision.personne
                    and ancienne.zone not in (decision.zone, sauf)):
                ailleurs[ancienne.zone] = ancienne.choix
        if "accepte" in ailleurs.values():
            raise ValueError("Cette personne est déjà acceptée sur une autre zone de cette photographie : "
                             "rejeter ou corriger d'abord l'autre zone")

    def _ecrire(self, document: dict) -> None:
        contenu = self._chiffrement.encrypt(json.dumps(document, ensure_ascii=False).encode())
        fd, nom = tempfile.mkstemp(prefix=".visages-", dir=self._dossier)
        try:
            with os.fdopen(fd, "wb") as fichier:
                fichier.write(contenu)
                fichier.flush()
                os.fsync(fichier.fileno())
            os.replace(nom, self._fichier)
        finally:
            if os.path.exists(nom):
                os.unlink(nom)

    def corriger_zone(self, ancienne_zone: str, decision: Decision) -> None:
        """Révoque les identités actives de l'ancien cadre et inscrit le nouveau atomiquement."""
        if not ancienne_zone or ancienne_zone == decision.zone or decision.choix != "accepte":
            raise ValueError("Correction de zone invalide")
        with self._exclusif():
            document = self._lire_document()
            decisions = self._decisions(document)
            actifs: dict[str, Decision] = {}
            nouveau: dict[str, str] = {}
            for d in decisions:
                if d.zone == ancienne_zone and d.empreinte_photo == decision.empreinte_photo:
                    actifs[d.personne] = d
                if d.zone == decision.zone and d.empreinte_photo == decision.empreinte_photo:
                    nouveau[d.personne] = d.choix
            if any(personne != decision.personne and choix == "accepte" for personne, choix in nouveau.items()):
                raise ValueError("Une autre identité est déjà acceptée pour cette zone")
            self._refuser_personne_en_double(decisions, decision, sauf=ancienne_zone)  # l'ancien cadre est révoqué ici
            for ancien in actifs.values():
                if ancien.choix == "accepte":
                    decisions.append(replace(ancien, choix="indetermine", auteur=decision.auteur,
                                             date=decision.date, justification="Cadre corrigé : " + decision.justification))
            decisions.append(decision)
            document["decisions"] = [asdict(d) for d in decisions]
            self._ecrire(document)

    def noter_commit(self, identifications: list[tuple[str, str]], photo: str, media: str, commit: str) -> None:
        """Ajoute aux décisions actives une référence au commit effectivement créé."""
        if not commit:
            raise ValueError("Référence de commit absente")
        with self._exclusif():
            document = self._lire_document()
            decisions = self._decisions(document)
            derniers = {(d.zone, d.personne): d for d in decisions if d.empreinte_photo == photo}
            nouvelles = []
            for zone, personne in identifications:
                decision = derniers.get((zone, personne))
                if decision is None or decision.choix != "accepte" or decision.media != media:
                    raise ValueError("Décision modifiée depuis la proposition")
                nouvelles.append(replace(decision, commit=commit, date=datetime.now(UTC).isoformat()))
            document["decisions"] = [asdict(d) for d in decisions + nouvelles]
            self._ecrire(document)

    def noter_transaction(self, identifications: list[tuple[str, str]], photo: str, media: str,
                          transaction: str) -> None:
        """Ajoute aux décisions actives l'identifiant de transaction Gramps Web."""
        if not transaction:
            raise ValueError("Référence de transaction absente")
        with self._exclusif():
            document = self._lire_document()
            decisions = self._decisions(document)
            derniers = {(d.zone, d.personne): d for d in decisions if d.empreinte_photo == photo}
            nouvelles = []
            for zone, personne in identifications:
                decision = derniers.get((zone, personne))
                if decision is None or decision.choix != "accepte" or decision.media != media:
                    raise ValueError("Décision modifiée depuis la proposition")
                nouvelles.append(replace(decision, transaction=transaction, date=datetime.now(UTC).isoformat()))
            document["decisions"] = [asdict(d) for d in decisions + nouvelles]
            self._ecrire(document)

    def noter_annulation(self, reference: str, auteur: str) -> int:
        """Inscrit qu'un lien écrit a été annulé dans l'arbre : les décisions encore acceptées sous cette
        référence de commit ou de transaction deviennent indéterminées. L'historique garde la référence annulée ;
        rien n'est supprimé et l'arbre n'est pas touché."""
        if not reference.strip() or not auteur.strip():
            raise ValueError("Référence et auteur requis")
        with self._exclusif():
            document = self._lire_document()
            decisions = self._decisions(document)
            derniers = {(d.zone, d.empreinte_photo, d.personne): d for d in decisions}
            nouvelles = [replace(d, choix="indetermine", auteur=auteur, date=datetime.now(UTC).isoformat(),
                                 commit="", transaction="",
                                 justification=f"Lien annulé dans l'arbre (référence {reference}) : " + d.justification)
                         for d in derniers.values()
                         if d.choix == "accepte" and reference in (d.commit, d.transaction)]
            if nouvelles:
                document["decisions"] = [asdict(d) for d in decisions + nouvelles]
                self._ecrire(document)
            return len(nouvelles)

    def purger(self, *, zone: str | None = None, personne: str | None = None,
               empreinte_photo: str | None = None, tout: bool = False) -> int:
        """Retire l'historique correspondant. La suppression des sauvegardes reste distincte."""
        if tout == bool(zone or personne or empreinte_photo):
            raise ValueError("Préciser un filtre ou demander la purge complète")
        with self._exclusif():
            document = self._lire_document()
            decisions = self._decisions(document)
            reste = [d for d in decisions if not (tout or (
                (zone is None or d.zone == zone) and (personne is None or d.personne == personne)
                and (empreinte_photo is None or d.empreinte_photo == empreinte_photo)))]
            if len(reste) != len(decisions):
                document["decisions"] = [asdict(d) for d in reste]
            exclusions = document.get("exclusions", [])
            purger_zone = zone is not None and personne is None and empreinte_photo is None
            conservees = [] if tout else [p for p in exclusions if not purger_zone or zone not in p]
            document["exclusions"] = conservees
            if tout or len(reste) != len(decisions) or len(conservees) != len(exclusions):
                self._ecrire(document)
            return len(decisions) - len(reste)

    def purger_photos(self, empreintes: set[str], zones: set[str] | frozenset[str] = frozenset()) -> int:
        """Retire les décisions de ces photographies et les exclusions de leurs zones.

        ``zones`` ajoute les zones connues du seul index (visages jamais identifiés mais séparés d'un groupe)."""
        with self._exclusif():
            document = self._lire_document()
            decisions = self._decisions(document)
            reste = [d for d in decisions if d.empreinte_photo not in empreintes]
            touchees = set(zones) | {d.zone for d in decisions if d.empreinte_photo in empreintes}
            exclusions = document.get("exclusions", [])
            conservees = [paire for paire in exclusions if not touchees.intersection(paire)]
            if len(reste) != len(decisions) or len(conservees) != len(exclusions):
                document["decisions"] = [asdict(d) for d in reste]
                document["exclusions"] = conservees
                self._ecrire(document)
            return len(decisions) - len(reste)

    def purger_anciennes(self, limite: datetime) -> int:
        """Retire les historiques entièrement antérieurs à ``limite`` et sans lien écrit.

        L'historique d'une zone pour une personne part en entier ou reste en entier : en retirer seulement le
        début ou la fin changerait le dernier choix, donc la décision active. Un historique dont une décision
        porte ``commit`` ou ``transaction`` trace un lien écrit dans l'arbre et n'expire pas. Les exclusions de
        rapprochement ne sont pas datées et restent en place."""
        if limite.tzinfo is None or limite.utcoffset() is None:
            raise ValueError("La limite doit préciser son fuseau horaire")
        with self._exclusif():
            document = self._lire_document()
            decisions = self._decisions(document)
            gardes = {(d.zone, d.empreinte_photo, d.personne) for d in decisions
                      if d.commit or d.transaction or datetime.fromisoformat(d.date) >= limite}
            reste = [d for d in decisions if (d.zone, d.empreinte_photo, d.personne) in gardes]
            if len(reste) != len(decisions):
                document["decisions"] = [asdict(d) for d in reste]
                self._ecrire(document)
            return len(decisions) - len(reste)

    def choix_actuel(self, zone: str, empreinte_photo: str, personne: str) -> Decision | None:
        """Retourne la dernière décision pour cette photo, zone et personne."""
        return next((d for d in reversed(self.historique())
                     if (d.zone, d.empreinte_photo, d.personne) == (zone, empreinte_photo, personne)), None)

    def personnes_rejetees(self, zone: str, empreinte_photo: str) -> set[str]:
        """Retrouve les refus actifs après recalcul des vecteurs."""
        decisions: dict[str, str] = {}
        for decision in self.historique():
            if (decision.zone, decision.empreinte_photo) == (zone, empreinte_photo):
                decisions[decision.personne] = decision.choix
        return {personne for personne, choix in decisions.items() if choix == "rejete"}

    def exclure_rapprochement(self, premiere: str, seconde: str) -> None:
        """Mémorise une séparation explicite entre deux zones identifiées par leur empreinte stable."""
        if not premiere or not seconde or premiere == seconde:
            raise ValueError("Deux zones distinctes sont requises")
        paire = sorted((premiere, seconde))
        with self._exclusif():
            document = self._lire_document()
            exclusions = document.setdefault("exclusions", [])
            if paire not in exclusions:
                exclusions.append(paire)
                self._ecrire(document)

    def exclusions(self, zones: set[str]) -> set[frozenset[str]]:
        with self._exclusif():
            document = self._lire_document()
            return {frozenset(paire) for paire in document.get("exclusions", []) if set(paire) <= zones}

    def oublier_exclusions(self, zones: set[str]) -> None:
        with self._exclusif():
            document = self._lire_document()
            exclusions = document.get("exclusions", [])
            restantes = [paire for paire in exclusions if not zones.intersection(paire)]
            if len(restantes) != len(exclusions):
                document["exclusions"] = restantes
                self._ecrire(document)
