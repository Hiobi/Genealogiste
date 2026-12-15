import hashlib
import sys

import pytest
from cryptography.fernet import Fernet
from gramps_fake import URL, FakeGrampsWeb
from PIL import Image
from test_gramps_backend import make_app, seed

from genealogiste_mcp import server
from genealogiste_mcp.gramps.client import ConflictError, GrampsError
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


@pytest.fixture
def contexte(tmp_path, tree):
    with FakeGrampsWeb(tree="arbre-test") as fake:
        tree.medias["O8"] = Media(id="O8", fichier="photo.png", format="image/png")
        seed(fake, tree)
        app = make_app(tmp_path, notes_auto="false")
        fichier = app.config.data_dir / "photo.png"
        Image.new("RGB", (40, 50), "white").save(fichier)
        media = fake.find("Media", "O8")
        media["checksum"] = hashlib.md5(fichier.read_bytes()).hexdigest()
        fake.files[media["handle"]] = fichier.read_bytes()
        prive = tmp_path / "prive"
        prive.mkdir(mode=0o700)
        registre = Registre(prive, "a" * 64, Fernet.generate_key())
        photo = charger_photo(list(app.config.media_racines), "photo.png")
        zone = enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "accepte", "chercheur", "légende",
                                    media="O8")
        yield app, fake, registre, photo, zone
        server.set_app(None)


def instantane(contexte):
    app, _, _, _, _ = contexte
    return obtenir_instantane(app.config, app.backend, destination_confirmee=URL, accord_lecture=True)


def proposer(contexte, snapshot):
    app, _, registre, _, zone = contexte
    return proposer_rattachement_gramps(app.config, app.backend, snapshot, registre, "O8", [(zone, "I1")],
                                         droits_confirmes=True, justification_inconnus="fonds autorisé",
                                         justification="identification vérifiée", destination_confirmee=URL)


def test_aucune_connexion_sans_accord(contexte):
    app, fake, _, _, _ = contexte
    with pytest.raises(ValueError, match="Accord explicite"):
        obtenir_instantane(app.config, app.backend, destination_confirmee=URL, accord_lecture=False)
    assert fake.logins == 0


def test_aucune_connexion_si_ecriture_interdite(contexte):
    app, fake, _, _, _ = contexte
    app.config.ecriture = "interdite"
    with pytest.raises(ValueError, match="ECRITURE=interdite"):
        instantane(contexte)
    assert fake.logins == 0


def test_diff_accord_transaction_et_provenance(contexte):
    app, fake, registre, photo, zone = contexte
    snapshot = instantane(contexte)
    proposition = proposer(contexte, snapshot)
    assert proposition["diff"] and not fake.transactions
    attente = app.backend.pending()
    assert len(attente) == 1 and "I1" not in str(attente) and zone not in str(attente)
    assert "parcours local" in server.arbre_appliquer(proposition["jeton"])["erreur"]
    assert not proposition["transaction_gramps"].get("fichiers_a_envoyer")
    with pytest.raises(ValueError, match="Accord explicite"):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                       destination_confirmee=URL, accord=False)
    resultat = appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                            destination_confirmee=URL, accord=True)
    assert len(fake.transactions) == 1 and resultat["transaction"]
    assert registre.choix_actuel(zone, photo.empreinte, "I1").transaction == resultat["transaction"]
    assert "medias" not in resultat
    journal = app.backend.log_path.read_text(encoding="utf-8")
    assert zone not in journal and photo.empreinte not in journal and "similarité" not in journal
    with pytest.raises(ProposalError):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)


def test_echec_provenance_signale_transaction_deja_effectuee(contexte, monkeypatch):
    app, fake, registre, _, _ = contexte
    proposition = proposer(contexte, instantane(contexte))

    def erreur(*args, **kwargs):
        raise OSError("erreur simulée")

    monkeypatch.setattr(registre, "noter_transaction", erreur)
    resultat = appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                              destination_confirmee=URL, accord=True)
    assert len(fake.transactions) == 1 and resultat["transaction"]
    assert "Transaction créée" in resultat["provenance_erreur"]


