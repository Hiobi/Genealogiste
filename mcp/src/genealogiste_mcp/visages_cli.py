"""Lanceur expérimental local de la revue des visages."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import stat
from dataclasses import replace
from pathlib import Path

from .config import Config, load_config
from .visages import (
    ARCFACE_AUTORISE,
    DLIB_REPERES_AUTORISE,
    DLIB_RESEAU_AUTORISE,
    SFACE_AUTORISE,
    YUNET_AUTORISE,
)
from .visages_index import IndexVisages
from .visages_interface import confirmer_diff, verifier_environnement_graphique
from .visages_parcours import analyser_media, revoir_groupes, revoir_zones, zone_du_cadre
from .visages_rattachement import appliquer_rattachement, proposer_rattachement
from .visages_registre import Registre


def identifiant_stockage(config: Config, arbre_gramps: str = "") -> str:
    """Sépare les données par arbre et utilisateur, sans conserver leur nom en clair."""
    if config.backend == "fichier":
        valeur = str(config.data_dir.resolve())
    elif config.backend == "gramps" and arbre_gramps:
        valeur = json.dumps([str(config.data_dir.resolve()), config.gramps_url.rstrip("/"),
                            config.gramps_user, arbre_gramps], ensure_ascii=False)
    else:
        raise ValueError("Identifiant d'arbre Gramps Web requis")
    return hashlib.sha256(valeur.encode()).hexdigest()


def creer_backend_gramps(config: Config):
    """Construit un client sans lecture réseau ni activation d'effets annexes."""
    from .gramps.backend import GrampsBackend
    from .gramps.client import GrampsClient

    client = GrampsClient(config.gramps_url, config.gramps_user, config.gramps_password,
                          timeout=config.http_timeout, user_agent=config.user_agent)
    return GrampsBackend(client, config.data_dir, config.proposals_dir, config.exiger_source,
                         strict=config.strict_evidence, ttl=config.gramps_ttl, mirror=None,
                         notes_auto="false", media_dir=config.media_racines[1:], media=config.media_reference,
                         forme=config.marqueurs, notes_liens=False, taches=False, prive_vivants="off")


def verifier_emplacement(config: Config, repertoire: Path, cle: Path) -> None:
    """Exclut le dépôt, l'arbre et les répertoires de pièces des emplacements privés."""
    repertoire = repertoire.resolve()
    cle = cle.resolve()
    racines = {config.data_dir.resolve(), config.pieces_root.resolve(), Path(__file__).resolve().parents[3]}
    for chemin in (repertoire, cle):
        if any(chemin == racine or chemin.is_relative_to(racine) for racine in racines):
            raise ValueError("Registre et clé doivent être hors du dépôt, de l'arbre et des pièces")
        if any(((parent / ".git" / "HEAD").is_file() or (parent / ".git").is_file()
                or ((parent / "HEAD").is_file() and (parent / "objects").is_dir() and (parent / "refs").is_dir()))
               for parent in (chemin, *chemin.parents) if parent.is_dir()):
            raise ValueError("Registre et clé doivent être hors des dépôts Git")


