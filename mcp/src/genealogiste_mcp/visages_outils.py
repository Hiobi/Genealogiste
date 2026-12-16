"""Reconnaissance de visages à la demande d'un assistant : comparaison de photographies et suggestion de candidats.

Les deux fonctions servent les outils MCP ``visages_comparer`` et ``visages_suggerer``. Le calcul reste dans le
processus isolé sans réseau et rien n'est écrit : ni vecteur, ni score, ni décision. La réponse part en revanche
vers l'assistant, donc vers le fournisseur du modèle de langage : similarités, cadres et références des fichiers,
jamais un vecteur ni une image. Chaque appel demande l'accord de l'utilisateur (classe « écriture » du catalogue).

Indexer une photographie, enregistrer une décision d'identité et rattacher une photographie à l'arbre restent des
gestes du relecteur, par les lanceurs en ligne de commande.
"""

from __future__ import annotations

import math
from itertools import combinations
from pathlib import Path

from .config import Config
from .models import Tree
from .visages import Espace, Vecteur, charger_photo, identifiant_zone, quasi_doublon, similarite_cosinus
from .visages_banc import MODELES
from .visages_comparer import PHOTOS_MAX, calculer
from .visages_processus import executer

CANDIDATS_MAX = 20
AVERTISSEMENTS = (
    "Scores bruts, non étalonnés : aucune mesure n'existe sur des photographies réelles et aucun seuil n'est "
    "validé, pas même ceux publiés avec les modèles.",
    "Une similarité n'est pas une probabilité d'identité. Elle baisse avec l'écart d'âge, la pose et la qualité "
    "du tirage, et monte entre personnes apparentées.",
    "Ne jamais conclure à une identité sur un score : c'est un indice à recouper (légende, dos du tirage, date, "
    "lieu, témoignage). La décision revient à l'utilisateur.",
    "Rien n'a été enregistré : ni vecteur, ni score, ni décision.",
)
INSTALLATION = ("Reconnaissance non configurée : indiquer GENEALOGISTE_VISAGES_DETECTION et "
                "GENEALOGISTE_VISAGES_RECONNAISSANCE (fichiers de modèles du manifeste, à fournir), et installer "
                "l'option du moteur dans l'environnement du serveur. Voir docs/visages-experimental.md.")


def _moteur(config: Config) -> tuple[str, Path, Path]:
    if config.visages_moteur not in MODELES:
        raise ValueError(f"Moteur inconnu : {config.visages_moteur} (attendu : {', '.join(sorted(MODELES))})")
    if config.visages_detection is None or config.visages_reconnaissance is None:
        raise ValueError(INSTALLATION)
    return config.visages_moteur, config.visages_detection, config.visages_reconnaissance


def _droits(droits_confirmes: bool) -> None:
    if droits_confirmes is not True:
        raise ValueError("Droits non confirmés : demander à l'utilisateur s'il a les droits sur toutes les "
                         "personnes de ces photographies, vivants compris, puis rappeler avec "
                         "droits_confirmes=true. Ne pas le confirmer à sa place.")


def _references(config: Config, photos: list[str]) -> list[str]:
    """Références de fichiers existants sous les racines de médias, distinctes."""
    chemins = []
    for reference in photos:
        if not isinstance(reference, str) or not reference.strip() or "://" in reference:
            raise ValueError("Chaque photographie est un fichier local des répertoires de médias")
        chemin = config.media_local(reference)
        if not chemin.is_file():
            raise ValueError(f"Photographie introuvable : {reference}")
        chemins.append(chemin.resolve())
    if len(set(chemins)) != len(chemins):
        raise ValueError("Photographies en double dans la demande")
    return list(photos)


def comparer(config: Config, photos: list[str], *, droits_confirmes: bool, meme_photo: bool = False) -> dict:
    """Similarités cosinus brutes entre les visages de 2 à 12 photographies locales. Lève ValueError."""
    _droits(droits_confirmes)
    if not isinstance(photos, list) or not 2 <= len(photos) <= PHOTOS_MAX:
        raise ValueError(f"Indiquer de 2 à {PHOTOS_MAX} photographies distinctes")
    moteur, detection, reconnaissance = _moteur(config)
    references = _references(config, photos)
    racines = list(config.media_racines)
    visages, signatures, espace = calculer([(racines, reference) for reference in references], moteur=moteur,
                                           detection=detection, reconnaissance=reconnaissance)
    copies = [(a, b) for a, b in combinations(range(1, len(references) + 1), 2)
              if quasi_doublon(signatures[a - 1], signatures[b - 1])]
    paires = [(similarite_cosinus(a.vecteur, b.vecteur), a, b) for a, b in combinations(visages, 2)
              if meme_photo or a.photo != b.photo]
    paires.sort(key=lambda paire: (-paire[0], paire[1].photo, paire[1].rang, paire[2].photo, paire[2].rang))
    avertissements = list(AVERTISSEMENTS)
    if copies:
        avertissements.insert(0, "Certaines photographies semblent être des copies d'une même image (« copies ») : "
                                 "leurs scores ne renseignent pas sur la ressemblance de deux prises de vue.")
    return {
        "moteur": espace.moteur if espace else moteur,
        "photos": [{"numero": numero, "fichier": reference,
                    "visages": sum(visage.photo == numero for visage in visages)}
                   for numero, reference in enumerate(references, 1)],
        "visages": [{"visage": f"{v.photo}.{v.rang}", "cadre": list(v.cadre)} for v in visages],
        "copies": [list(paire) for paire in copies],
        "paires": [{"a": f"{a.photo}.{a.rang}", "b": f"{b.photo}.{b.rang}", "similarite": round(score, 3),
                    "copies": (a.photo, b.photo) in copies} for score, a, b in paires],
        "avertissements": avertissements,
    }


