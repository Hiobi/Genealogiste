"""Index local expérimental de vecteurs, chiffrés avant écriture SQLite."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .visages import Espace, Vecteur


class IndexVisages:
    """Index par arbre. La clé est gérée hors de cet index et reste indispensable."""

    def __init__(self, repertoire: Path, arbre: str, cle: bytes):
        from cryptography.fernet import Fernet

        if not re.fullmatch(r"[a-f0-9]{64}", arbre):
            raise ValueError("Identifiant d'arbre invalide")
        repertoire = Path(repertoire)
        if repertoire.is_symlink() or not repertoire.is_dir():
            raise ValueError("Répertoire privé inexistant ou lien symbolique")
        infos = repertoire.stat()
        if infos.st_mode & 0o077 or (hasattr(os, "geteuid") and infos.st_uid != os.geteuid()):
            raise ValueError("Répertoire non privé")
        self._chemin = repertoire / f"{arbre}.sqlite"
        self._arbre = arbre
        self._chiffrement = Fernet(cle)
        fd = os.open(self._chemin, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            fichier = os.fstat(fd)
            if (not stat.S_ISREG(fichier.st_mode) or fichier.st_mode & 0o077
                    or (hasattr(os, "geteuid") and fichier.st_uid != os.geteuid())):
                raise ValueError("Fichier d'index non privé")
        finally:
            os.close(fd)
        with self._ecriture() as base, base:
            base.execute("CREATE TABLE IF NOT EXISTS vecteurs (zone TEXT PRIMARY KEY, valeur BLOB NOT NULL)")

    def _ecriture(self):
        """Connexion d'écriture. L'effacement des octets libérés est demandé à chaque fois : le réglage ne vaut que
        pour la connexion, et un remplacement ou un réagencement de page laisserait sinon une copie du vecteur
        chiffré dans le fichier quand SQLite n'est pas compilé avec SECURE_DELETE."""
        base = sqlite3.connect(self._chemin)
        try:
            base.execute("PRAGMA secure_delete=ON")
        except BaseException:
            base.close()
            raise
        return closing(base)

    @staticmethod
    def _verifier_zone(zone: str) -> None:
        if not re.fullmatch(r"[a-f0-9]{64}", zone):
            raise ValueError("Identifiant de zone invalide")

    def enregistrer(self, zone: str, vecteur: Vecteur) -> None:
        self.enregistrer_lot({zone: vecteur})

    def enregistrer_lot(self, vecteurs: dict[str, Vecteur], *, metadonnees: dict[str, dict] | None = None) -> None:
        lignes = []
        for zone, vecteur in vecteurs.items():
            self._verifier_zone(zone)
            document = {"arbre": self._arbre, "zone": zone, "espace": asdict(vecteur.espace),
                        "valeurs": vecteur.valeurs, "metadonnees": (metadonnees or {}).get(zone, {})}
            chiffre = self._chiffrement.encrypt(json.dumps(document, separators=(",", ":")).encode())
            lignes.append((zone, chiffre))
        with self._ecriture() as base, base:
            base.executemany("INSERT OR REPLACE INTO vecteurs VALUES (?, ?)", lignes)

    def lire(self, zone: str, espace: Espace) -> Vecteur | None:
        self._verifier_zone(zone)
        with closing(sqlite3.connect(self._chemin)) as base, base:
            ligne = base.execute("SELECT valeur FROM vecteurs WHERE zone = ?", (zone,)).fetchone()
        if ligne is None:
            return None
        document = json.loads(self._chiffrement.decrypt(ligne[0]))
        if document["arbre"] != self._arbre or document["zone"] != zone:
            raise ValueError("Index incompatible")
        if document["espace"] != asdict(espace):
            return None  # Réindexation nécessaire après un changement de modèle ou de prétraitement.
        return Vecteur(espace, tuple(document["valeurs"]))

    def lister(self, espace: Espace) -> list[tuple[str, Vecteur, dict]]:
        """Charge uniquement les vecteurs compatibles, avec leurs métadonnées chiffrées."""
        with closing(sqlite3.connect(self._chemin)) as base, base:
            lignes = base.execute("SELECT zone, valeur FROM vecteurs ORDER BY zone").fetchall()
        sortie = []
        for zone, valeur in lignes:
            document = json.loads(self._chiffrement.decrypt(valeur))
            if document["arbre"] != self._arbre or document["zone"] != zone:
                raise ValueError("Index incompatible")
            if document["espace"] == asdict(espace):
                sortie.append((zone, Vecteur(espace, tuple(document["valeurs"])), document.get("metadonnees", {})))
        return sortie

    def parcourir(self) -> list[tuple[str, dict]]:
        """Zone et métadonnées de chaque ligne, quel que soit l'espace du modèle (purges par fonds ou par âge)."""
        with closing(sqlite3.connect(self._chemin)) as base, base:
            lignes = base.execute("SELECT zone, valeur FROM vecteurs ORDER BY zone").fetchall()
        sortie = []
        for zone, valeur in lignes:
            document = json.loads(self._chiffrement.decrypt(valeur))
            if document["arbre"] != self._arbre or document["zone"] != zone:
                raise ValueError("Index incompatible")
            sortie.append((zone, document.get("metadonnees") or {}))
        return sortie

    def zones_des_photos(self, empreintes: set[str]) -> set[str]:
        """Zones dont le vecteur a été calculé sur l'une de ces photographies (métadonnée ``photo``)."""
        return {zone for zone, meta in self.parcourir() if meta.get("photo") in empreintes}

    def zones_expirees(self, limite: datetime) -> set[str]:
        """Zones dont le vecteur a été calculé avant ``limite`` (métadonnée ``calcule``, date ISO avec fuseau).

        Un vecteur sans date exploitable est tenu pour expiré : il se recalcule depuis la photographie."""
        if limite.tzinfo is None or limite.utcoffset() is None:
            raise ValueError("La limite doit préciser son fuseau horaire")
        expirees = set()
        for zone, meta in self.parcourir():
            try:
                calcule = datetime.fromisoformat(meta["calcule"])
                recent = calcule.utcoffset() is not None and calcule >= limite
            except (KeyError, TypeError, ValueError):
                recent = False
            if not recent:
                expirees.add(zone)
        return expirees

    def supprimer(self, zone: str) -> bool:
        self._verifier_zone(zone)
        with self._ecriture() as base, base:
            return bool(base.execute("DELETE FROM vecteurs WHERE zone = ?", (zone,)).rowcount)

    def supprimer_lot(self, zones: set[str]) -> int:
        for zone in zones:
            self._verifier_zone(zone)
        with self._ecriture() as base, base:
            return sum(base.execute("DELETE FROM vecteurs WHERE zone = ?", (zone,)).rowcount for zone in sorted(zones))

    def purger(self) -> int:
        with self._ecriture() as base, base:
            return base.execute("DELETE FROM vecteurs").rowcount
