"""Écritures sûres : remplacement atomique, verrou interprocessus, journaux JSONL tolérants (#38, #44, #53)."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None
    import msvcrt

LOCK_NAME = ".genealogiste.lock"
_THREADS: dict[str, threading.RLock] = {}
_GUARD = threading.Lock()


def ecrire_atomique(path: Path, text: str | bytes) -> None:
    """Écrit dans un temporaire du même répertoire, fsync, puis os.replace : jamais de fichier tronqué."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text if isinstance(text, bytes) else text.encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    with contextlib.suppress(OSError):  # répertoire : rend le renommage durable (POSIX)
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


@contextlib.contextmanager
def verrou(directory: Path, nom: str = LOCK_NAME) -> Iterator[None]:
    """Verrou exclusif sur le répertoire de données, entre processus (flock) et entre fils d'exécution.
    nom : fichier de verrou (un verrou distinct par ressource, ex. le journal, n'attend pas l'arbre)."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    key = f"{directory.resolve()}/{nom}"
    with _GUARD:
        rlock = _THREADS.setdefault(key, threading.RLock())
    with rlock:
        fh = open(directory / nom, "a+b")  # noqa: SIM115
        try:
            if fcntl:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            else:  # pragma: no cover
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            yield
        finally:
            if fcntl:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            fh.close()


def ajouter_jsonl(path: Path, entry: dict) -> None:
    """Ajoute une ligne (flush + fsync). Une dernière ligne tronquée par un arrêt est isolée par un saut de ligne."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as fh:
        fh.seek(0, os.SEEK_END)
        prefix = b""
        if fh.tell():
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":
                prefix = b"\n"
        fh.write(prefix + (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())


def lire_jsonl(path: Path) -> tuple[list[dict], list[int]]:
    """(entrées valides, numéros des lignes illisibles) : une ligne corrompue n'empêche pas de lire les autres."""
    path = Path(path)
    if not path.exists():
        return [], []
    ok, bad = [], []
    for i, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            bad.append(i)
            continue
        if isinstance(e, dict):
            ok.append(e)
        else:
            bad.append(i)
    return ok, bad


def _analyser_lignes(texte: str, premier: int, ok: list[dict], bad: list[int]) -> int:
    """Lignes de ``texte`` comme lire_jsonl (même découpage, mêmes numéros à partir de ``premier``) ; renvoie le
    numéro de la ligne suivante."""
    i = premier - 1
    for i, line in enumerate(texte.splitlines(), start=premier):
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            bad.append(i)
            continue
        if isinstance(e, dict):
            ok.append(e)
        else:
            bad.append(i)
    return i + 1


class LecteurJsonl:
    """Lecture incrémentale d'un journal JSONL en ajout seul (#447) : résultat identique à :func:`lire_jsonl` (mêmes
    entrées, mêmes numéros de lignes illisibles), sans relire ni réanalyser ce qui l'a déjà été.

    - Fichier inchangé (même inode, même taille, même date de modification à la nanoseconde) : aucune lecture.
    - Fichier agrandi (même inode, octets déjà lus intacts : contrôle des derniers octets avant la reprise) : seules
      les lignes ajoutées sont lues. La reprise se fait toujours juste après un saut de ligne ``\\n`` : le découpage
      de ``str.splitlines`` et le décodage UTF-8 (erreurs remplacées) y sont les mêmes que sur le fichier entier.
      Une dernière ligne sans saut de ligne (écriture en cours, arrêt brutal) est analysée à chaque lecture, jamais
      retenue : complétée ensuite, elle est relue entière.
    - Autre cas (fichier remplacé, tronqué, réécrit sans s'agrandir, début modifié) : relecture complète.

    Les entrées renvoyées sont partagées entre les lectures : les appelants ne les modifient pas (les listes
    renvoyées, elles, sont neuves). Sûr entre fils d'exécution (verrou interne)."""

    SIGNATURE = 256  # octets relus avant le point de reprise pour vérifier que le début n'a pas changé

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.relectures_completes = 0  # compteurs (tests, banc)
        self.lectures_incrementales = 0
        self._vider()

    def _vider(self) -> None:
        self._cle: tuple[int, int] | None = None  # (st_dev, st_ino)
        self._etat: tuple[int, int] | None = None  # (octets lus, st_mtime_ns avant lecture)
        self._offset = 0  # fin de la dernière ligne complète (juste après un saut de ligne)
        self._signature = b""
        self._ok: list[dict] = []
        self._bad: list[int] = []
        self._suivante = 1  # numéro de la première ligne après self._offset
        self._fin: tuple[list[dict], list[int]] = ([], [])  # dernière ligne incomplète analysée

    def lire(self) -> tuple[list[dict], list[int]]:
        with self._lock:
            try:
                st = os.stat(self.path)
            except FileNotFoundError:
                self._vider()
                return [], []
            cle = (st.st_dev, st.st_ino)
            if cle == self._cle and self._etat == (st.st_size, st.st_mtime_ns):
                return self._ok + self._fin[0], self._bad + self._fin[1]
            with open(self.path, "rb") as fh:
                if not self._reprise_possible(fh, cle, st.st_size):
                    self._vider()
                    self._cle = cle
                    self.relectures_completes += 1
                else:
                    self.lectures_incrementales += 1
                fh.seek(self._offset)
                data = fh.read()
            coupe = data.rfind(b"\n") + 1  # 0 : aucune ligne complète nouvelle
            if coupe:
                self._suivante = _analyser_lignes(data[:coupe].decode("utf-8", errors="replace"), self._suivante,
                                                  self._ok, self._bad)
                self._offset += coupe
                self._signature = (self._signature + data[:coupe])[-self.SIGNATURE:]
            fin_ok: list[dict] = []
            fin_bad: list[int] = []
            if coupe < len(data):
                _analyser_lignes(data[coupe:].decode("utf-8", errors="replace"), self._suivante, fin_ok, fin_bad)
            self._fin = (fin_ok, fin_bad)
            self._etat = (self._offset + len(data) - coupe, st.st_mtime_ns)
            return self._ok + fin_ok, self._bad + fin_bad

    def _reprise_possible(self, fh, cle: tuple[int, int], taille: int) -> bool:
        # sans agrandissement, un changement de date est une réécriture sur place : relecture complète
        if cle != self._cle or self._etat is None or taille <= self._etat[0]:
            return False
        if not self._signature:
            return self._offset == 0
        fh.seek(self._offset - len(self._signature))
        return fh.read(len(self._signature)) == self._signature