def _galerie(config: Config, tree: Tree, registre, index, espace: Espace, empreinte: str) -> list:
    """Portraits dont l'identité acceptée par le relecteur est toujours en vigueur, hors vivants et privés."""
    from .visages_revue import Portrait, verifier_selection

    portraits = []
    for decision in registre.historique():
        if not decision.media or not decision.cadre or decision.choix != "accepte":
            continue
        if registre.choix_actuel(decision.zone, decision.empreinte_photo, decision.personne) != decision:
            continue
        if decision.media not in tree.medias or decision.empreinte_photo == empreinte:
            continue
        try:
            verifier_selection(tree, decision.media, [decision.personne], droits_confirmes=True,
                               justification_inconnus="galerie de référence")
            original = charger_photo(list(config.media_racines), tree.medias[decision.media].fichier)
        except (OSError, ValueError):
            continue
        if original.empreinte != decision.empreinte_photo:
            continue
        vecteur = index.lire(decision.zone, espace)
        if vecteur is not None:
            portraits.append(Portrait(decision.zone, original.empreinte, decision.personne, vecteur))
    return portraits


def suggerer(config: Config, tree: Tree | None, photo: str, *, droits_confirmes: bool, limite: int = 5) -> dict:
    """Candidats de la galerie validée pour chaque visage d'une photographie locale. Lève ValueError."""
    _droits(droits_confirmes)
    if not isinstance(limite, int) or isinstance(limite, bool) or not 1 <= limite <= CANDIDATS_MAX:
        raise ValueError(f"limite : de 1 à {CANDIDATS_MAX}")
    if config.backend != "fichier" or tree is None:
        raise ValueError("Suggestion disponible avec le backend fichier seulement ; avec Gramps Web, utiliser le "
                         "lanceur genealogiste-visages")
    moteur, detection, reconnaissance = _moteur(config)
    if config.visages_registre is None or config.visages_cle is None:
        raise ValueError("Galerie non configurée : indiquer GENEALOGISTE_VISAGES_REGISTRE et "
                         "GENEALOGISTE_VISAGES_CLE (registre et clé créés par le lanceur genealogiste-visages)")
    (reference,) = _references(config, [photo])
    from .visages_cli import identifiant_stockage, lire_cle, verifier_emplacement
    from .visages_index import IndexVisages
    from .visages_registre import Registre
    from .visages_revue import comparer_zone

    verifier_emplacement(config, config.visages_registre, config.visages_cle)
    identifiant = identifiant_stockage(config)
    if not all((config.visages_registre / f"{identifiant}.{suffixe}").is_file() for suffixe in ("fernet", "sqlite")):
        raise ValueError("Aucune galerie pour cet arbre : identifier d'abord des portraits avec le lanceur "
                         "genealogiste-visages")
    try:
        cle = lire_cle(config.visages_cle)
    except ImportError:
        raise ValueError(INSTALLATION) from None
    except OSError:
        raise ValueError("Clé du registre illisible") from None
    registre = Registre(config.visages_registre, identifiant, cle)
    index = IndexVisages(config.visages_registre, identifiant, cle)
    sha_detection, sha_reconnaissance = MODELES[moteur]
    racines = list(config.media_racines)
    original = charger_photo(racines, reference)
    try:
        reponse = executer({"operation": "analyser", "racines": list(map(str, racines)), "photo": reference,
                            "detection": str(detection), "sha_detection": sha_detection,
                            "reconnaissance": str(reconnaissance), "sha_reconnaissance": sha_reconnaissance,
                            "moteur": moteur, "masques": [], "cadres": []})
    except (RuntimeError, OSError) as erreur:
        raise ValueError(str(erreur)) from None
    try:
        if reponse["empreinte"] != original.empreinte:
            raise ValueError
        espace = Espace(**reponse["espace"])
        zones = []
        for visage in reponse["visages"]:
            region = visage["region"]
            x, y = math.floor(region["x"]), math.floor(region["y"])
            droite, bas = math.ceil(region["x"] + region["largeur"]), math.ceil(region["y"] + region["hauteur"])
            if x < 0 or y < 0 or droite > original.image.width or bas > original.image.height:
                raise ValueError
            zones.append(((x, y, droite - x, bas - y), Vecteur(espace, tuple(map(float, visage["vecteur"])))))
    except (KeyError, TypeError, ValueError):
        raise ValueError("Fichier modifié pendant l'analyse ou réponse invalide du moteur") from None
    portraits = _galerie(config, tree, registre, index, espace, original.empreinte)
    nombre = {personne: sum(p.personne == personne for p in portraits) for personne in {p.personne for p in portraits}}
    visages = []
    for rang, (cadre, vecteur) in enumerate(zones, 1):
        candidats = comparer_zone(registre, identifiant_zone(original.empreinte, cadre), original.empreinte, vecteur,
                                  portraits, seuil=1.0, marge=2.0).candidats
        visages.append({"visage": rang, "cadre": list(cadre),
                        "candidats": [{"personne": c.personne, "similarite": round(c.score, 3),
                                       "portraits": nombre[c.personne]} for c in candidats[:limite]]})
    avertissements = list(AVERTISSEMENTS)
    avertissements.insert(2, "La galerie ne contient que les personnes déjà identifiées par le relecteur, hors "
                             "vivants et privés : la personne cherchée peut ne pas y figurer, et le premier "
                             "candidat n'est alors que le moins éloigné.")
    if not portraits:
        avertissements.insert(0, "Galerie vide pour ce moteur : aucun portrait identifié et indexé à comparer.")
    return {"moteur": espace.moteur, "fichier": reference, "visages": visages,
            "galerie": {"personnes": len(nombre), "portraits": len(portraits)}, "avertissements": avertissements}
