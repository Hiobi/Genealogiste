"""Scène de groupe synthétique, faux moteur et fausse fenêtre pour les tests de visages (#453).

Aucune image réelle ni aucun poids : les clichés sont des aplats générés, les vecteurs sont fixés à la main.
"""

from __future__ import annotations

import hashlib
import shutil
import socket
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from cryptography.fernet import Fernet
from PIL import Image

from genealogiste_mcp.chemins import localiser
from genealogiste_mcp.models import Media
from genealogiste_mcp.visages import Espace, Photo
from genealogiste_mcp.visages_index import IndexVisages
from genealogiste_mcp.visages_interface import ChoixRevue
from genealogiste_mcp.visages_parcours import ZoneDetectee, analyser_media, revoir_zones
from genealogiste_mcp.visages_registre import Registre

ESPACE = Espace("faux-moteur", "1", "e" * 64, "faux-pretraitement", 2)
CADRE_PORTRAIT = (5, 5, 30, 30)
CADRE_A, CADRE_B, CADRE_C, CADRE_D = (10, 10, 30, 30), (60, 10, 30, 30), (110, 10, 30, 30), (160, 10, 30, 30)
CADRE_B_CORRIGE = (58, 8, 34, 34)
# Valeurs reconnaissables, recherchées en clair dans les sorties par les tests de confidentialité.
VECTEURS = {
    "portrait-i1.png": [(CADRE_PORTRAIT, (1.0, 0.0))],
    "portrait-i3.png": [(CADRE_PORTRAIT, (0.0, 1.0))],
    "groupe.png": [(CADRE_A, (0.987654321, 0.0543219876)), (CADRE_B, (0.7071234567, 0.7069876543)),
                   (CADRE_C, (0.0512345678, 0.9876123456)), (CADRE_D, (-0.6123456789, -0.7912345678))],
    "album.png": [(CADRE_PORTRAIT, (-0.6123456789, -0.7912345678))],
}
MEDIAS = {"O1": "groupe.png", "O2": "portrait-i1.png", "O3": "portrait-i3.png", "O4": "album.png"}
SEUIL, MARGE = 0.8, 0.1


def isolation_disponible() -> bool:
    unshare = shutil.which("unshare") if sys.platform == "linux" else None
    return bool(unshare) and not subprocess.run([unshare, "--user", "--map-root-user", "--net", "true"],
                                                capture_output=True, check=False).returncode


def interdire_reseau(monkeypatch) -> list:
    """Toute création de socket ou résolution de nom dans le processus de test devient une erreur."""
    tentatives: list = []

    def interdit(*args, **kwargs):
        tentatives.append(args)
        raise AssertionError("sortie réseau pendant l'analyse")

    for nom in ("socket", "create_connection", "getaddrinfo", "gethostbyname", "socketpair"):
        monkeypatch.setattr(socket, nom, interdit)
    return tentatives


def valeurs_sensibles() -> set[str]:
    """Écritures décimales des composantes des faux vecteurs."""
    return {repr(abs(valeur)) for visages in VECTEURS.values() for _, vecteur in visages for valeur in vecteur
            if abs(valeur) not in (0.0, 1.0)}


class FauxMoteur:
    """Remplace `visages_processus.executer` : régions et vecteurs fixés par nom de fichier."""

    def __init__(self) -> None:
        self.espace = ESPACE
        self.requetes: list[dict] = []
        self.cadres: dict[tuple, list[float]] = {}  # vecteur rendu pour un cadre tracé à la main, absent = null

    def __call__(self, requete: dict) -> dict:
        self.requetes.append(requete)
        contenu = localiser(requete["racines"], requete["photo"]).read_bytes()
        return {"empreinte": hashlib.sha256(contenu).hexdigest(), "espace": asdict(self.espace),
                "cadres": [{"cadre": list(cadre), "vecteur": self.cadres.get(tuple(cadre))}
                           for cadre in requete.get("cadres", [])],
                "visages": [{"region": {"x": float(x), "y": float(y), "largeur": float(largeur),
                                        "hauteur": float(hauteur), "confiance": 0.9}, "vecteur": list(vecteur)}
                            for (x, y, largeur, hauteur), vecteur in VECTEURS[Path(requete["photo"]).name]]}