def test_photo_modifiee_refuse_application(contexte):
    app, fake, registre, _, _ = contexte
    proposition = proposer(contexte, instantane(contexte))
    Image.new("RGB", (40, 50), "red").save(app.config.data_dir / "photo.png")
    with pytest.raises(ProposalError, match="chang"):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)
    assert not fake.transactions


def test_arbre_modifie_refuse_proposition(contexte):
    _, fake, _, _, _ = contexte
    snapshot = instantane(contexte)
    fake.ui_edit("Person", "I2", lambda p: p["primary_name"].update(first_name="Modifié"))
    with pytest.raises(ProposalError, match="arbre Gramps Web a changé"):
        proposer(contexte, snapshot)
    assert not fake.transactions


def test_arbre_modifie_apres_diff_refuse_transaction(contexte):
    app, fake, registre, _, _ = contexte
    proposition = proposer(contexte, instantane(contexte))
    fake.ui_edit("Person", "I2", lambda p: p["primary_name"].update(first_name="Modifié"))
    with pytest.raises(ProposalError, match="arbre Gramps Web a changé"):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)
    assert not fake.transactions


def test_decision_revoquee_refuse_transaction(contexte):
    app, fake, registre, photo, _ = contexte
    proposition = proposer(contexte, instantane(contexte))
    enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "rejete", "chercheur", "erreur", media="O8")
    with pytest.raises(ProposalError, match="chang"):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)
    assert not fake.transactions


def test_effets_automatiques_refuses_avant_connexion(contexte):
    app, fake, _, _, _ = contexte
    app.backend.notes_auto = "true"
    with pytest.raises(ValueError, match="automatiques"):
        instantane(contexte)
    assert fake.logins == 0


def test_identifiant_arbre_change_refuse_transaction(contexte):
    app, fake, registre, _, _ = contexte
    proposition = proposer(contexte, instantane(contexte))
    app.backend.client.tree_id = "autre-arbre"
    with pytest.raises(ProposalError, match="arbre Gramps Web modifié"):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)
    assert not fake.transactions


def test_echec_reseau_ne_rejoue_pas_transaction(contexte, monkeypatch):
    app, fake, registre, _, _ = contexte
    proposition = proposer(contexte, instantane(contexte))

    def coupure(*args, **kwargs):
        raise GrampsError("coupure simulée")

    monkeypatch.setattr(app.backend, "_write", coupure)
    with pytest.raises(GrampsError, match="coupure"):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)
    assert not fake.transactions
    assert '"indeterminee"' in app.backend.log_path.read_text(encoding="utf-8")
    with pytest.raises(ProposalError):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)



@pytest.mark.parametrize("status", [None, 503])
def test_erreur_client_transaction_conserve_etat_indetermine(contexte, monkeypatch, status):
    app, fake, registre, _, _ = contexte
    proposition = proposer(contexte, instantane(contexte))

    def coupure(*args, **kwargs):
        raise GrampsError("réponse perdue", status)

    monkeypatch.setattr(app.backend.client, "transaction", coupure)
    with pytest.raises(GrampsError, match="réponse perdue"):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)
    assert not fake.transactions
    assert '"indeterminee"' in app.backend.log_path.read_text(encoding="utf-8")
    with pytest.raises(ProposalError):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)

def test_reponse_serveur_imprevue_ne_declenche_pas_envoi_original(contexte, monkeypatch):
    app, fake, registre, _, _ = contexte
    proposition = proposer(contexte, instantane(contexte))
    ecrire = app.backend._write

    def reponse_avec_media(*args, **kwargs):
        resultat = ecrire(*args, **kwargs)
        media = fake.find("Media", "O8")
        return [*resultat, {"_class": "Media", "handle": media["handle"], "type": "update",
                            "old": media, "new": media}]

    def interdit(*args, **kwargs):
        raise AssertionError("Le fichier ne doit pas être envoyé")

    monkeypatch.setattr(app.backend, "_write", reponse_avec_media)
    monkeypatch.setattr("genealogiste_mcp.gramps.backend.media_upload", interdit)
    resultat = appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                              destination_confirmee=URL, accord=True)
    assert resultat["transaction"] and "effets_serveur" in resultat["avertissement"]


