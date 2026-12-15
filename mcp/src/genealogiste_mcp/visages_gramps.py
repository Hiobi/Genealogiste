"""Rattachement expérimental à un média Gramps Web, original relu sur le serveur ou envoyé après accord."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from urllib.parse import urlsplit

from .config import Config
from .gedcom.mapping import write_gedcom
from .gramps.backend import GrampsBackend
from .models import Tree
from .visages import charger_photo
from .visages_registre import Registre
from .visages_revue import verifier_selection


@dataclass(frozen=True)
class InstantaneGramps:
    arbre: Tree
    empreinte: str
    destination: str
    identifiant_arbre: str
    compte: str


def verifier_destination(config: Config) -> str:
    destination = urlsplit(config.gramps_url)
    if (destination.scheme not in {"http", "https"} or not destination.hostname or destination.username
            or destination.password or destination.query or destination.fragment):
        raise ValueError("Adresse Gramps Web invalide")
    return config.gramps_url.rstrip("/")


def _verifier_backend(config: Config, backend: GrampsBackend) -> None:
    if config.backend != "gramps" or not isinstance(backend, GrampsBackend):
        raise ValueError("Le backend Gramps Web configuré est requis")
    if backend.data_dir.resolve() != config.data_dir.resolve() or backend.tokens.dir.resolve() != config.proposals_dir.resolve():
        raise ValueError("Le répertoire Gramps Web ne correspond pas à la configuration")
    if config.ecriture == "interdite":
        raise ValueError("Rattachement refusé par GENEALOGISTE_ECRITURE=interdite")
    if (backend.mirror is not None or backend.notes_auto != "false" or backend.notes_liens
            or backend.taches or backend.prive_vivants != "off"):
        raise ValueError("Notes, tâches, protection et miroir automatiques doivent être désactivés")
    if backend.client.base != verifier_destination(config) + "/api" or backend.client._user != config.gramps_user:
        raise ValueError("Destination ou compte Gramps Web différent de la configuration")


def obtenir_instantane(config: Config, backend: GrampsBackend, *, destination_confirmee: str,
                       accord_lecture: bool) -> InstantaneGramps:
    """Lit la base après accord explicite sur la destination, sans envoyer de photographie."""
    _verifier_backend(config, backend)
    if accord_lecture is not True or destination_confirmee != config.gramps_url.rstrip("/"):
        raise ValueError("Accord explicite sur la destination Gramps Web requis")
    with backend.verrou, backend.client._verrou_jeton:
        _, arbre, _ = backend.etat(fresh=True)
        identifiant = backend.client.tree_id
    if not identifiant:
        raise ValueError("L'identifiant de l'arbre Gramps Web est absent")
    return InstantaneGramps(arbre, hashlib.sha256(write_gedcom(arbre).encode()).hexdigest(),
                            backend.client.base, identifiant, backend.client._user)


def etat_original_gramps(config: Config, backend: GrampsBackend, instantane: InstantaneGramps, media: str, *,
                         destination_confirmee: str) -> dict:
    """Relit le fichier du média sur le serveur et le compare à la photographie locale, sans rien envoyer.

    ``etat`` vaut « present » (contenu identique octet pour octet) ou « absent » (objet et somme enregistrés,
    fichier manquant). Toute autre situation lève une erreur : contenu différent, somme absente ou différente,
    média privé ou introuvable, présence non vérifiable."""
    _verifier_backend(config, backend)
    if destination_confirmee != config.gramps_url.rstrip("/") or instantane.destination != backend.client.base:
        raise ValueError("Destination Gramps Web non confirmée")
    if media not in instantane.arbre.medias:
        raise ValueError("Média inconnu")
    photo = charger_photo(list(config.media_racines), instantane.arbre.medias[media].fichier)
    chemin = config.media_local(instantane.arbre.medias[media].fichier)
    with backend.verrou, backend.client.arbre_verrouille(instantane.identifiant_arbre):
        db = backend.snapshot(fresh=True)
        objets = [m for m in db.all("Media").values() if m.get("gramps_id") == media]
        if len(objets) != 1 or objets[0].get("private"):
            raise ValueError("Le média Gramps Web doit exister et être non privé")
        if objets[0].get("checksum") != hashlib.md5(chemin.read_bytes()).hexdigest():
            raise ValueError("La somme enregistrée dans Gramps Web ne correspond pas à la photographie locale")
        etat = backend.etat_original(objets[0]["handle"], chemin, photo.empreinte)
    return {"etat": etat, "octets": chemin.stat().st_size, "empreinte": photo.empreinte}


def proposer_rattachement_gramps(config: Config, backend: GrampsBackend, instantane: InstantaneGramps,
                                  registre: Registre, media: str, identifications: list[tuple[str, str]], *,
                                  droits_confirmes: bool, justification_inconnus: str,
                                  justification: str, destination_confirmee: str,
                                  accord_envoi_original: bool = False) -> dict:
    """Prépare un diff sur la base relue. Rien n'est envoyé à ce stade.

    Si le fichier est absent du serveur, la proposition n'est acceptée qu'avec ``accord_envoi_original=True`` ;
    l'original sera alors déposé à l'application, après l'accord distinct sur le diff, sans remplacement."""
    if accord_envoi_original not in (True, False):
        raise ValueError("Accord d'envoi de l'original invalide")
    _verifier_backend(config, backend)
    if destination_confirmee != config.gramps_url.rstrip("/") or instantane.destination != backend.client.base:
        raise ValueError("Destination Gramps Web non confirmée")
    if not identifications or not justification.strip() or len({z for z, _ in identifications}) != len(identifications):
        raise ValueError("Identifications distinctes et justification requises")
    arbre = instantane.arbre
    if hashlib.sha256(write_gedcom(arbre).encode()).hexdigest() != instantane.empreinte:
        raise ValueError("L'instantané local a été modifié")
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
             "media": media, "identifications": identifications, "personnes": personnes,
             "destination": instantane.destination, "compte": instantane.compte,
             "arbre_gramps": instantane.identifiant_arbre, "arbre_sha256": instantane.empreinte,
             "envoi_original": accord_envoi_original}
    resultat = backend.propose([{"op": "modifier_media", "id": media, "lier_a": personnes}],
                               "Rattacher une photographie", justification, garde_visage=garde)
    absent = resultat["transaction_gramps"].get("original") == "absent"
    avertissements = resultat.setdefault("avertissements", [])
    if absent:
        avertissements.insert(0, (
            f"ENVOI DE L'ORIGINAL : le fichier du média {media} ({chemin_photo.stat().st_size} octets) est absent du "
            "serveur et y sera déposé avant la transaction, sans remplacer aucun fichier ni modifier l'objet média. "
            "Cet envoi n'est pas retiré par l'annulation de la transaction."))
    avertissements.append(
        f"Destination {destination_confirmee}, compte {instantane.compte}, arbre {instantane.identifiant_arbre}. "
        + ("Aucun vecteur ne sera envoyé. " if absent else
           "L'original a été relu sur le serveur, identique à la photographie revue. Aucun original ni vecteur ne "
           "sera envoyé. ")
        + "Les objets et liens modifiés, avec leurs noms, sont conservés dans le journal local Gramps. "
        "La visibilité suit les droits et le statut privé sur le serveur. "
        "Notes, tâches et miroir automatiques sont désactivés pour cette transaction.")
    return resultat


def appliquer_rattachement_gramps(config: Config, backend: GrampsBackend, registre: Registre, jeton: str, *,
                                   destination_confirmee: str, accord: bool) -> dict:
    """Applique après accord sur le diff et conserve la référence de transaction."""
    _verifier_backend(config, backend)
    if accord is not True or destination_confirmee != config.gramps_url.rstrip("/"):
        raise ValueError("Accord explicite sur le diff et la destination requis")
    record = backend.tokens.peek(jeton)
    garde = record.get("garde_visage")
    if not garde or str(registre._fichier.resolve()) != garde.get("registre"):
        raise ValueError("Ce jeton ne correspond pas à ce registre de visages")
    resultat = backend.apply(jeton, accord_local_visage=True)
    try:
        registre.noter_transaction([tuple(pair) for pair in garde["identifications"]],
                                  garde["photo_sha256"], garde["media"], resultat["transaction"])
    except Exception as exc:  # noqa: BLE001 - une transaction existe déjà
        resultat["provenance_erreur"] = f"Transaction créée, mais registre non mis à jour ({type(exc).__name__})"
    return resultat