@dataclass
class Scene:
    app: object
    arbre: object
    registre: Registre
    index: IndexVisages
    prive: Path
    cle: bytes
    moteur: FauxMoteur
    originaux: dict[str, bytes]
    reponses: dict[tuple, ChoixRevue | None] = field(default_factory=dict)
    presentes: dict[tuple, list] = field(default_factory=dict)
    informations: dict[tuple, tuple] = field(default_factory=dict)
    droits: dict = field(default_factory=lambda: {"droits_confirmes": True,
                                                  "justification_inconnus": "fonds synthétique autorisé"})

    @property
    def config(self):
        return self.app.config

    def fenetre(self, photo: Photo, cadre: tuple, candidats: list, *, seuil: float, marge: float,
                recalcul: bool = False, information: str = ""):
        """Fausse fenêtre : note les candidats présentés et rend la réponse prévue pour ce cadre.

        Une réponse sous forme de liste est consommée présentation après présentation (recalcul puis décision)."""
        self.presentes[cadre] = list(candidats)
        self.informations[cadre] = (recalcul, information)
        reponse = self.reponses.get(cadre)
        return reponse.pop(0) if isinstance(reponse, list) else reponse

    def analyser(self, media: str, personnes: list[str] | None = None, **options) -> tuple[Photo, list[ZoneDetectee]]:
        return analyser_media(self.config, self.arbre, self.index, media, personnes or [],
                              detection=self.prive / "detection", sha_detection="d" * 64,
                              reconnaissance=self.prive / "reconnaissance", sha_reconnaissance="r" * 64,
                              **self.droits, **options)

    def revoir(self, media: str, photo: Photo, zones: list[ZoneDetectee], **options) -> int:
        self.presentes.clear()
        return revoir_zones(self.config, self.arbre, self.registre, self.index, media, photo, zones,
                            auteur="chercheuse", seuil=SEUIL, marge=MARGE, **self.droits, **options)

    def identifier_portrait(self, media: str, personne: str) -> str:
        """Analyse un portrait légendé puis l'identifie manuellement, comme le ferait le relecteur."""
        photo, zones = self.analyser(media)
        self.reponses = {CADRE_PORTRAIT: ChoixRevue(personne, "accepte", "légende au dos du tirage", True,
                                                    CADRE_PORTRAIT)}
        assert self.revoir(media, photo, zones) == 1
        self.reponses = {}
        return zones[0].identifiant

    def constituer_galerie(self) -> dict[str, str]:
        return {"I1": self.identifier_portrait("O2", "I1"), "I3": self.identifier_portrait("O3", "I3")}

    def verifier_originaux(self) -> None:
        for nom, contenu in self.originaux.items():
            assert (self.config.data_dir / nom).read_bytes() == contenu, nom


def creer_scene(app, tmp_path: Path, monkeypatch) -> Scene:
    """Arbre `app_famille` complété de quatre clichés synthétiques, registre et index privés vides."""
    originaux = {}
    for rang, nom in enumerate(MEDIAS.values()):
        chemin = app.config.data_dir / nom
        Image.new("L", (200, 60), 40 + 50 * rang).save(chemin)
        originaux[nom] = chemin.read_bytes()
    arbre = app.store.load()
    for identifiant, nom in MEDIAS.items():
        arbre.medias[identifiant] = Media(id=identifiant, fichier=nom)
    app.store.write(arbre)
    app.store.commit("clichés synthétiques")
    prive = tmp_path / "visages-prive"
    prive.mkdir(mode=0o700)
    cle = Fernet.generate_key()
    scene = Scene(app, app.store.load(), Registre(prive, "a" * 64, cle), IndexVisages(prive, "a" * 64, cle),
                  prive, cle, FauxMoteur(), originaux)
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.executer", scene.moteur)
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.revoir", scene.fenetre)
    return scene