def test_renouvellement_vers_un_autre_arbre_refuse_transaction(contexte):
    app, fake, registre, _, _ = contexte
    proposition = proposer(contexte, instantane(contexte))
    fake.tree = "autre-arbre"
    app.backend.client._exp = 0
    with pytest.raises(GrampsError, match="arbre.*changé"):
        appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                      destination_confirmee=URL, accord=True)
    assert not fake.transactions


def test_region_preexistante_preservee(contexte):
    app, fake, registre, _, _ = contexte
    ancien = fake.find("Media", "O8").copy()
    ancien.update(gramps_id="O9", handle="media-region-differente")
    fake.put(ancien)
    personne = fake.find("Person", "I1")
    region = {"_class": "MediaRef", "private": False, "citation_list": [], "note_list": [],
              "ref": ancien["handle"], "attribute_list": [], "rect": [10, 20, 50, 60]}
    personne["media_list"].append(region)
    proposition = proposer(contexte, instantane(contexte))
    appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                  destination_confirmee=URL, accord=True)
    assert region in fake.find("Person", "I1")["media_list"]


def test_photo_non_presente_sur_serveur_refusee(contexte):
    _, fake, _, _, _ = contexte
    fake.find("Media", "O8")["checksum"] = ""
    with pytest.raises(ProposalError, match="aucune somme"):
        proposer(contexte, instantane(contexte))
    assert not fake.transactions and not fake.envois_fichiers


def test_cli_gramps_accords_et_transaction(contexte, tmp_path, monkeypatch, capsys):
    from genealogiste_mcp import visages_cli

    app, fake, _, photo, _ = contexte
    cle = tmp_path / "cli.cle"
    visages_cli.creer_cle(cle)
    prive = tmp_path / "cli-prive"
    prive.mkdir(mode=0o700)
    monkeypatch.setattr(visages_cli, "load_config", lambda: app.config)
    monkeypatch.setattr(visages_cli, "verifier_environnement_graphique", lambda: None)
    monkeypatch.setattr(visages_cli, "creer_backend_gramps", lambda config: app.backend)
    monkeypatch.setattr(visages_cli, "analyser_media", lambda *a, **k: (photo, []))

    def revue(config, tree, registre, index, media, image, zones, **kwargs):
        enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "accepte", "chercheur", "légende", media="O8")
        return 1

    monkeypatch.setattr(visages_cli, "revoir_zones", revue)
    monkeypatch.setattr(visages_cli, "confirmer_diff", lambda diff, avertissements: bool(diff) and URL in " ".join(avertissements))
    reponses = iter(["oui", "fonds autorisé", "chercheur", "oui", "oui"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(reponses))
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages", "--media", "O8", "--yunet", "/tmp/d",
                                     "--sface", "/tmp/r", "--registre", str(prive), "--cle", str(cle),
                                     "--seuil", "0.8", "--marge", "0.1"])
    visages_cli.main()
    assert "Modification appliquée" in capsys.readouterr().out
    assert len(fake.transactions) == 1
    assert fake.files[fake.find("Media", "O8")["handle"]] == (app.config.data_dir / "photo.png").read_bytes()


