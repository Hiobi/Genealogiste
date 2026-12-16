"""Comparaison exploratoire de quelques photographies, sans registre, sans index et sans arbre.

Fait calculer les vecteurs par le processus isolé sans réseau, affiche les similarités brutes dans le
terminal et s'arrête. Rien n'est écrit : ni vecteur, ni score, ni décision. Aucun seuil n'est appliqué et
aucun verdict d'identité n'est rendu, puisque aucun moteur n'a été étalonné sur des photographies réelles.
Ce lanceur n'affiche les scores que dans un terminal interactif : ils restent ainsi sur le poste. L'outil MCP
``visages_comparer`` (visages_outils) fait le même calcul à la demande d'un assistant, après accord, et lui
transmet alors les scores.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from .visages import Espace, Vecteur, charger_photo, quasi_doublon, signature_visuelle, similarite_cosinus
from .visages_banc import MODELES
from .visages_processus import executer

PHOTOS_MAX = 12


@dataclass(frozen=True)
class Visage:
    photo: int
    rang: int
    cadre: tuple[int, int, int, int]
    vecteur: Vecteur


def _terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def calculer(entrees: list[tuple[list[Path], str]], *, moteur: str, detection: Path,
             reconnaissance: Path) -> tuple[list[Visage], list[int], Espace | None]:
    """Vecteurs en mémoire de chaque visage détecté et signature visuelle de chaque photographie.

    ``entrees`` : pour chaque photographie, les racines où la chercher et sa référence. Lève ValueError."""
    sha_detection, sha_reconnaissance = MODELES[moteur]
    visages: list[Visage] = []
    signatures: list[int] = []
    espace: Espace | None = None
    for numero, (racines, reference) in enumerate(entrees, 1):
        try:
            photo = charger_photo(list(racines), reference)
            reponse = executer({
                "operation": "analyser", "racines": list(map(str, racines)), "photo": reference,
                "detection": str(detection), "sha_detection": sha_detection,
                "reconnaissance": str(reconnaissance), "sha_reconnaissance": sha_reconnaissance,
                "moteur": moteur, "masques": [], "cadres": []})
        except (RuntimeError, ValueError, OSError) as erreur:
            raise ValueError(f"Photographie n° {numero} : {erreur}") from None
        try:
            if reponse["empreinte"] != photo.empreinte:
                raise ValueError
            courant = Espace(**reponse["espace"])
            if espace is not None and courant != espace:
                raise ValueError
            espace = courant
            for rang, visage in enumerate(reponse["visages"], 1):
                region = visage["region"]
                cadre = tuple(round(float(region[cle])) for cle in ("x", "y", "largeur", "hauteur"))
                visages.append(Visage(numero, rang, cadre, Vecteur(espace, tuple(map(float, visage["vecteur"])))))
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"Photographie n° {numero} : fichier modifié pendant l'analyse ou réponse invalide "
                             "du moteur") from None
        signatures.append(signature_visuelle(photo.image))
    return visages, signatures, espace


def analyser(chemins: list[Path], *, moteur: str, detection: Path,
             reconnaissance: Path) -> tuple[list[Visage], list[int], Espace | None]:
    """Comme ``calculer``, pour des chemins de la ligne de commande ; une erreur arrête le programme."""
    try:
        return calculer([([chemin.parent], chemin.name) for chemin in chemins], moteur=moteur,
                        detection=detection, reconnaissance=reconnaissance)
    except ValueError as erreur:
        raise SystemExit(str(erreur)) from None


def rapport(chemins: list[Path], visages: list[Visage], signatures: list[int], espace: Espace | None, *,
            meme_photo: bool) -> list[str]:
    """Lignes affichées : photographies, visages, similarités décroissantes, mises en garde."""
    lignes = ["Photographies, dans l'ordre de la commande :"]
    for numero, chemin in enumerate(chemins, 1):
        nombre = sum(visage.photo == numero for visage in visages)
        lignes.append(f"  {numero}. {chemin.name} : {nombre} visage(s) détecté(s)")
    copies = {(a, b) for a, b in combinations(range(1, len(chemins) + 1), 2)
              if quasi_doublon(signatures[a - 1], signatures[b - 1])}
    for a, b in sorted(copies):
        lignes.append(f"  Les photographies {a} et {b} semblent être deux copies d'une même image : leurs scores, "
                      "marqués *, ne renseignent pas sur la ressemblance de deux prises de vue.")
    if visages:
        lignes.append("Visages (photographie.visage, cadre x,y,largeur,hauteur après orientation) :")
        lignes += [f"  {v.photo}.{v.rang} : {','.join(map(str, v.cadre))}" for v in visages]
    paires = [(similarite_cosinus(a.vecteur, b.vecteur), a, b) for a, b in combinations(visages, 2)
              if meme_photo or a.photo != b.photo]
    if paires:
        lignes.append(f"Similarité cosinus, moteur {espace.moteur}, de la plus forte à la plus faible :")
        for score, a, b in sorted(paires, key=lambda paire: (-paire[0], paire[1].photo, paire[1].rang,
                                                             paire[2].photo, paire[2].rang)):
            marque = " *" if (a.photo, b.photo) in copies else ""
            valeur = f"{score:.2f}".replace(".", ",")
            lignes.append(f"  {a.photo}.{a.rang} – {b.photo}.{b.rang} : {valeur}{marque}")
    else:
        lignes.append("Aucune paire de visages à comparer.")
    lignes += [
        "Scores bruts, non étalonnés : aucune mesure n'existe sur des photographies réelles et aucun seuil "
        "n'est validé.",
        "Une similarité n'est pas une probabilité d'identité. Elle baisse avec l'écart d'âge, la pose et la "
        "qualité du tirage, et monte entre personnes apparentées.",
        "Rien n'a été enregistré : ni vecteur, ni score, ni décision.",
    ]
    return lignes


def main(argv: list[str] | None = None) -> None:
    analyseur = argparse.ArgumentParser(
        prog="genealogiste-visages-comparer",
        description="Affiche les similarités brutes entre les visages de quelques photographies locales, "
                    "sans rien enregistrer.")
    analyseur.add_argument("photos", nargs="+", type=Path, help=f"de 2 à {PHOTOS_MAX} photographies locales")
    analyseur.add_argument("--moteur", choices=sorted(MODELES), default="opencv")
    analyseur.add_argument("--detection", type=Path, required=True, help="modèle de détection ou de repères (local)")
    analyseur.add_argument("--reconnaissance", type=Path, required=True, help="modèle de reconnaissance (local)")
    analyseur.add_argument("--meme-photo", action="store_true",
                           help="comparer aussi les visages d'une même photographie")
    arguments = analyseur.parse_args(argv)
    chemins = [chemin.absolute() for chemin in arguments.photos]
    if not 2 <= len(chemins) <= PHOTOS_MAX or len(set(chemins)) != len(chemins):
        raise SystemExit(f"Indiquer de 2 à {PHOTOS_MAX} photographies distinctes.")
    if not _terminal():
        raise SystemExit("Terminal interactif requis : les scores ne sont affichés qu'à l'écran, jamais "
                         "redirigés ni transmis à un programme.")
    if input("Confirmez-vous les droits sur toutes les personnes de ces photographies, vivants compris ? "
             "[oui/non] ").strip().lower() != "oui":
        raise SystemExit("Comparaison annulée.")
    visages, signatures, espace = analyser(chemins, moteur=arguments.moteur, detection=arguments.detection,
                                           reconnaissance=arguments.reconnaissance)
    print("\n".join(rapport(chemins, visages, signatures, espace, meme_photo=arguments.meme_photo)))


if __name__ == "__main__":
    main()
