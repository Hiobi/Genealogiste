"""Lecture incrémentale du journal des transactions Gramps (``gramps-transactions.jsonl``, #447).

Le journal grossit d'une à trois lignes par écriture et porte, dans ses lignes « intention » et « envoyee », les objets
complets de chaque transaction : plusieurs dizaines de mégaoctets après quelques milliers d'écritures. Le relire et
l'analyser en entier à chaque proposition coûtait plusieurs secondes.

Ici, chaque ligne n'est analysée qu'une fois par processus : les lignes ajoutées depuis la lecture précédente sont lues
à partir du dernier décalage, et seules les entrées « légères » (sans ``items`` ni ``medias_apres_envoi``) restent en
mémoire. Les champs lourds sont relus à la demande, par décalage, pour les seules entrées qui en ont besoin
(historique, annulation, reprise). Un journal tronqué, remplacé ou réécrit (taille plus petite, autre inode) est relu
en entier.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

LOURDS = ("items", "medias_apres_envoi")
TETE = 256


class JournalTransactions:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._verrou = threading.Lock()
        self._vider()

    def _vider(self) -> None:
        self._ino: int | None = None
        self._tete = b""  # premiers octets analysés : un journal réécrit sous le même inode est détecté
        self._offset = 0  # octets analysés (jusqu'au dernier saut de ligne)
        self._ligne = 0  # lignes analysées (numérotation des lignes illisibles)
        self._entrees: dict[str, dict] = {}  # id -> entrée fusionnée, sans champs lourds
        self._lourds: dict[str, list[int]] = {}  # id -> décalages des lignes portant des champs lourds
        self._corrompues: list[int] = []

    # ------------------------------------------------------------------ lecture
    @staticmethod
    def _analyser(ligne: bytes, numero: int, debut: int, entrees: dict, lourds: dict | None,
                  corrompues: list[int]) -> None:
        """Fusionne une ligne ; ``lourds`` None : champs lourds gardés dans l'entrée (dernière ligne non mémorisée)."""
        if not ligne.strip():
            return
        try:
            e = json.loads(ligne.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            corrompues.append(numero)
            return
        if not isinstance(e, dict):
            corrompues.append(numero)
            return
        ident = e.get("id", "")
        if lourds is not None and any(k in e for k in LOURDS):
            lourds.setdefault(ident, []).append(debut)
            for k in LOURDS:
                e.pop(k, None)
        entrees.setdefault(ident, {}).update(e)

    def _mettre_a_jour(self) -> tuple[dict[str, dict], list[int]]:
        """(entrées fusionnées, lignes illisibles) à jour ; la dernière ligne sans saut de ligne (écriture en cours
        ou arrêt brutal) est analysée à chaque lecture sans être mémorisée."""
        try:
            st = self.path.stat()
        except FileNotFoundError:
            self._vider()
            return {}, []
        with self.path.open("rb") as fh:
            if self._offset and (st.st_ino != self._ino or st.st_size < self._offset
                                 or fh.read(len(self._tete)) != self._tete
                                 or (fh.seek(self._offset - 1), fh.read(1))[1] != b"\n"):
                self._vider()
            self._ino = st.st_ino
            fh.seek(self._offset)
            bloc = fh.read() if st.st_size > self._offset else b""
        reste = b""
        if bloc:
            fin = bloc.rfind(b"\n") + 1
            pos = self._offset
            for ligne in bloc[:fin].split(b"\n")[:-1] if fin else []:
                self._ligne += 1
                self._analyser(ligne, self._ligne, pos, self._entrees, self._lourds, self._corrompues)
                pos += len(ligne) + 1
            self._offset += fin
            if len(self._tete) < TETE:
                self._tete = (self._tete + bloc[:fin])[:TETE]
            reste = bloc[fin:]
        if not reste.strip():
            return self._entrees, list(self._corrompues)
        entrees = {k: dict(v) for k, v in self._entrees.items()}
        corrompues = list(self._corrompues)
        self._analyser(reste, self._ligne + 1, self._offset, entrees, None, corrompues)
        return entrees, corrompues

    def entrees(self, limit: int = 20) -> tuple[list[dict], list[int]]:
        """(``limit`` dernières transactions sans champs lourds, copies ; lignes illisibles)."""
        with self._verrou:
            entrees, corrompues = self._mettre_a_jour()
            return [dict(e) for e in list(entrees.values())[-limit:]] if limit > 0 else [], corrompues

    def completer(self, entree: dict) -> dict:
        """Entrée avec ses champs lourds relus dans le journal (dans l'ordre des lignes : la dernière l'emporte)."""
        with self._verrou:
            decalages = list(self._lourds.get(entree.get("id", ""), []))
        if not decalages:
            return entree
        out = dict(entree)
        with self.path.open("rb") as fh:
            for d in decalages:
                fh.seek(d)
                try:
                    e = json.loads(fh.readline().decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    continue
                for k in LOURDS:
                    if isinstance(e, dict) and k in e:
                        out[k] = e[k]
        return out