def test_cli_refus_lecture_avant_connexion(contexte, tmp_path, monkeypatch):
    from genealogiste_mcp import visages_cli

    app, fake, _, _, _ = contexte
    prive = tmp_path / "cli-prive"
    prive.mkdir(mode=0o700)
    monkeypatch.setattr(visages_cli, "load_config", lambda: app.config)
    monkeypatch.setattr(visages_cli, "verifier_environnement_graphique", lambda: None)
    reponses = iter(["oui", "fonds autorisé", "chercheur", "non"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(reponses))
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages", "--media", "O8", "--yunet", "/tmp/d",
                                     "--sface", "/tmp/r", "--registre", str(prive), "--cle", str(tmp_path / "cle"),
                                     "--seuil", "0.8", "--marge", "0.1"])
    with pytest.raises(SystemExit, match="Connexion annulée"):
        visages_cli.main()
    assert fake.logins == 0


def test_purge_gramps_sans_nouvelle_connexion(contexte, tmp_path, monkeypatch):
    from genealogiste_mcp import visages_cli

    app, fake, _, photo, _ = contexte
    snapshot = instantane(contexte)
    prive = tmp_path / "purge-prive"
    prive.mkdir(mode=0o700)
    cle_path = tmp_path / "purge.cle"
    visages_cli.creer_cle(cle_path)
    identifiant = visages_cli.identifiant_stockage(app.config, snapshot.identifiant_arbre)
    registre = Registre(prive, identifiant, visages_cli.lire_cle(cle_path))
    enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "accepte", "chercheur", "légende", media="O8")
    appels = fake.logins + fake.refreshes
    monkeypatch.setattr(visages_cli, "load_config", lambda: app.config)
    monkeypatch.setattr("builtins.input", lambda prompt: "PURGER")
    monkeypatch.setattr(sys, "argv", ["purger", "--registre", str(prive), "--cle", str(cle_path), "--tout"])
    visages_cli.purger_main()
    assert registre.historique() == []
    assert fake.logins + fake.refreshes == appels


# ---------------------------------------------------------------- présence et envoi explicite de l'original

def retirer_fichier(contexte) -> str:
    _, fake, _, _, _ = contexte
    handle = fake.find("Media", "O8")["handle"]
    del fake.files[handle]
    return handle


def proposer_avec_envoi(contexte, snapshot):
    app, _, registre, _, zone = contexte
    return proposer_rattachement_gramps(app.config, app.backend, snapshot, registre, "O8", [(zone, "I1")],
                                         droits_confirmes=True, justification_inconnus="fonds autorisé",
                                         justification="identification vérifiée", destination_confirmee=URL,
                                         accord_envoi_original=True)


def appliquer(contexte, proposition):
    app, _, registre, _, _ = contexte
    return appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                         destination_confirmee=URL, accord=True)


def test_original_relu_sur_le_serveur_sans_envoi(contexte):
    app, fake, _, _, _ = contexte
    snapshot = instantane(contexte)
    etat = etat_original_gramps(app.config, app.backend, snapshot, "O8", destination_confirmee=URL)
    assert etat["etat"] == "present" and fake.lectures_fichiers
    proposition = proposer(contexte, snapshot)
    assert proposition["transaction_gramps"]["original"] == "present"
    assert "relu sur le serveur" in " ".join(proposition["avertissements"])
    lectures = len(fake.lectures_fichiers)
    resultat = appliquer(contexte, proposition)
    assert len(fake.lectures_fichiers) > lectures  # recontrôlé avant la transaction
    assert not fake.envois_fichiers and "original_envoye" not in resultat


def test_somme_enregistree_differente_refuse_tout_remplacement(contexte):
    _, fake, _, _, _ = contexte
    fake.find("Media", "O8")["checksum"] = "0" * 32
    with pytest.raises(ProposalError, match="remplacement refusé"):
        proposer_avec_envoi(contexte, instantane(contexte))
    assert not fake.envois_fichiers and not fake.transactions


def test_original_absent_refuse_sans_accord_d_envoi(contexte):
    app, fake, _, _, _ = contexte
    retirer_fichier(contexte)
    snapshot = instantane(contexte)
    etat = etat_original_gramps(app.config, app.backend, snapshot, "O8", destination_confirmee=URL)
    assert etat["etat"] == "absent" and etat["octets"] == (app.config.data_dir / "photo.png").stat().st_size
    with pytest.raises(ProposalError, match="accord explicite distinct"):
        proposer(contexte, snapshot)
    assert not fake.envois_fichiers and not fake.transactions and not app.backend.pending()


