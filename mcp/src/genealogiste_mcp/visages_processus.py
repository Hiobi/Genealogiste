"""Exécution expérimentale des moteurs dans un processus Linux sans sockets."""

from __future__ import annotations

import ctypes
import ctypes.util
import errno
import json
import os
import shutil
import subprocess
import sys
from importlib.util import find_spec


def _interdire_reseau() -> None:
    """Interdit les appels système réseau, y compris les sockets Unix."""
    if sys.platform != "linux":
        raise RuntimeError("Isolation réseau indisponible sur cette plateforme")
    chemin = ctypes.util.find_library("seccomp")
    if not chemin:
        raise RuntimeError("libseccomp est nécessaire pour l'isolation réseau")
    lib = ctypes.CDLL(chemin, use_errno=True)
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    lib.seccomp_rule_add.restype = ctypes.c_int
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_load.restype = ctypes.c_int
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    contexte = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not contexte:
        raise RuntimeError("Création du filtre réseau impossible")
    try:
        for nom in (b"socket", b"socketpair", b"connect", b"bind", b"listen", b"accept", b"accept4",
                    b"sendto", b"sendmsg", b"sendmmsg", b"recvfrom", b"recvmsg", b"recvmmsg",
                    b"io_uring_setup", b"io_uring_enter", b"io_uring_register"):
            numero = lib.seccomp_syscall_resolve_name(nom)
            if numero >= 0 and lib.seccomp_rule_add(contexte, 0x00050000 | errno.EPERM, numero, 0) != 0:
                raise RuntimeError("Configuration du filtre réseau impossible")
        if lib.seccomp_load(contexte) != 0:
            raise RuntimeError("Activation du filtre réseau impossible")
    finally:
        lib.seccomp_release(contexte)


def executer(requete: dict, *, delai: float = 120) -> dict:
    """Démarre un enfant dédié, sans hériter de descripteurs réseau."""
    if delai <= 0:
        raise ValueError("Délai invalide")
    unshare = shutil.which("unshare") if sys.platform == "linux" else None
    if not unshare:
        raise RuntimeError("Espace réseau isolé indisponible sur cette plateforme")
    if requete.get("operation") == "analyser":
        from pathlib import Path

        from .visages import (
            ARCFACE_AUTORISE,
            DLIB_REPERES_AUTORISE,
            DLIB_RESEAU_AUTORISE,
            SFACE_AUTORISE,
            YUNET_AUTORISE,
            verifier_modele,
        )

        for nom, hash_nom in (("detection", "sha_detection"), ("reconnaissance", "sha_reconnaissance")):
            try:
                verifier_modele(Path(requete[nom]), requete[hash_nom])
            except OSError as exc:
                raise ValueError(f"Fichier de modèle {nom} absent ou illisible") from exc
        moteur = requete.get("moteur", "opencv")
        autorises = {"opencv": (YUNET_AUTORISE, SFACE_AUTORISE),
                     "dlib": (DLIB_REPERES_AUTORISE, DLIB_RESEAU_AUTORISE),
                     "arcface": (YUNET_AUTORISE, ARCFACE_AUTORISE)}
        if (requete["sha_detection"], requete["sha_reconnaissance"]) != autorises.get(moteur):
            raise ValueError("Modèle non autorisé par le manifeste local")
        option, modules = {"opencv": ("visages", ("cv2", "numpy")), "dlib": ("visages-dlib", ("dlib", "numpy")),
                           "arcface": ("visages-arcface", ("cv2", "numpy", "onnxruntime"))}[moteur]
        if any(find_spec(module) is None for module in modules):
            raise RuntimeError(f"Bibliothèques du moteur absentes : installer l'option « {option} »")
    # Erreurs levées hors des blocs except : l'exception d'origine porte la sortie de l'enfant, vecteurs compris.
    try:
        processus = subprocess.run(
            [unshare, "--user", "--map-root-user", "--net", sys.executable,
             "-m", "genealogiste_mcp.visages_processus", "--enfant"],
            input=json.dumps(requete), text=True, capture_output=True, close_fds=True, timeout=delai, check=False,
        )
    except subprocess.TimeoutExpired:
        processus = None
    if processus is None:
        raise RuntimeError("Délai dépassé pendant le calcul local isolé")
    if processus.returncode != 0:
        raise RuntimeError("Le calcul local isolé a échoué ou l'isolation est indisponible")
    try:
        resultat = json.loads(processus.stdout)
    except json.JSONDecodeError:
        resultat = None
    if not isinstance(resultat, dict):
        raise RuntimeError("Réponse invalide du processus local")
    return resultat


def _enfant() -> None:
    requete = json.load(sys.stdin)
    _interdire_reseau()
    if requete == {"operation": "verifier_isolation"}:
        import socket

        try:
            socket.socket()
        except OSError as exc:
            if exc.errno == errno.EPERM:
                print(json.dumps({"reseau_bloque": True}))
                return
        raise RuntimeError("Isolation réseau inefficace")
    if requete.get("operation") == "analyser":
        from dataclasses import asdict
        from pathlib import Path

        from .visages import OpenCVSFace, Region, charger_photo, masquer_photo, region_masquee, verifier_cadre

        photo = charger_photo([Path(p) for p in requete["racines"]], requete["photo"])
        masques = [tuple(masque) for masque in requete.get("masques", [])]
        if masques:
            photo = masquer_photo(photo, masques)
        if requete.get("moteur", "opencv") == "opencv":
            classe = OpenCVSFace
        elif requete["moteur"] == "dlib":
            from .visages_dlib import DlibResnet

            classe = DlibResnet
        elif requete["moteur"] == "arcface":
            from .visages_arcface import OnnxArcFace

            classe = OnnxArcFace
        else:
            raise ValueError("Moteur inconnu")
        moteur = classe(Path(requete["detection"]), requete["sha_detection"],
                        Path(requete["reconnaissance"]), requete["sha_reconnaissance"])
        regions = moteur.detecter(photo)
        regions = [r for r in regions if not region_masquee(r, masques)]
        # Cadres tracés par le relecteur : un vecteur ou null, jamais de zone masquée.
        cadres = []
        for cadre in requete.get("cadres", []):
            cadre = verifier_cadre(photo, tuple(cadre))
            masque = region_masquee(Region(*map(float, cadre), (0.0,) * 10, None), masques)
            vecteur = None if masque else moteur.extraire_cadre(photo, cadre)
            cadres.append({"cadre": cadre, "vecteur": None if vecteur is None else vecteur.valeurs})
        print(json.dumps({"cadres": cadres, "empreinte": photo.empreinte, "dimensions": photo.dimensions_originales,
                          "orientation": photo.orientation_exif, "espace": asdict(moteur.espace),
                          "visages": [{"region": asdict(region),
                                       "vecteur": moteur.extraire_region(photo, region).valeurs}
                                      for region in regions]}))
        return
    raise ValueError("Opération inconnue")


if __name__ == "__main__":
    if sys.argv[1:] == ["--enfant"]:
        _enfant()
    elif len(sys.argv) > 2 and sys.argv[1] == "--git":
        _interdire_reseau()
        os.execvp("git", ["git", "-c", "core.hooksPath=/dev/null", *sys.argv[2:]])
