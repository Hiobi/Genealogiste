"""Opérations Git locales confinées pour le rattachement de photographies."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from .tree.store import GitError, TreeStore


class TreeStoreSansReseau(TreeStore):
    """Exécute Git dans un espace réseau isolé et sous filtre seccomp."""

    def __init__(self, data_dir, delai: float = 60.0):
        super().__init__(data_dir, remote="", delai=delai)

    def _git(self, *args: str, check: bool = True) -> str:
        unshare = shutil.which("unshare") if sys.platform == "linux" else None
        if not unshare:
            raise GitError("Isolation réseau de Git indisponible")
        environnement = dict(os.environ)
        environnement.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_ASKPASS="", SSH_ASKPASS="")
        commande = [unshare, "--user", "--map-root-user", "--net", sys.executable, "-m",
                    "genealogiste_mcp.visages_processus", "--git", "-C", str(self.dir), *args]
        try:
            resultat = subprocess.run(commande, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                                      timeout=self.delai, env=environnement, close_fds=True, check=False)
        except subprocess.TimeoutExpired as exc:
            raise GitError("Délai dépassé pendant l'opération Git isolée") from exc
        if check and resultat.returncode:
            raise GitError("Opération Git locale isolée impossible")
        return resultat.stdout