def test_fichier_distant_different_refuse(contexte):
    app, fake, _, _, _ = contexte
    fake.files[fake.find("Media", "O8")["handle"]] = b"autre contenu"
    snapshot = instantane(contexte)
    with pytest.raises(ProposalError, match="diffère"):
        etat_original_gramps(app.config, app.backend, snapshot, "O8", destination_confirmee=URL)
    with pytest.raises(ProposalError, match="diffère"):
        proposer_avec_envoi(contexte, snapshot)
    assert not fake.envois_fichiers and not fake.transactions


def test_presence_non_verifiable_refuse(contexte, monkeypatch):
    app, fake, _, _, _ = contexte

    def panne(*args, **kwargs):
        raise GrampsError("Gramps Web lecture du fichier : HTTP 302", 302)

    monkeypatch.setattr(app.backend.client, "empreinte_fichier_media", panne)
    with pytest.raises(ProposalError, match="non vérifiable"):
        proposer_avec_envoi(contexte, instantane(contexte))
    assert not fake.envois_fichiers and not fake.transactions


def test_envoi_explicite_de_l_original_absent(contexte):
    app, fake, registre, photo, zone = contexte
    handle = retirer_fichier(contexte)
    avant = dict(fake.find("Media", "O8"))
    proposition = proposer_avec_envoi(contexte, instantane(contexte))
    assert proposition["transaction_gramps"]["original"] == "absent"
    assert proposition["avertissements"][0].startswith("ENVOI DE L'ORIGINAL")
    assert not fake.envois_fichiers and handle not in fake.files  # rien avant l'accord sur le diff
    resultat = appliquer(contexte, proposition)
    assert fake.envois_fichiers == [(handle, {"uploadmissing": "1"})]
    assert fake.files[handle] == (app.config.data_dir / "photo.png").read_bytes()
    assert fake.find("Media", "O8") == avant  # objet Media inchangé : ni chemin, ni somme, ni date
    assert len(fake.transactions) == 1 and resultat["original_envoye"]["media"] == "O8"
    assert registre.choix_actuel(zone, photo.empreinte, "I1").transaction == resultat["transaction"]
    journal = app.backend.log_path.read_text(encoding="utf-8")
    assert '"envoyé"' in journal and zone not in journal and photo.empreinte not in journal
    trace = next(t for t in app.backend.transactions() if t["id"] == resultat["transaction"])
    assert trace["original"]["octets"] == len(fake.files[handle]) and trace["etat"] == "terminee"


def test_original_arrive_entre_temps_n_est_pas_renvoye(contexte):
    app, fake, _, _, _ = contexte
    handle = retirer_fichier(contexte)
    proposition = proposer_avec_envoi(contexte, instantane(contexte))
    fake.files[handle] = (app.config.data_dir / "photo.png").read_bytes()
    resultat = appliquer(contexte, proposition)
    assert not fake.envois_fichiers and "original_envoye" not in resultat and len(fake.transactions) == 1


def test_fichier_different_arrive_entre_temps_refuse(contexte):
    _, fake, _, _, _ = contexte
    handle = retirer_fichier(contexte)
    proposition = proposer_avec_envoi(contexte, instantane(contexte))
    fake.files[handle] = b"autre contenu"
    with pytest.raises(ProposalError, match="diffère"):
        appliquer(contexte, proposition)
    assert fake.files[handle] == b"autre contenu" and not fake.envois_fichiers and not fake.transactions
    with pytest.raises(ProposalError):
        appliquer(contexte, proposition)


