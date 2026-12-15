"""Services locaux de revue, sans appel au serveur MCP ni écriture de l'arbre."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from .models import Tree
from .privacy import _refute, _years, birth_bounds, is_living
from .tree.ops import _obje_conserve
from .visages import (
    Candidat,
    Photo,
    Vecteur,
    comparer_galerie,
    contexte_chronologique,
    identifiant_zone,
    retenir_candidat,
)
from .visages_registre import Decision, Registre


@dataclass(frozen=True)
class Portrait:
    zone: str
    empreinte_photo: str
    personne: str
    vecteur: Vecteur


@dataclass(frozen=True)
class Resultat:
    candidats: tuple[Candidat, ...]
    suggestion: Candidat | None


def contexte_personne(tree: Tree, personne: str, prise_de_vue: tuple[int, int] | None) -> list[str]:
    """Signale séparément les contradictions chronologiques documentées."""
    individu = tree.personnes.get(personne)
    if individu is None:
        raise ValueError("Personne inconnue")
    naissance, _ = birth_bounds(tree, individu)
    deces_connus = [date for e in individu.events("DEAT") if not _refute(e) and (date := _years(e.date))]
    deces = (min(d[0] for d in deces_connus), max(d[1] for d in deces_connus)) if deces_connus else None
    return contexte_chronologique(prise_de_vue, naissance, deces)


def verifier_selection(tree: Tree, media: str, personnes: list[str], *, droits_confirmes: bool,
                        justification_inconnus: str) -> None:
    """Applique une première vérification sur un arbre déjà chargé localement.

    Les autres personnes sur le cliché peuvent rester inconnues, leur présence
    nécessite une justification explicite. L'appelant doit vérifier les droits et
    examiner l'image avant le calcul, y compris les personnes en arrière-plan.
    """
    if droits_confirmes is not True or not justification_inconnus.strip():
        raise ValueError("Droits et périmètre des personnes inconnues requis")
    objet = tree.medias.get(media)
    if objet is None or objet.prive:
        raise ValueError("Média inconnu ou privé")
    def lie(objet):
        return media in objet.medias or _obje_conserve(objet, media)

    lies = {p.id for p in tree.personnes.values() if lie(p) or any(lie(e) for e in p.evenements)}
    for famille in tree.familles.values():
        if lie(famille) or any(lie(e) for e in famille.evenements):
            lies.update(pid for pid in (famille.epoux, famille.epouse) if pid)
            lies.update(enfant.enfant for enfant in famille.enfants if enfant.enfant)
    for pid in set(personnes) | lies:
        personne = tree.personnes.get(pid)
        if personne is None or personne.prive or is_living(tree, personne)["vivant"]:
            raise ValueError("Personne inconnue, privée ou présumée vivante")


def comparer_zone(registre: Registre, zone: str, empreinte_photo: str, vecteur: Vecteur,
                  portraits: list[Portrait], *, seuil: float, marge: float) -> Resultat:
    """Compare uniquement aux portraits dont la décision humaine reste acceptée.

    Les rejets actifs sur la zone examinée restent exclus après réindexation.
    Les scores restent des similarités et la suggestion demeure révocable.
    """
    historique = registre.historique()
    dernier = {(d.zone, d.empreinte_photo, d.personne): d.choix for d in historique}
    rejetees = {personne for (z, photo, personne), choix in dernier.items()
                if (z, photo) == (zone, empreinte_photo) and choix == "rejete"}
    galerie: dict[str, list[Vecteur]] = {}
    vus = set()
    for portrait in portraits:
        cle = (portrait.zone, portrait.empreinte_photo, portrait.personne)
        if cle in vus:
            continue
        vus.add(cle)
        if (portrait.empreinte_photo == empreinte_photo
                or portrait.personne in rejetees or dernier.get(cle) != "accepte"):
            continue
        galerie.setdefault(portrait.personne, []).append(portrait.vecteur)
    candidats = comparer_galerie(vecteur, galerie)
    return Resultat(tuple(candidats), retenir_candidat(candidats, seuil, marge))


def enregistrer_decision(registre: Registre, photo: Photo, cadre: tuple[int, int, int, int],
                          personne: str, choix: str, auteur: str, justification: str, *,
                          references: tuple[str, ...] = (), moteur: str = "", score: float | None = None,
                          media: str = "", parametres: str = "", ancienne_zone: str = "") -> str:
    """Enregistre une décision individuelle explicite, sans modifier l'arbre."""
    x, y, largeur, hauteur = cadre
    zone = identifiant_zone(photo.empreinte, cadre)
    if x + largeur > photo.image.width or y + hauteur > photo.image.height:
        raise ValueError("Cadre hors de la photographie")
    decision = Decision(zone, photo.empreinte, personne, choix, auteur, justification,
                        datetime.now(UTC).isoformat(), cadre, references, moteur, score, media, parametres)
    if ancienne_zone and ancienne_zone != zone:
        registre.corriger_zone(ancienne_zone, decision)
    else:
        registre.ajouter(decision)
    return zone
