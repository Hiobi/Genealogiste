"""Recette du rattachement sur un Gramps Web jetable et des images synthétiques."""

import hashlib
import os
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from PIL import Image

from genealogiste_mcp.config import Config
from genealogiste_mcp.gedcom.mapping import read_gedcom
from genealogiste_mcp.gramps.backend import GrampsBackend
from genealogiste_mcp.gramps.client import ConflictError, GrampsClient, GrampsError
from genealogiste_mcp.gramps.mapping import diff, tree_to_gramps
from genealogiste_mcp.models import Media
from genealogiste_mcp.tree.proposals import ProposalError
from genealogiste_mcp.visages import charger_photo
from genealogiste_mcp.visages_gramps import (
    appliquer_rattachement_gramps,
    etat_original_gramps,
    obtenir_instantane,
    proposer_rattachement_gramps,
)
from genealogiste_mcp.visages_registre import Registre
from genealogiste_mcp.visages_revue import enregistrer_decision

URL = os.environ.get("GENEALOGISTE_TEST_GRAMPS_URL", "")
pytestmark = [pytest.mark.gramps_live, pytest.mark.skipif(not URL, reason="Gramps Web jetable absent")]


UTILISATEUR = os.environ.get("GENEALOGISTE_TEST_GRAMPS_USER", "sosa-test")
MOT_DE_PASSE = os.environ.get("GENEALOGISTE_TEST_GRAMPS_PASSWORD", "sosa-test")


@pytest.fixture(scope="module")
def recette(tmp_path_factory):
    """Arbre synthétique : O8 a son fichier sur le serveur, O9 a une somme enregistrée mais aucun fichier."""
    tmp_path = tmp_path_factory.mktemp("visages-gramps")
    client = GrampsClient(URL, UTILISATEUR, MOT_DE_PASSE)
    base = client.load_all()
    if any(n for cls, n in base.count().items() if cls != "Tag"):
        pytest.skip("un arbre Gramps Web jetable vide est nécessaire")
    arbre = read_gedcom((Path(__file__).parent / "fixtures" / "famille.ged").read_text(encoding="utf-8"))[0]
    arbre.medias["O8"] = Media(id="O8", fichier="photo.png", format="image/png")
    arbre.medias["O9"] = Media(id="O9", fichier="absente.png", format="image/png")
    client.transaction(diff(base, tree_to_gramps(arbre, base=base)), "Création de données synthétiques")
    dossier = tmp_path / "donnees"
    dossier.mkdir()
    Image.new("RGB", (40, 50), "white").save(dossier / "photo.png")
    Image.new("RGB", (60, 70), "gray").save(dossier / "absente.png")
    base = client.load_all()
    medias = {m["gramps_id"]: m for m in base.all("Media").values()}
    client.upload_media(medias["O8"]["handle"], (dossier / "photo.png").read_bytes(), "image/png",
                        medias["O8"].get("checksum") or "")
    somme = hashlib.md5((dossier / "absente.png").read_bytes()).hexdigest()
    client.transaction([{"type": "update", "_class": "Media", "handle": medias["O9"]["handle"],
                         "old": medias["O9"], "new": {**medias["O9"], "checksum": somme}}],
                       "Somme enregistrée sans fichier (import sans médias)")
    config = Config(data_dir=dossier, cache_path=tmp_path / "cache.sqlite", backend="gramps", gramps_url=URL,
                    gramps_user=UTILISATEUR, gramps_password=MOT_DE_PASSE)
    backend = GrampsBackend(client, dossier, config.proposals_dir, ttl=0, notes_auto="false",
                             media_dir=config.media_racines[1:], media=config.media_reference)
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    return config, backend, client, Registre(prive, "a" * 64, Fernet.generate_key())


def decider(recette, media: str, fichier: str, personne: str):
    config, backend, _, registre = recette
    snapshot = obtenir_instantane(config, backend, destination_confirmee=URL, accord_lecture=True)
    photo = charger_photo(list(config.media_racines), fichier)
    zone = enregistrer_decision(registre, photo, (1, 2, 20, 30), personne, "accepte", "chercheur", "légende",
                                media=media)
    return snapshot, photo, zone