def lire_cle(chemin: Path) -> bytes:
    """Lit une clé existante appartenant à l'utilisateur et accessible à lui seul."""
    fd = os.open(chemin, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as fichier:
        infos = os.fstat(fichier.fileno())
        if (not stat.S_ISREG(infos.st_mode) or infos.st_mode & 0o077
                or (hasattr(os, "geteuid") and infos.st_uid != os.geteuid())):
            raise ValueError("La clé doit être un fichier privé appartenant à l'utilisateur")
        cle = fichier.read(128).strip()
    from cryptography.fernet import Fernet

    Fernet(cle)  # vérifie le format avant toute analyse
    return cle


def creer_cle(chemin: Path) -> None:
    """Crée une clé sans remplacer un fichier existant."""
    from cryptography.fernet import Fernet

    fd = os.open(chemin, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "wb") as fichier:
        fichier.write(Fernet.generate_key() + b"\n")
        fichier.flush()
        os.fsync(fichier.fileno())


def main() -> None:
    parser = argparse.ArgumentParser(description="Revue locale expérimentale de photographies généalogiques")
    parser.add_argument("--media", required=True, help="identifiant du média dans l'arbre")
    parser.add_argument("--personne", action="append", default=[], help="personne déjà connue sur le média")
    parser.add_argument("--moteur", choices=("opencv", "dlib", "arcface"), default="opencv")
    parser.add_argument("--yunet", type=Path, help="fichier YuNet du manifeste")
    parser.add_argument("--sface", type=Path, help="fichier SFace du manifeste")
    parser.add_argument("--arcface", type=Path, help="fichier ArcFace w600k_r50 du manifeste (avec --yunet)")
    parser.add_argument("--dlib-reperes", type=Path, help="fichier dlib des cinq repères")
    parser.add_argument("--dlib-reseau", type=Path, help="fichier dlib ResNet")
    parser.add_argument("--registre", required=True, type=Path, help="répertoire privé existant")
    parser.add_argument("--cle", required=True, type=Path, help="fichier privé contenant une clé Fernet")
    parser.add_argument("--seuil", required=True, type=float, help="seuil expérimental de similarité")
    parser.add_argument("--marge", required=True, type=float, help="marge expérimentale entre candidats")
    parser.add_argument("--groupes", action="store_true", help="revoir les groupes de visages inconnus")
    parser.add_argument("--minimum-groupe", type=int, default=2, help="nombre minimal de visages voisins")
    parser.add_argument("--annee-min", type=int, help="première année possible de la prise de vue")
    parser.add_argument("--annee-max", type=int, help="dernière année possible de la prise de vue")
    parser.add_argument("--masquer", action="append", default=[], metavar="X,Y,L,H",
                        help="masquer une zone avant l'analyse, en pixels sur l'image orientée")
    parser.add_argument("--ajouter", action="append", default=[], metavar="X,Y,L,H",
                        help="ajouter un visage que le détecteur a manqué, en pixels sur l'image orientée")
    arguments = parser.parse_args()
    if arguments.moteur == "opencv":
        detection, reconnaissance = arguments.yunet, arguments.sface
        sha_detection, sha_reconnaissance = YUNET_AUTORISE, SFACE_AUTORISE
    elif arguments.moteur == "arcface":
        detection, reconnaissance = arguments.yunet, arguments.arcface
        sha_detection, sha_reconnaissance = YUNET_AUTORISE, ARCFACE_AUTORISE
    else:
        detection, reconnaissance = arguments.dlib_reperes, arguments.dlib_reseau
        sha_detection, sha_reconnaissance = DLIB_REPERES_AUTORISE, DLIB_RESEAU_AUTORISE
    if detection is None or reconnaissance is None:
        raise SystemExit("Les deux fichiers du moteur sélectionné sont requis.")
    try:
        masques = [tuple(int(n) for n in masque.split(",")) for masque in arguments.masquer]
        if any(len(masque) != 4 for masque in masques):
            raise ValueError
    except ValueError:
        raise SystemExit("Chaque masque doit contenir quatre nombres entiers X,Y,L,H.") from None
    try:
        ajouts = [tuple(int(n) for n in cadre.split(",")) for cadre in arguments.ajouter]
        if any(len(cadre) != 4 for cadre in ajouts):
            raise ValueError
    except ValueError:
        raise SystemExit("Chaque cadre ajouté doit contenir quatre nombres entiers X,Y,L,H.") from None
    config = load_config()
    if config.backend not in {"fichier", "gramps"}:
        raise SystemExit("Backend non pris en charge.")
    if config.ecriture == "interdite":
        raise SystemExit("Analyse refusée par GENEALOGISTE_ECRITURE=interdite.")
    if config.backend == "fichier" and not (config.data_dir / "arbre.ged").is_file():
        raise SystemExit("Arbre fichier introuvable.")
    if config.backend == "gramps" and not config.data_dir.is_dir():
        raise SystemExit("Répertoire de données Gramps Web introuvable.")
    if not math.isfinite(arguments.seuil) or not -1 <= arguments.seuil <= 1 or not math.isfinite(arguments.marge) or not 0 <= arguments.marge <= 2 or arguments.minimum_groupe < 2:
        raise SystemExit("Seuil ou marge invalide.")
    if (arguments.annee_min is None) != (arguments.annee_max is None) or (
            arguments.annee_min is not None and arguments.annee_min > arguments.annee_max):
        raise SystemExit("Indiquer les deux bornes ordonnées de la prise de vue.")
    prise_de_vue = ((arguments.annee_min, arguments.annee_max) if arguments.annee_min is not None else None)
    verifier_environnement_graphique()
    verifier_emplacement(config, arguments.registre, arguments.cle)
    from .tree.store import TreeStore

    TreeStore(config.data_dir).verifier_emplacement()
    if input("Confirmez-vous les droits sur toutes les personnes du cliché et des portraits comparés ? [oui/non] ").strip().lower() != "oui":
        raise SystemExit("Analyse annulée.")
    justification = input("Justifiez le périmètre des personnes non identifiées : ").strip()
    if not justification:
        raise SystemExit("Analyse annulée.")
    auteur = input("Auteur des décisions : ").strip()
    if not auteur:
        raise SystemExit("Analyse annulée.")
    instantane = None
    destination = ""
    if config.backend == "gramps":
        from .visages_gramps import obtenir_instantane, verifier_destination

        destination = verifier_destination(config)
        print(f"Destination Gramps Web {destination}, compte {config.gramps_user}. "
              "La base sera lue sur ce serveur. Aucun vecteur ne sera envoyé ; un original absent du serveur "
              "ne serait envoyé qu'après un accord distinct. "
              "La visibilité des liens suivra les droits du serveur. Le journal local conservera les objets modifiés. "
              "Les notes, tâches et le miroir Git automatiques resteront désactivés.")
        if destination.startswith("http://"):
            print("Cette adresse utilise HTTP sans chiffrement pour la connexion et les données de l'arbre.")
        if input("Autoriser cette lecture Gramps Web ? [oui/non] ").strip().lower() != "oui":
            raise SystemExit("Connexion annulée.")
        backend = creer_backend_gramps(config)
        instantane = obtenir_instantane(config, backend, destination_confirmee=destination, accord_lecture=True)
        arbre = instantane.arbre
        identifiant = identifiant_stockage(config, instantane.identifiant_arbre)
        config_locale = replace(config, backend="fichier")
    else:
        from .tree.proposals import Proposals
        from .visages_git import TreeStoreSansReseau

        if not (config.data_dir / ".git").exists():
            raise SystemExit("Le dépôt Git local de l'arbre est introuvable.")
        store = TreeStoreSansReseau(config.data_dir, delai=config.git_delai)
        backend = Proposals(store, config.proposals_dir, config.exiger_source, config.media_reference)
        arbre = store.load()
        identifiant = identifiant_stockage(config)
        config_locale = config
    if not arguments.cle.exists():
        if any(arguments.registre.glob("*.fernet")) or any(arguments.registre.glob("*.sqlite")):
            raise SystemExit("Clé absente pour un registre existant. Retrouvez la clé d'origine.")
        if input("Créer une nouvelle clé privée à l'emplacement indiqué ? [oui/non] ").strip().lower() != "oui":
            raise SystemExit("Analyse annulée.")
        creer_cle(arguments.cle)
        print("Clé créée. Conservez-la séparément du registre pour pouvoir le rouvrir.")
    cle = lire_cle(arguments.cle)
    registre = Registre(arguments.registre, identifiant, cle)
    index = IndexVisages(arguments.registre, identifiant, cle)
    def analyser(cadres):
        return analyser_media(config_locale, arbre, index, arguments.media, arguments.personne,
                              droits_confirmes=True, justification_inconnus=justification,
                              detection=detection, sha_detection=sha_detection,
                              reconnaissance=reconnaissance, sha_reconnaissance=sha_reconnaissance,
                              moteur=arguments.moteur, masques=masques, cadres=cadres)

    photo, zones = analyser(ajouts)
    sans_vecteur = sum(zone.vecteur is None for zone in zones)
    if sans_vecteur:
        print(f"{sans_vecteur} cadre(s) ajouté(s) sans vecteur calculable : identification manuelle uniquement.")

    def recalculer(cadre):
        """Relance le calcul isolé avec le cadre corrigé ; la photographie doit être restée la même."""
        nouvelle, recalculees = analyser([*ajouts, cadre])
        if nouvelle.empreinte != photo.empreinte:
            raise ValueError("La photographie a changé pendant la revue")
        return zone_du_cadre(nouvelle, recalculees, cadre)

    total = revoir_zones(config_locale, arbre, registre, index, arguments.media, photo, zones, auteur=auteur,
                         droits_confirmes=True, justification_inconnus=justification,
                         seuil=arguments.seuil, marge=arguments.marge, prise_de_vue=prise_de_vue,
                         recalculer=recalculer)
    print(f"Revue terminée : {total} décision(s) enregistrée(s).")
    if arguments.groupes:
        espace = next((zone.vecteur.espace for zone in zones if zone.vecteur is not None), None)
        if espace is None:
            print("Aucun visage détecté, revue des groupes indisponible pour ce modèle.")
        else:
            scissions = revoir_groupes(config_locale, arbre, registre, index, espace,
                                       droits_confirmes=True, justification_inconnus=justification,
                                       seuil=arguments.seuil, minimum=arguments.minimum_groupe)
            print(f"Revue des groupes terminée : {scissions} exclusion(s) enregistrée(s).")
    if input("Préparer une proposition de rattachement des identifications acceptées ? [oui/non] ").strip().lower() != "oui":
        return
    dernier = {(d.zone, d.personne): d for d in registre.historique() if d.empreinte_photo == photo.empreinte}
    identifications = [(d.zone, d.personne) for d in dernier.values() if d.choix == "accepte" and d.media == arguments.media]
    if not identifications:
        print("Aucune identification acceptée à rattacher.")
        return
    if instantane is not None:
        from .tree.proposals import ProposalError
        from .visages_gramps import etat_original_gramps, proposer_rattachement_gramps

        try:
            original = etat_original_gramps(config, backend, instantane, arguments.media,
                                            destination_confirmee=destination)
        except (ProposalError, ValueError) as exc:
            raise SystemExit(f"Rattachement impossible : {exc}") from None
        accord_envoi = False
        if original["etat"] == "absent":
            print(f"Le fichier original du média {arguments.media} ({original['octets']} octets) est enregistré dans "
                  f"Gramps Web mais absent du serveur {destination}. Le rattachement exige sa présence. "
                  "L'envoi dépose le fichier sans remplacer aucun fichier existant ni modifier l'objet média. "
                  "Il aurait lieu après votre accord sur le diff et ne serait pas retiré par l'annulation de la "
                  "transaction. Sa visibilité suivra les droits du serveur.")
            if input("Écrire ENVOYER pour autoriser l'envoi de cet original : ").strip() != "ENVOYER":
                print("Proposition abandonnée : original absent du serveur, aucun envoi.")
                return
            accord_envoi = True
        proposition = proposer_rattachement_gramps(config, backend, instantane, registre, arguments.media,
                                                     identifications, droits_confirmes=True,
                                                     justification_inconnus=justification,
                                                     justification="Identifications revues localement",
                                                     destination_confirmee=destination,
                                                     accord_envoi_original=accord_envoi)
    else:
        proposition = proposer_rattachement(config, backend, registre, arguments.media, identifications,
                                             droits_confirmes=True, justification_inconnus=justification,
                                             justification="Identifications revues localement")
    if not confirmer_diff(proposition["diff"], proposition.get("avertissements", [])):
        backend.cancel(proposition["jeton"])  # ne laisse pas les couples zone/personne dans la file d'attente
        print("Proposition non appliquée.")
        return
    if instantane is not None:
        from .visages_gramps import appliquer_rattachement_gramps

        resultat = appliquer_rattachement_gramps(config, backend, registre, proposition["jeton"],
                                                  destination_confirmee=destination, accord=True)
    else:
        resultat = appliquer_rattachement(config, backend, registre, proposition["jeton"], accord=True)
    if "erreur" in resultat:
        raise SystemExit("Application refusée : " + resultat["erreur"])
    print("Modification appliquée.")
    if envoye := resultat.get("original_envoye"):
        print(f"Original du média {envoye['media']} envoyé ({envoye['octets']} octets) et relu identique.")
    if "provenance_erreur" in resultat:
        print(resultat["provenance_erreur"])
    if "avertissement" in resultat:
        print(resultat["avertissement"])


if __name__ == "__main__":
    main()


def _empreintes_locales(fichiers: list[Path]) -> tuple[set[str], int]:
    """SHA-256 des fichiers réguliers donnés, lus localement sans suivre de lien ; second terme : illisibles."""
    empreintes, illisibles = set(), 0
    for chemin in fichiers:
        try:
            fd = os.open(chemin, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        except OSError:
            illisibles += 1
            continue
        with os.fdopen(fd, "rb") as fichier:
            if not stat.S_ISREG(os.fstat(fichier.fileno()).st_mode):
                continue
            try:
                empreintes.add(hashlib.file_digest(fichier, "sha256").hexdigest())
            except OSError:
                illisibles += 1
    return empreintes, illisibles


def _fichiers_du_fonds(dossier: Path) -> list[Path]:
    """Fichiers réguliers sous le dossier ; les liens symboliques (fichiers ou dossiers) ne sont pas suivis."""
    fichiers = []
    for racine, dossiers, noms in os.walk(dossier, followlinks=False):
        dossiers.sort()
        for nom in sorted(noms):
            chemin = Path(racine) / nom
            try:
                if stat.S_ISREG(chemin.lstat().st_mode):
                    fichiers.append(chemin)
            except OSError:
                continue
    return fichiers


def _identifiant_local(config: Config) -> str:
    """Identifiant de stockage sans lecture réseau : le marqueur local désigne l'arbre Gramps Web."""
    if config.backend != "gramps":
        return identifiant_stockage(config)
    try:
        marqueur = json.loads((config.data_dir / "GRAMPS_ARBRE.json").read_text(encoding="utf-8"))
        if (marqueur.get("url") != config.gramps_url.rstrip("/") or marqueur.get("compte") != config.gramps_user
                or not marqueur.get("tree")):
            raise ValueError("Marqueur incompatible")
        return identifiant_stockage(config, marqueur["tree"])
    except (OSError, ValueError, TypeError) as exc:
        raise SystemExit("Impossible d'identifier localement l'arbre Gramps Web à purger.") from exc


def revoquer_main() -> None:
    """Inscrit au registre l'annulation d'un lien, après son retrait de l'arbre par le parcours ordinaire."""
    parser = argparse.ArgumentParser(
        description="Noter au registre des visages qu'un rattachement a été annulé dans l'arbre")
    parser.add_argument("--registre", required=True, type=Path)
    parser.add_argument("--cle", required=True, type=Path)
    parser.add_argument("--reference", required=True, help="commit ou transaction du rattachement annulé")
    arguments = parser.parse_args()
    config = load_config()
    if config.backend not in {"fichier", "gramps"}:
        raise SystemExit("Backend non pris en charge.")
    if config.ecriture == "interdite":
        raise SystemExit("Révocation refusée par GENEALOGISTE_ECRITURE=interdite.")
    verifier_emplacement(config, arguments.registre, arguments.cle)
    cle = lire_cle(arguments.cle)
    registre = Registre(arguments.registre, _identifiant_local(config), cle)
    print("Cette commande ne modifie pas l'arbre et ne vérifie pas que le lien y a été retiré : annulez-le d'abord "
          "par arbre_annuler_modification puis arbre_appliquer. Les identifications acceptées sous cette référence "
          "deviendront indéterminées ; l'historique et les vecteurs sont conservés.")
    auteur = input("Auteur de la révocation : ").strip()
    if not auteur or input("Écrire REVOQUER pour confirmer : ").strip() != "REVOQUER":
        raise SystemExit("Révocation annulée.")
    nombre = registre.noter_annulation(arguments.reference.strip(), auteur)
    print(f"Révocation inscrite pour {nombre} identification(s)." if nombre
          else "Aucune identification acceptée sous cette référence : rien n'a été modifié.")


def purger_main() -> None:
    """Purge locale distincte des corrections à effectuer dans l'arbre Git."""
    from datetime import UTC, datetime, timedelta

    parser = argparse.ArgumentParser(description="Purger les données expérimentales de visages")
    parser.add_argument("--registre", required=True, type=Path)
    parser.add_argument("--cle", required=True, type=Path)
    portee = parser.add_mutually_exclusive_group(required=True)
    portee.add_argument("--visage", help="identifiant opaque de la zone")
    portee.add_argument("--personne", help="identifiant d'une personne")
    portee.add_argument("--fonds", type=Path, metavar="DOSSIER",
                        help="toutes les photographies d'un dossier local, reconnues par leur contenu")
    portee.add_argument("--photo", type=Path, metavar="FICHIER", help="une photographie locale")
    portee.add_argument("--expire", type=int, metavar="JOURS",
                        help="vecteurs calculés depuis plus de JOURS jours, ou sans date de calcul")
    portee.add_argument("--tout", action="store_true", help="purger tout l'index et le registre de l'arbre")
    parser.add_argument("--avec-decisions", action="store_true",
                        help="avec --expire : retirer aussi les décisions anciennes sans lien écrit dans l'arbre")
    arguments = parser.parse_args()
    if arguments.avec_decisions and arguments.expire is None:
        parser.error("--avec-decisions ne s'emploie qu'avec --expire")
    if arguments.expire is not None and arguments.expire < 1:
        parser.error("--expire attend un nombre de jours au moins égal à 1")
    config = load_config()
    if config.backend not in {"fichier", "gramps"}:
        raise SystemExit("Backend non pris en charge.")
    if config.ecriture == "interdite":
        raise SystemExit("Purge refusée par GENEALOGISTE_ECRITURE=interdite.")
    verifier_emplacement(config, arguments.registre, arguments.cle)
    cle = lire_cle(arguments.cle)
    identifiant = _identifiant_local(config)
    empreintes: set[str] = set()
    if arguments.fonds is not None or arguments.photo is not None:  # lecture locale seule, ni arbre ni réseau
        if arguments.fonds is not None:
            if not arguments.fonds.is_dir():
                raise SystemExit("Le fonds doit être un dossier local existant.")
            fichiers = _fichiers_du_fonds(arguments.fonds)
        else:
            if arguments.photo.is_symlink() or not arguments.photo.is_file():
                raise SystemExit("La photographie doit être un fichier local existant, hors lien symbolique.")
            fichiers = [arguments.photo]
        empreintes, illisibles = _empreintes_locales(fichiers)
        if illisibles:
            print(f"{illisibles} fichier(s) illisible(s) ignoré(s) : leurs données éventuelles ne sont pas purgées.")
        if not empreintes:
            print("Aucun fichier lisible à cet emplacement : rien n'a été purgé.")
            return
    registre = Registre(arguments.registre, identifiant, cle)
    index = IndexVisages(arguments.registre, identifiant, cle)
    if input("La purge ne retire pas les liens déjà inscrits dans l'arbre ni ses sauvegardes. Écrire PURGER pour confirmer : ").strip() != "PURGER":
        raise SystemExit("Purge annulée.")
    if empreintes:
        zones = index.zones_des_photos(empreintes)
        nombre = index.supprimer_lot(zones)
        decisions = registre.purger_photos(empreintes, zones)
        if not nombre and not decisions:
            print(f"Aucune donnée de visage ne correspond aux {len(empreintes)} fichier(s) examiné(s) : "
                  "rien n'a été purgé.")
            return
        print(f"Purge terminée. {nombre} vecteur(s) supprimé(s), {decisions} décision(s) supprimée(s).")
        return
    if arguments.expire is not None:
        limite = datetime.now(UTC) - timedelta(days=arguments.expire)
        nombre = index.supprimer_lot(index.zones_expirees(limite))
        if arguments.avec_decisions:
            decisions = registre.purger_anciennes(limite)
            print(f"Purge terminée. {nombre} vecteur(s) supprimé(s), {decisions} décision(s) supprimée(s). "
                  "Les décisions qui tracent un lien écrit dans l'arbre sont conservées.")
        else:
            print(f"Purge terminée. {nombre} vecteur(s) supprimé(s). Les décisions sont conservées.")
        return
    if arguments.tout:
        nombre = index.purger()
        registre.purger(tout=True)
    else:
        zones = ({arguments.visage} if arguments.visage else
                 {d.zone for d in registre.historique() if d.personne == arguments.personne})
        nombre = sum(index.supprimer(zone) for zone in zones)
        if arguments.visage:
            registre.purger(zone=arguments.visage)
        else:
            registre.purger(personne=arguments.personne)
            registre.oublier_exclusions(zones)
    print(f"Purge terminée. {nombre} vecteur(s) supprimé(s).")
