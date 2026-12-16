"""Parcours expérimental local de marquage et comparaison sans écriture de l'arbre."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from .config import Config
from .models import Tree
from .visages import (
    Espace,
    Photo,
    Vecteur,
    charger_photo,
    identifiant_zone,
    masquer_photo,
    regrouper,
    verifier_cadre,
)
from .visages_index import IndexVisages
from .visages_interface import PortraitAComparer, revoir, revoir_groupe
from .visages_processus import executer
from .visages_registre import Registre
from .visages_revue import (
    Portrait,
    comparer_zone,
    contexte_personne,
    enregistrer_decision,
    verifier_selection,
)


@dataclass(frozen=True)
class ZoneDetectee:
    identifiant: str
    cadre: tuple[int, int, int, int]
    confiance_detection: float | None
    vecteur: Vecteur | None  # None : cadre tracé à la main que le moteur n'a pas pu aligner
    masques: tuple[tuple[int, int, int, int], ...] = ()
    manuelle: bool = False


def analyser_media(config: Config, tree: Tree, index: IndexVisages, media: str,
                   personnes: list[str], *, droits_confirmes: bool, justification_inconnus: str,
                   detection: Path, sha_detection: str, reconnaissance: Path,
                   sha_reconnaissance: str, moteur: str = "opencv",
                   masques: list[tuple[int, int, int, int]] | None = None,
                   cadres: list[tuple[int, int, int, int]] | None = None) -> tuple[Photo, list[ZoneDetectee]]:
    """Analyse un média explicitement sélectionné avec le backend fichier uniquement.

    Les résultats restent dans le processus local. L'appelant doit conduire la
    revue humaine et ne jamais renvoyer de vecteur au modèle de langage ; seuls les outils de
    visages_outils lui transmettent des classements, après accord de l'utilisateur.
    ``cadres`` ajoute des régions tracées par le relecteur (visage manqué, cadre corrigé) : elles suivent les
    régions détectées, avec un vecteur du même espace quand le moteur parvient à les aligner.
    """
    if config.backend != "fichier":
        raise ValueError("L'analyse locale exige le backend fichier")
    verifier_selection(tree, media, personnes, droits_confirmes=droits_confirmes,
                        justification_inconnus=justification_inconnus)
    reference = tree.medias[media].fichier
    photo = charger_photo(list(config.media_racines), reference)
    if masques:
        masquer_photo(photo, masques)
    cadres = list(dict.fromkeys(verifier_cadre(photo, tuple(cadre)) for cadre in cadres or []))
    resultat = executer({"operation": "analyser", "racines": list(map(str, config.media_racines)),
                         "photo": reference, "detection": str(detection), "sha_detection": sha_detection,
                         "reconnaissance": str(reconnaissance), "sha_reconnaissance": sha_reconnaissance,
                         "moteur": moteur, "masques": masques or [], "cadres": cadres})
    if resultat["empreinte"] != photo.empreinte:
        raise ValueError("La photographie a changé pendant l'analyse")
    espace = Espace(**resultat["espace"])
    zones = []
    for visage in resultat["visages"]:
        region = visage["region"]
        x, y = math.floor(region["x"]), math.floor(region["y"])
        droite = math.ceil(region["x"] + region["largeur"])
        bas = math.ceil(region["y"] + region["hauteur"])
        cadre = (x, y, droite - x, bas - y)
        if x < 0 or y < 0 or droite > photo.image.width or bas > photo.image.height:
            raise ValueError("Zone de visage hors de la photographie")
        zone = identifiant_zone(photo.empreinte, cadre)
        vecteur = Vecteur(espace, tuple(visage["vecteur"]))
        zones.append(ZoneDetectee(zone, cadre, region["confiance"], vecteur, tuple(masques or ())))
    traces = resultat.get("cadres", [])
    if [tuple(trace["cadre"]) for trace in traces] != cadres:
        raise ValueError("Réponse du calcul local incohérente avec les cadres demandés")
    connues = {zone.identifiant for zone in zones}
    for trace in traces:
        cadre = tuple(trace["cadre"])
        zone = identifiant_zone(photo.empreinte, cadre)
        if zone in connues:
            continue  # le détecteur a déjà produit exactement ce cadre
        connues.add(zone)
        vecteur = None if trace["vecteur"] is None else Vecteur(espace, tuple(trace["vecteur"]))
        zones.append(ZoneDetectee(zone, cadre, None, vecteur, tuple(masques or ()), True))
    # L'écriture n'a lieu qu'une fois toutes les zones validées.
    calcule = datetime.now(UTC).isoformat()
    index.enregistrer_lot({zone.identifiant: zone.vecteur for zone in zones if zone.vecteur is not None},
                          metadonnees={zone.identifiant: {"media": media, "photo": photo.empreinte,
                                                         "cadre": zone.cadre, "calcule": calcule}
                                       for zone in zones})
    return photo, zones


def zone_du_cadre(photo: Photo, zones: list[ZoneDetectee], cadre: tuple[int, int, int, int]) -> ZoneDetectee:
    """Retrouve, après une analyse demandée avec ce cadre, la zone qui lui correspond exactement."""
    identifiant = identifiant_zone(photo.empreinte, tuple(cadre))
    zone = next((z for z in zones if z.identifiant == identifiant), None)
    if zone is None:
        raise ValueError("Cadre absent du résultat de l'analyse")
    return zone


def regrouper_inconnus(config: Config, tree: Tree, registre: Registre, index: IndexVisages, espace: Espace,
                       *, droits_confirmes: bool, justification_inconnus: str,
                       seuil: float, minimum: int) -> tuple[list[list[str]], list[str]]:
    """Regroupe localement les zones sans identification active et toujours admissibles."""
    if config.backend != "fichier":
        raise ValueError("L'analyse locale exige le backend fichier")
    if droits_confirmes is not True or not justification_inconnus.strip():
        raise ValueError("Droits et périmètre des personnes inconnues requis")
    dernier = {}
    for decision in registre.historique():
        dernier[(decision.zone, decision.personne)] = decision.choix
    deja_identifiees = {zone for (zone, _), choix in dernier.items() if choix == "accepte"}
    vecteurs = {}
    photos = {}
    for zone, vecteur, meta in index.lister(espace):
        media, empreinte = meta.get("media"), meta.get("photo")
        if zone in deja_identifiees or media not in tree.medias:
            continue
        try:
            verifier_selection(tree, media, [], droits_confirmes=droits_confirmes,
                                justification_inconnus=justification_inconnus)
            photo = charger_photo(list(config.media_racines), tree.medias[media].fichier)
        except (OSError, ValueError):
            continue
        if photo.empreinte != empreinte:
            continue
        try:
            if identifiant_zone(empreinte, tuple(meta["cadre"])) != zone:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        vecteurs[zone] = vecteur
        photos[zone] = empreinte
    return regrouper(vecteurs, seuil=seuil, minimum=minimum,
                     exclusions=registre.exclusions(set(vecteurs)), photos=photos)


def revoir_groupes(config: Config, tree: Tree, registre: Registre, index: IndexVisages, espace: Espace,
                   *, droits_confirmes: bool, justification_inconnus: str, seuil: float, minimum: int) -> int:
    """Affiche les groupes et conserve les scissions choisies explicitement."""
    groupes, _ = regrouper_inconnus(config, tree, registre, index, espace, droits_confirmes=droits_confirmes,
                                    justification_inconnus=justification_inconnus, seuil=seuil, minimum=minimum)
    metas = {zone: meta for zone, _, meta in index.lister(espace)}
    exclusions = 0
    for groupe in groupes:
        apercus = []
        for zone in groupe:
            meta = metas[zone]
            media = tree.medias[meta["media"]]
            photo = charger_photo(list(config.media_racines), media.fichier)
            if photo.empreinte != meta["photo"]:
                raise ValueError("Une photographie a changé avant la revue du groupe")
            apercus.append((zone, photo, tuple(meta["cadre"])))
        for premiere, seconde in revoir_groupe(apercus):
            registre.exclure_rapprochement(premiere, seconde)
            exclusions += 1
    return exclusions


def revoir_zones(config: Config, tree: Tree, registre: Registre, index: IndexVisages, media: str,
                 photo: Photo, zones: list[ZoneDetectee], *, auteur: str, droits_confirmes: bool,
                 justification_inconnus: str, seuil: float, marge: float,
                 prise_de_vue: tuple[int, int] | None = None,
                 recalculer: Callable[[tuple[int, int, int, int]], ZoneDetectee] | None = None) -> int:
    """Présente les zones une à une et enregistre uniquement les choix explicites.

    ``recalculer`` relance le calcul local isolé sur un cadre corrigé par le relecteur et rend la zone obtenue :
    elle est présentée à son tour, avec ses candidats si un vecteur a pu être calculé. Sans cette fonction, un
    cadre corrigé n'admet qu'une identification manuelle.
    """
    if config.backend != "fichier" or not auteur.strip():
        raise ValueError("Backend fichier et auteur requis")
    verifier_selection(tree, media, [], droits_confirmes=droits_confirmes,
                        justification_inconnus=justification_inconnus)
    if charger_photo(list(config.media_racines), tree.medias[media].fichier).empreinte != photo.empreinte:
        raise ValueError("La photographie a changé avant la revue")
    total = 0
    for origine in zones:
        zone, refus = origine, ""
        while zone is not None:
            zone, enregistree, refus = _revoir_zone(
                config, tree, registre, index, media, photo, zone, origine, auteur=auteur,
                droits_confirmes=droits_confirmes, justification_inconnus=justification_inconnus, seuil=seuil,
                marge=marge, prise_de_vue=prise_de_vue, recalculer=recalculer, refus=refus)
            total += enregistree
    return total


def _revoir_zone(config: Config, tree: Tree, registre: Registre, index: IndexVisages, media: str, photo: Photo,
                 zone: ZoneDetectee, origine: ZoneDetectee, *, auteur: str, droits_confirmes: bool,
                 justification_inconnus: str, seuil: float, marge: float, prise_de_vue: tuple[int, int] | None,
                 recalculer: Callable | None, refus: str = "") -> tuple[ZoneDetectee | None, int, str]:
    """Une présentation de la fenêtre.

    Rend la zone à présenter ensuite (cadre recalculé, ou même zone après un refus du registre), le nombre de
    décisions enregistrées et le motif du refus à afficher. Un second refus d'affilée interrompt la revue.
    """
    if identifiant_zone(photo.empreinte, zone.cadre) != zone.identifiant:
        raise ValueError("Zone incompatible avec la photographie")
    portraits = []
    sources = {}
    for decision in registre.historique() if zone.vecteur is not None else ():
        if not decision.media or not decision.cadre:
            continue
        if registre.choix_actuel(decision.zone, decision.empreinte_photo, decision.personne) != decision:
            continue
        if decision.choix != "accepte" or decision.media not in tree.medias:
            continue
        if decision.empreinte_photo == photo.empreinte:
            continue
        try:
            verifier_selection(tree, decision.media, [decision.personne], droits_confirmes=droits_confirmes,
                                justification_inconnus=justification_inconnus)
            original = charger_photo(list(config.media_racines), tree.medias[decision.media].fichier)
        except (OSError, ValueError):
            continue
        if original.empreinte != decision.empreinte_photo:
            continue
        vecteur = index.lire(decision.zone, zone.vecteur.espace)
        if vecteur is None:
            continue
        portraits.append(Portrait(decision.zone, original.empreinte, decision.personne, vecteur))
        sources.setdefault(decision.personne, (original, decision))
    candidats_classes = ()
    if zone.vecteur is not None:
        candidats_classes = comparer_zone(registre, zone.identifiant, photo.empreinte, zone.vecteur, portraits,
                                          seuil=seuil, marge=marge).candidats
    candidats = [PortraitAComparer(c.personne, c.score, sources[c.personne][0],
                                   tuple(map(int, sources[c.personne][1].cadre)),
                                   tuple(contexte_personne(tree, c.personne, prise_de_vue)))
                 for c in candidats_classes]
    information = f"Décision refusée : {refus}. " if refus else ""
    if zone.vecteur is None:
        information += "Aucun vecteur n'a pu être calculé pour ce cadre : identification manuelle uniquement. "
    elif zone.manuelle:
        information += "Cadre tracé à la main, vecteur recalculé. "
    choix = revoir(photo, zone.cadre, candidats, seuil=seuil, marge=marge, recalcul=recalculer is not None,
                   information=information)
    if choix is None:
        return None, 0, ""
    if choix.decision == "recalculer":
        if recalculer is None or choix.cadre is None or choix.cadre == zone.cadre:
            raise ValueError("Recalcul indisponible pour ce cadre")
        if charger_photo(list(config.media_racines), tree.medias[media].fichier).empreinte != photo.empreinte:
            raise ValueError("La photographie a changé pendant la revue")
        nouvelle = recalculer(choix.cadre)
        if nouvelle.cadre != choix.cadre or identifiant_zone(photo.empreinte, nouvelle.cadre) != nouvelle.identifiant:
            raise ValueError("Zone recalculée incompatible avec le cadre demandé")
        return nouvelle, 0, ""
    if choix.cadre is not None and choix.cadre != zone.cadre and not choix.manuelle:
        raise ValueError("Un cadre corrigé exige une identification manuelle")
    verifier_selection(tree, media, [choix.personne], droits_confirmes=droits_confirmes,
                        justification_inconnus=justification_inconnus)
    if charger_photo(list(config.media_racines), tree.medias[media].fichier).empreinte != photo.empreinte:
        raise ValueError("La photographie a changé pendant la revue")
    candidat = next((c for c in candidats_classes if c.personne == choix.personne), None) if not choix.manuelle else None
    reference = tuple(dict.fromkeys(p.zone for p in portraits if p.personne == choix.personne
                                    and p.empreinte_photo != photo.empreinte)) if candidat else ()
    cadre_decision = choix.cadre if choix.cadre is not None else zone.cadre
    # Une identité acceptée sur un cadre corrigé révoque celles du cadre que le détecteur avait proposé.
    corrige = choix.decision == "accepte" and cadre_decision != origine.cadre
    try:
        enregistrer_decision(registre, photo, cadre_decision, choix.personne, choix.decision, auteur,
                              choix.justification, references=reference,
                              moteur=zone.vecteur.espace.empreinte_modele if candidat else "",
                              score=candidat.score if candidat else None, media=media,
                              parametres=json.dumps({"espace": asdict(zone.vecteur.espace), "seuil": seuil,
                                                     "marge": marge, "metrique": "moyenne_cosinus",
                                                     "masques": zone.masques}) if candidat else "",
                              ancienne_zone=origine.identifiant if corrige else "")
    except ValueError as exc:
        # Le registre refuse (autre identité sur la zone, personne déjà placée ailleurs sur le cliché) : le motif
        # est montré une fois au relecteur, qui peut choisir autrement ou fermer sans perdre les zones suivantes.
        if refus:
            raise
        return zone, 0, str(exc).rstrip(".") or "décision invalide"
    if corrige:
        index.supprimer(origine.identifiant)  # le vecteur du mauvais cadre ne doit plus alimenter groupes ni galerie
    return None, 1, ""