def proposer(recette, snapshot, media, zone, personne, **options):
    config, backend, _, registre = recette
    return proposer_rattachement_gramps(config, backend, snapshot, registre, media, [(zone, personne)],
                                        droits_confirmes=True, justification_inconnus="image synthétique",
                                        justification="identification fictive", destination_confirmee=URL, **options)


def test_rattachement_gramps_reel_sur_photo_synthetique(recette):
    config, backend, client, registre = recette
    snapshot, photo, zone = decider(recette, "O8", "photo.png", "I1")
    assert etat_original_gramps(config, backend, snapshot, "O8", destination_confirmee=URL)["etat"] == "present"
    proposition = proposer(recette, snapshot, "O8", zone, "I1")
    assert proposition["diff"] and not proposition["transaction_gramps"].get("fichiers_a_envoyer")
    assert proposition["transaction_gramps"]["original"] == "present"
    resultat = appliquer_rattachement_gramps(config, backend, registre, proposition["jeton"],
                                             destination_confirmee=URL, accord=True)
    assert resultat["transaction"] and "original_envoye" not in resultat
    with pytest.raises(ProposalError):
        appliquer_rattachement_gramps(config, backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)
    assert registre.choix_actuel(zone, photo.empreinte, "I1").transaction == resultat["transaction"]
    assert "O8" in backend.load(fresh=True).personnes["I1"].medias
    media_apres = next(m for m in client.load_all().all("Media").values() if m.get("gramps_id") == "O8")
    assert media_apres["checksum"] == hashlib.md5((config.data_dir / "photo.png").read_bytes()).hexdigest()


def test_original_absent_envoye_sans_remplacement_sur_gramps_reel(recette):
    config, backend, client, registre = recette
    snapshot, photo, zone = decider(recette, "O9", "absente.png", "I2")
    contenu = (config.data_dir / "absente.png").read_bytes()
    avant = next(m for m in client.load_all().all("Media").values() if m.get("gramps_id") == "O9")
    assert client.empreinte_fichier_media(avant["handle"], len(contenu)) is None
    assert etat_original_gramps(config, backend, snapshot, "O9", destination_confirmee=URL)["etat"] == "absent"
    with pytest.raises(ProposalError, match="accord explicite distinct"):
        proposer(recette, snapshot, "O9", zone, "I2")
    proposition = proposer(recette, snapshot, "O9", zone, "I2", accord_envoi_original=True)
    assert proposition["avertissements"][0].startswith("ENVOI DE L'ORIGINAL")
    assert client.empreinte_fichier_media(avant["handle"], len(contenu)) is None  # rien avant l'accord sur le diff
    resultat = appliquer_rattachement_gramps(config, backend, registre, proposition["jeton"],
                                             destination_confirmee=URL, accord=True)
    assert resultat["original_envoye"]["octets"] == len(contenu)
    distant = client.empreinte_fichier_media(avant["handle"], len(contenu))
    assert distant["sha256"] == photo.empreinte and distant["etag"] == avant["checksum"]
    apres = next(m for m in client.load_all().all("Media").values() if m.get("gramps_id") == "O9")
    assert (apres["path"], apres["checksum"], apres["change"]) == (avant["path"], avant["checksum"], avant["change"])
    assert "O9" in backend.load(fresh=True).personnes["I2"].medias
    assert registre.choix_actuel(zone, photo.empreinte, "I2").transaction == resultat["transaction"]
    with pytest.raises(ConflictError):  # le serveur réel refuse tout second dépôt : aucun remplacement possible
        client.upload_media_manquant(avant["handle"], contenu, "image/png", avant["checksum"])
    with pytest.raises(GrampsError):
        client.upload_media_manquant(avant["handle"], contenu + b"x", "image/png", avant["checksum"])
