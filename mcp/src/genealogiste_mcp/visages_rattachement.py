"""Préparation de rattachements GEDCOM après revue individuelle."""

from __future__ import annotations

import hashlib

from .config import Config
from .gedcom.mapping import read_gedcom
from .tree.proposals import Proposals
from .visages import charger_photo
from .visages_git import TreeStoreSansReseau
from .visages_registre import Registre
from .visages_revue import verifier_selection


def proposer_rattachement(config: Config, backend: Proposals, registre: Registre, media: str,
                           identifications: list[tuple[str, str]], *, droits_confirmes: bool,
                           justification_inconnus: str, justification: str) -> dict:
    """Prépare un diff pour des zones acceptées, sans appliquer la modification.

    Le jeton ordinaire reste protégé même s'il est appliqué par arbre_appliquer.
    L'accord sur le diff est distinct de la revue des visages.
    """
    if (config.backend != "fichier" or not isinstance(backend.store, TreeStoreSansReseau)
            or backend.store.dir.resolve() != config.data_dir.resolve() or backend.store.remote):
        raise ValueError("Un backend fichier local correspondant est requis")
    if not identifications or not justification.strip():
        raise ValueError("Identifications et justification requises")
    if len(set(identifications)) != len(identifications) or len({z for z, _ in identifications}) != len(identifications):
        raise ValueError("Zones dupliquées")
    avant = backend.store.text()
    arbre = read_gedcom(avant)[0]
    personnes = sorted({personne for _, personne in identifications})
    verifier_selection(arbre, media, personnes, droits_confirmes=droits_confirmes,
                        justification_inconnus=justification_inconnus)
    photo = charger_photo(list(config.media_racines), arbre.medias[media].fichier)
    chemin_photo = config.media_local(arbre.medias[media].fichier)
    decisions, chemin_registre, empreinte_registre = registre.instantane()
    dernier = {(d.zone, d.personne): d for d in decisions if d.empreinte_photo == photo.empreinte}
    for zone, personne in identifications:
        decision = dernier.get((zone, personne))
        if decision is None or decision.choix != "accepte" or decision.media != media:
            raise ValueError("Une identification n'est pas acceptée pour cette photographie")
    garde = {"photo": str(chemin_photo), "photo_sha256": photo.empreinte,
             "registre": str(chemin_registre), "registre_sha256": empreinte_registre,
             "reference_media": arbre.medias[media].fichier, "racines": list(map(str, config.media_racines)),
             "media": media, "identifications": identifications}
    resultat = backend.propose([{"op": "modifier_media", "id": media, "lier_a": personnes}],
                               "Rattacher une photographie", justification, garde_visage=garde)
    resultat.setdefault("avertissements", []).append(
        "L'application locale crée un commit Git. Les notes ne sont pas régénérées automatiquement par ce parcours.")
    jeton = resultat["jeton"]
    record = backend.tokens.peek(jeton)
    if record["empreinte_base"] != hashlib.sha256(avant.encode()).hexdigest():
        backend.tokens.cancel(jeton)
        raise ValueError("L'arbre a changé pendant la préparation")
    return resultat


def appliquer_rattachement(config: Config, backend: Proposals, registre: Registre, jeton: str, *, accord: bool) -> dict:
    """Applique après accord sur le diff puis rattache le commit au registre."""
    if accord is not True:
        raise ValueError("Accord explicite sur le diff requis")
    if config.ecriture == "interdite":
        raise ValueError("Rattachement refusé par GENEALOGISTE_ECRITURE=interdite")
    record = backend.tokens.peek(jeton)
    garde = record.get("garde_visage")
    if not garde or str(registre._fichier.resolve()) != garde.get("registre"):
        raise ValueError("Ce jeton ne correspond pas à ce registre de visages")
    resultat = backend.apply(jeton)
    try:
        registre.noter_commit([tuple(pair) for pair in garde["identifications"]],
                              garde["photo_sha256"], garde["media"], resultat["commit"])
    except Exception as exc:  # noqa: BLE001 - le commit existe déjà, signaler tout échec du registre
        resultat["provenance_erreur"] = f"Commit créé, mais registre non mis à jour ({type(exc).__name__})"
    return resultat