def test_conflit_a_l_envoi_ne_remplace_rien(contexte):
    app, fake, _, _, _ = contexte
    handle = retirer_fichier(contexte)
    proposition = proposer_avec_envoi(contexte, instantane(contexte))
    envoyer = app.backend.client.upload_media_manquant

    def course(*args, **kwargs):  # un autre client dépose un fichier juste avant le nôtre
        fake.files[handle] = b"depot concurrent"
        return envoyer(*args, **kwargs)

    app.backend.client.upload_media_manquant = course
    with pytest.raises(ProposalError, match="rien n'a été remplacé"):
        appliquer(contexte, proposition)
    assert fake.files[handle] == b"depot concurrent" and not fake.transactions
    assert '"refusee"' in app.backend.log_path.read_text(encoding="utf-8")
    with pytest.raises(ProposalError):
        appliquer(contexte, proposition)


def test_envoi_interrompu_n_envoie_aucune_transaction(contexte, monkeypatch):
    app, fake, _, _, _ = contexte
    retirer_fichier(contexte)
    proposition = proposer_avec_envoi(contexte, instantane(contexte))

    def coupure(*args, **kwargs):
        raise GrampsError("Gramps Web injoignable (ReadTimeout)")

    monkeypatch.setattr(app.backend.client, "upload_media_manquant", coupure)
    with pytest.raises(ProposalError, match="non confirmé"):
        appliquer(contexte, proposition)
    assert not fake.transactions
    trace = app.backend.transactions()[-1]
    assert trace["etat"] == "refusee" and trace["original"]["etat"] == "non confirmé"
    assert app.backend.recover() == []


def test_original_altere_par_le_serveur_bloque_la_transaction(contexte):
    app, fake, _, _, _ = contexte
    handle = retirer_fichier(contexte)
    proposition = proposer_avec_envoi(contexte, instantane(contexte))
    envoyer = app.backend.client.upload_media_manquant

    def altere(*args, **kwargs):
        envoyer(*args, **kwargs)
        fake.files[handle] = fake.files[handle][:-1]

    app.backend.client.upload_media_manquant = altere
    with pytest.raises(ProposalError, match="diffère"):
        appliquer(contexte, proposition)
    assert not fake.transactions


def test_echec_partiel_original_envoye_puis_transaction_refusee(contexte, monkeypatch):
    app, fake, _, _, _ = contexte
    handle = retirer_fichier(contexte)
    proposition = proposer_avec_envoi(contexte, instantane(contexte))
    transaction = app.backend.client.transaction

    def refus(*args, **kwargs):
        raise GrampsError("Gramps Web transaction : HTTP 400", 400)

    monkeypatch.setattr(app.backend.client, "transaction", refus)
    with pytest.raises(ProposalError, match="L'original a été envoyé"):
        appliquer(contexte, proposition)
    assert handle in fake.files and not fake.transactions
    trace = app.backend.transactions()[-1]
    assert trace["etat"] == "refusee" and trace["original"]["etat"] == "envoyé"
    monkeypatch.setattr(app.backend.client, "transaction", transaction)
    resultat = appliquer(contexte, proposer(contexte, instantane(contexte)))  # reprise : plus aucun envoi
    assert len(fake.envois_fichiers) == 1 and len(fake.transactions) == 1 and "original_envoye" not in resultat


def test_client_refuse_un_contenu_hors_somme_avant_tout_envoi(contexte):
    app, fake, _, _, _ = contexte
    handle = retirer_fichier(contexte)
    with pytest.raises(GrampsError, match="ne correspond pas"):
        app.backend.client.upload_media_manquant(handle, b"autre", "image/png", fake.find("Media", "O8")["checksum"])
    with pytest.raises(GrampsError, match="ne correspond pas"):
        app.backend.client.upload_media_manquant(handle, b"autre", "image/png", "")
    assert not fake.envois_fichiers


def test_client_conflit_si_fichier_deja_present(contexte):
    app, fake, _, _, _ = contexte
    media = fake.find("Media", "O8")
    contenu = fake.files[media["handle"]]
    with pytest.raises(ConflictError):
        app.backend.client.upload_media_manquant(media["handle"], contenu, "image/png", media["checksum"])
    assert fake.files[media["handle"]] == contenu


