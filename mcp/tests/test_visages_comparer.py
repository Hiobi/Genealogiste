"""Comparaison exploratoire de photographies (#453) : images synthétiques, faux moteur, aucun résultat réel."""

import hashlib
import random
import tomllib
from dataclasses import asdict
from pathlib import Path

import pytest
from PIL import Image
from visages_faux import interdire_reseau

from genealogiste_mcp import visages_comparer as comparer
from genealogiste_mcp.visages import SFACE_AUTORISE, Espace, quasi_doublon, signature_visuelle

ESPACE = Espace("opencv-sface", "faux-1", SFACE_AUTORISE, "faux-pretraitement", 2)
# Un visage par photographie, sauf le groupe ; vecteurs fixés à la main.
VECTEURS = {"a.png": [(1.0, 0.0)], "b.png": [(0.8, 0.6)], "groupe.png": [(0.0, 1.0), (-1.0, 0.0)], "vide.png": []}


def motif(graine: str) -> Image.Image:
    points = random.Random(graine).randbytes(12 * 9)
    return Image.frombytes("L", (12, 9), points).resize((120, 90), Image.Resampling.NEAREST).convert("RGB")


class Scene:
    def __init__(self, tmp_path, monkeypatch):
        self.dossier = tmp_path / "photos"
        self.dossier.mkdir()
        for nom in VECTEURS:
            motif(nom).save(self.dossier / nom)
        self.requetes, self.reponses = [], ["oui"]
        monkeypatch.setattr(comparer, "executer", self.executer)
        monkeypatch.setattr(comparer, "_terminal", lambda: True)
        monkeypatch.setattr("builtins.input", lambda question: self.reponses.pop(0))
        self.tentatives_reseau = interdire_reseau(monkeypatch)

    def executer(self, requete, **options):
        self.requetes.append(requete)
        contenu = (Path(requete["racines"][0]) / requete["photo"]).read_bytes()
        vecteurs = VECTEURS.get(requete["photo"], VECTEURS["a.png"])
        return {"empreinte": hashlib.sha256(contenu).hexdigest(), "espace": asdict(ESPACE), "cadres": [],
                "visages": [{"region": {"x": 10.4 + 50 * rang, "y": 10.0, "largeur": 30.0, "hauteur": 30.0,
                                        "reperes": [0.0] * 10, "confiance": 0.9}, "vecteur": list(vecteur)}
                            for rang, vecteur in enumerate(vecteurs)]}

    def lancer(self, *noms, options=()):
        comparer.main([*(str(self.dossier / nom) for nom in noms), "--detection", "yunet", "--reconnaissance",
                       "sface", *options])

    def fichiers(self):
        return sorted(chemin.name for chemin in self.dossier.parent.rglob("*") if chemin.is_file())


@pytest.fixture
def scene(tmp_path, monkeypatch):
    return Scene(tmp_path, monkeypatch)


def test_scores_bruts_affiches_sans_verdict_ni_ecriture(scene, capsys):
    avant = scene.fichiers()
    scene.lancer("a.png", "b.png", "groupe.png")
    sortie = capsys.readouterr().out
    scores = [ligne.strip() for ligne in sortie.splitlines() if " – " in ligne]
    assert scores == ["1.1 – 2.1 : 0,80", "2.1 – 3.1 : 0,60", "1.1 – 3.1 : 0,00", "2.1 – 3.2 : -0,80",
                      "1.1 – 3.2 : -1,00"]
    assert "3. groupe.png : 2 visage(s) détecté(s)" in sortie and "3.2 : 60,10,30,30" in sortie
    assert "non étalonnés" in sortie and "pas une probabilité d'identité" in sortie and "écart d'âge" in sortie
    assert "Rien n'a été enregistré" in sortie
    assert "même personne" not in sortie and "seuil de" not in sortie
    assert scene.fichiers() == avant
    assert scene.tentatives_reseau == []
    assert [r["photo"] for r in scene.requetes] == ["a.png", "b.png", "groupe.png"]
    assert all(r["cadres"] == [] and r["masques"] == [] and r["racines"] == [str(scene.dossier)]
               for r in scene.requetes)


def test_paires_d_une_meme_photographie_sur_option(scene, capsys):
    scene.lancer("a.png", "groupe.png", options=["--meme-photo"])
    assert "2.1 – 2.2 : 0,00" in capsys.readouterr().out


def test_copie_reenregistree_signalee(scene, capsys):
    Image.open(scene.dossier / "a.png").resize((240, 180)).save(scene.dossier / "copie.jpg", quality=85)
    scene.lancer("a.png", "copie.jpg", "b.png")
    sortie = capsys.readouterr().out
    assert "Les photographies 1 et 2 semblent être deux copies d'une même image" in sortie
    assert "1.1 – 2.1 : 1,00 *" in sortie and "1.1 – 3.1 : 0,80\n" in sortie


def test_photographie_sans_visage(scene, capsys):
    scene.lancer("vide.png", "a.png")
    sortie = capsys.readouterr().out
    assert "1. vide.png : 0 visage(s) détecté(s)" in sortie and "Aucune paire de visages à comparer." in sortie


def test_refus_hors_terminal_avant_tout_calcul(scene, monkeypatch):
    monkeypatch.setattr(comparer, "_terminal", lambda: False)
    with pytest.raises(SystemExit, match="Terminal interactif requis"):
        scene.lancer("a.png", "b.png")
    assert scene.requetes == [] and scene.reponses == ["oui"]


def test_refus_sans_confirmation_des_droits(scene):
    scene.reponses = ["non"]
    with pytest.raises(SystemExit, match="Comparaison annulée"):
        scene.lancer("a.png", "b.png")
    assert scene.requetes == []


@pytest.mark.parametrize("noms", [("a.png",), ("a.png", "a.png"), tuple(f"{n}.png" for n in range(13))])
def test_nombre_de_photographies_borne(scene, noms):
    with pytest.raises(SystemExit, match="de 2 à 12 photographies distinctes"):
        scene.lancer(*noms)
    assert scene.requetes == []


@pytest.mark.parametrize("incident", ["absente", "alteree", "modifiee", "moteur"])
def test_echec_sans_score_ni_vecteur(scene, capsys, monkeypatch, incident):
    if incident == "absente":
        (scene.dossier / "b.png").unlink()
    elif incident == "alteree":
        (scene.dossier / "b.png").write_bytes(b"ceci n'est pas une image")
    elif incident == "modifiee":
        normal = scene.executer
        monkeypatch.setattr(comparer, "executer", lambda requete: {**normal(requete), "empreinte": "0" * 64})
    else:
        def echec(requete):
            raise RuntimeError("Le calcul local isolé a échoué ou l'isolation est indisponible")
        monkeypatch.setattr(comparer, "executer", echec)
    with pytest.raises(SystemExit, match="Photographie n° ") as erreur:
        scene.lancer("a.png", "b.png")
    affiche = capsys.readouterr()
    assert " – " not in affiche.out + affiche.err + str(erreur.value)


def test_signature_visuelle_rapproche_les_copies_pas_les_images_distinctes():
    image = motif("x")
    assert quasi_doublon(signature_visuelle(image), signature_visuelle(image.resize((300, 225))))
    assert not quasi_doublon(signature_visuelle(image), signature_visuelle(motif("y")))
    assert signature_visuelle(image) < 2 ** 256


def test_point_d_entree_declare():
    projet = tomllib.loads((Path(comparer.__file__).parents[2] / "pyproject.toml").read_text())
    assert projet["project"]["scripts"]["genealogiste-visages-comparer"] == "genealogiste_mcp.visages_comparer:main"