def test_client_abandonne_une_lecture_plus_longue_que_prevu(contexte):
    app, fake, _, _, _ = contexte
    handle = fake.find("Media", "O8")["handle"]
    with pytest.raises(GrampsError, match="dépasse"):
        app.backend.client.empreinte_fichier_media(handle, len(fake.files[handle]) - 1)
    del fake.files[handle]
    assert app.backend.client.empreinte_fichier_media(handle, 10) is None


def lancer_cli(contexte, tmp_path, monkeypatch, reponses, accord=True):
    from genealogiste_mcp import visages_cli

    app, _, _, photo, _ = contexte
    cle = tmp_path / "cli.cle"
    visages_cli.creer_cle(cle)
    prive = tmp_path / "cli-prive"
    prive.mkdir(mode=0o700)
    monkeypatch.setattr(visages_cli, "load_config", lambda: app.config)
    monkeypatch.setattr(visages_cli, "verifier_environnement_graphique", lambda: None)
    monkeypatch.setattr(visages_cli, "creer_backend_gramps", lambda config: app.backend)
    monkeypatch.setattr(visages_cli, "analyser_media", lambda *a, **k: (photo, []))

    def revue(config, tree, registre, index, media, image, zones, **kwargs):
        enregistrer_decision(registre, photo, (1, 2, 20, 30), "I1", "accepte", "chercheur", "légende", media="O8")
        return 1

    vus = []
    monkeypatch.setattr(visages_cli, "revoir_zones", revue)
    monkeypatch.setattr(visages_cli, "confirmer_diff", lambda diff, avertissements: vus.append(avertissements) or accord)
    suite = iter(reponses)
    monkeypatch.setattr("builtins.input", lambda prompt: next(suite))
    monkeypatch.setattr(sys, "argv", ["genealogiste-visages", "--media", "O8", "--yunet", "/tmp/d",
                                     "--sface", "/tmp/r", "--registre", str(prive), "--cle", str(cle),
                                     "--seuil", "0.8", "--marge", "0.1"])
    visages_cli.main()
    return vus


def test_cli_original_absent_sans_accord_n_envoie_rien(contexte, tmp_path, monkeypatch, capsys):
    _, fake, _, _, _ = contexte
    retirer_fichier(contexte)
    vus = lancer_cli(contexte, tmp_path, monkeypatch, ["oui", "fonds autorisé", "chercheur", "oui", "oui", "oui"])
    sortie = capsys.readouterr().out
    assert "absent du serveur" in sortie and "Proposition abandonnée" in sortie
    assert not vus and not fake.envois_fichiers and not fake.transactions


def test_cli_original_absent_envoye_apres_deux_accords(contexte, tmp_path, monkeypatch, capsys):
    app, fake, _, _, _ = contexte
    handle = retirer_fichier(contexte)
    vus = lancer_cli(contexte, tmp_path, monkeypatch, ["oui", "fonds autorisé", "chercheur", "oui", "oui", "ENVOYER"])
    sortie = capsys.readouterr().out
    assert vus and vus[0][0].startswith("ENVOI DE L'ORIGINAL")
    assert "Modification appliquée" in sortie and "relu identique" in sortie
    assert fake.files[handle] == (app.config.data_dir / "photo.png").read_bytes()
    assert len(fake.envois_fichiers) == 1 and len(fake.transactions) == 1


def test_cli_diff_refuse_annule_le_jeton_et_n_envoie_rien(contexte, tmp_path, monkeypatch, capsys):
    app, fake, _, _, _ = contexte
    retirer_fichier(contexte)
    vus = lancer_cli(contexte, tmp_path, monkeypatch, ["oui", "fonds autorisé", "chercheur", "oui", "oui", "ENVOYER"],
                     accord=False)
    assert vus and "Proposition non appliquée" in capsys.readouterr().out
    assert not app.backend.pending() and not fake.envois_fichiers and not fake.transactions
