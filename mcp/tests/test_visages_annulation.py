"""Révocation d'un lien écrit par le parcours des visages, puis rejeu (#453). Backend fichier et faux Gramps Web.

Le lien se retire par le parcours ordinaire (`propose_undo` puis `apply`) : ces essais vérifient qu'il disparaît
seul, que les régions et liens préexistants restent intacts, que le registre garde l'historique et qu'un rejeu ne
crée aucun doublon.
"""

import hashlib

import pytest
from cryptography.fernet import Fernet
from gramps_fake import URL, FakeGrampsWeb
from PIL import Image
from test_gramps_backend import make_app, seed
from visages_faux import isolation_disponible

from genealogiste_mcp import server
from genealogiste_mcp.models import Media
from genealogiste_mcp.tree.proposals import ProposalError, Proposals
from genealogiste_mcp.visages import charger_photo
from genealogiste_mcp.visages_git import TreeStoreSansReseau
from genealogiste_mcp.visages_gramps import (
    appliquer_rattachement_gramps,
    obtenir_instantane,
    proposer_rattachement_gramps,
)
from genealogiste_mcp.visages_rattachement import appliquer_rattachement, proposer_rattachement
from genealogiste_mcp.visages_registre import Registre
from genealogiste_mcp.visages_revue import enregistrer_decision

CADRE = (1, 2, 20, 30)
REGION = "1 OBJE @O1@\n2 CROP\n3 TOP 10\n3 LEFT 5\n"  # sous la source S1 : conservée telle quelle


def nouveau_registre(tmp_path) -> Registre:
    prive = tmp_path / "registre-prive"
    prive.mkdir(mode=0o700)
    return Registre(prive, "a" * 64, Fernet.generate_key())


def chaine(registre: Registre, zone: str, personne: str = "I1") -> list:
    return [d for d in registre.historique() if (d.zone, d.personne) == (zone, personne)]


# ---------------------------------------------------------------------------------------------- backend fichier

@pytest.fixture
def fichier(app_famille, tmp_path):
    """Arbre où I1 porte déjà un autre média, I2 un lien simple vers le cliché et S1 une région (CROP) sur lui."""
    if not isolation_disponible():
        pytest.skip("espaces réseau Linux indisponibles")
    app = app_famille
    for nom in ("photo.png", "autre.png"):
        Image.new("RGB", (40, 50)).save(app.config.data_dir / nom)
    arbre = app.store.load()
    arbre.medias["O1"] = Media(id="O1", fichier="photo.png")
    arbre.medias["O2"] = Media(id="O2", fichier="autre.png")
    arbre.personnes["I1"].medias.append("O2")
    arbre.personnes["I2"].medias.append("O1")
    app.store.write(arbre)
    texte = app.store.text()
    assert "0 @S1@ SOUR\n" in texte
    app.store.write_text(texte.replace("0 @S1@ SOUR\n", "0 @S1@ SOUR\n" + REGION))
    app.store.write(app.store.load())  # normalisation par l'écrivain
    assert REGION in app.store.text()
    app.store.commit("médias, lien et région préexistants")
    app.proposals = Proposals(TreeStoreSansReseau(app.config.data_dir), app.config.proposals_dir,
                              app.config.exiger_source, app.config.media_reference)
    app.backend = app.proposals
    registre = nouveau_registre(tmp_path)
    photo = charger_photo(list(app.config.media_racines), "photo.png")
    zone = enregistrer_decision(registre, photo, CADRE, "I1", "accepte", "chercheur", "légende", media="O1")
    return app, registre, photo, zone


def rattacher_fichier(contexte) -> dict:
    app, registre, _, zone = contexte
    proposition = proposer_rattachement(app.config, app.proposals, registre, "O1", [(zone, "I1")],
                                        droits_confirmes=True, justification_inconnus="fonds autorisé",
                                        justification="identification vérifiée")
    resultat = appliquer_rattachement(app.config, app.proposals, registre, proposition["jeton"], accord=True)
    assert resultat["ecrit"] and "provenance_erreur" not in resultat
    return resultat


def verifier_reste_fichier(app) -> None:
    arbre = app.store.load()
    assert arbre.personnes["I2"].medias == ["O1"]
    assert "O2" in arbre.personnes["I1"].medias
    assert app.store.text().count(REGION) == 1
    assert set(arbre.medias) >= {"O1", "O2"}


@pytest.mark.parametrize("ordinaire", [False, True], ids=["parcours-isole", "serveur-ordinaire"])
def test_fichier_annulation_puis_rejeu(fichier, ordinaire):
    app, registre, photo, zone = fichier
    avant = app.store.text()
    premier = rattacher_fichier(fichier)
    assert app.store.load().personnes["I1"].medias == ["O2", "O1"]
    reference = registre.choix_actuel(zone, photo.empreinte, "I1").commit
    assert reference == premier["commit"]

    if ordinaire:  # annulation par le serveur MCP habituel, dont le Git n'est pas isolé
        app.backend = Proposals(app.store, app.config.proposals_dir, app.config.exiger_source,
                                app.config.media_reference)
    annulation = server.arbre_annuler_modification(reference)
    assert "erreur" not in annulation and annulation["fichiers_annules"] == ["arbre.ged"]
    assert app.store.load().personnes["I1"].medias == ["O2", "O1"]  # rien avant l'accord
    resultat = server.arbre_appliquer(annulation["jeton"])
    assert resultat.get("ecrit"), resultat
    app.backend = app.proposals

    assert app.store.text() == avant  # le lien seul a disparu
    assert app.store.load().personnes["I1"].medias == ["O2"]
    verifier_reste_fichier(app)
    historique = chaine(registre, zone)
    assert [d.choix for d in historique] == ["accepte", "accepte"]  # l'annulation ne touche pas le registre
    assert [d.commit for d in historique] == ["", reference]

    second = rattacher_fichier(fichier)  # rejeu : la décision est toujours acceptée
    assert second["commit"] != reference
    assert app.store.load().personnes["I1"].medias.count("O1") == 1
    assert app.store.text().count("1 OBJE @O1@\n") == 3  # I1, I2 et la région de S1 : aucun doublon
    verifier_reste_fichier(app)
    assert [d.commit for d in chaine(registre, zone)] == ["", reference, second["commit"]]


def test_fichier_rejeu_direct_sans_doublon(fichier):
    app, registre, _, zone = fichier
    rattacher_fichier(fichier)
    texte = app.store.text()
    with pytest.raises(ProposalError, match="ne modifie rien"):
        rattacher_fichier(fichier)
    assert app.store.text() == texte and app.proposals.pending() == []
    assert len(chaine(registre, zone)) == 2


def test_fichier_annulation_deux_fois_refusee_sans_effet(fichier):
    app, registre, photo, zone = fichier
    rattacher_fichier(fichier)
    reference = registre.choix_actuel(zone, photo.empreinte, "I1").commit
    premiere = app.proposals.propose_undo(reference)
    seconde = app.proposals.propose_undo(reference)
    assert app.proposals.apply(premiere["jeton"])["ecrit"]
    texte = app.store.text()
    with pytest.raises(ProposalError, match="changé"):
        app.proposals.apply(seconde["jeton"])
    assert app.store.text() == texte
    verifier_reste_fichier(app)


# ------------------------------------------------------------------------------------------- faux Gramps Web

@pytest.fixture
def gramps(tmp_path, tree):
    """I1 porte déjà une région (rect) sur un autre média, I2 un lien simple et I3 une région sur le cliché."""
    with FakeGrampsWeb(tree="arbre-test") as fake:
        tree.medias["O8"] = Media(id="O8", fichier="photo.png", format="image/png")
        tree.personnes["I2"].medias.append("O8")
        seed(fake, tree)
        app = make_app(tmp_path, notes_auto="false")
        chemin = app.config.data_dir / "photo.png"
        Image.new("RGB", (40, 50), "white").save(chemin)
        media = fake.find("Media", "O8")
        media["checksum"] = hashlib.md5(chemin.read_bytes()).hexdigest()
        fake.files[media["handle"]] = chemin.read_bytes()
        autre = {**media, "gramps_id": "O9", "handle": "media-autre"}
        fake.put(autre)

        def region(ref: str, rect: list[int]) -> dict:
            return {"_class": "MediaRef", "private": False, "citation_list": [], "note_list": [], "ref": ref,
                    "attribute_list": [], "rect": rect}

        fake.find("Person", "I1")["media_list"].append(region("media-autre", [10, 20, 50, 60]))
        fake.find("Person", "I3")["media_list"].append(region(media["handle"], [5, 5, 40, 45]))
        registre = nouveau_registre(tmp_path)
        photo = charger_photo(list(app.config.media_racines), "photo.png")
        zone = enregistrer_decision(registre, photo, CADRE, "I1", "accepte", "chercheur", "légende", media="O8")
        yield app, fake, registre, photo, zone
        server.set_app(None)


def rattacher_gramps(contexte) -> dict:
    app, _, registre, _, zone = contexte
    instantane = obtenir_instantane(app.config, app.backend, destination_confirmee=URL, accord_lecture=True)
    proposition = proposer_rattachement_gramps(app.config, app.backend, instantane, registre, "O8", [(zone, "I1")],
                                               droits_confirmes=True, justification_inconnus="fonds autorisé",
                                               justification="identification vérifiée", destination_confirmee=URL)
    resultat = appliquer_rattachement_gramps(app.config, app.backend, registre, proposition["jeton"],
                                             destination_confirmee=URL, accord=True)
    assert resultat["transaction"] and "provenance_erreur" not in resultat
    return resultat


def liens(fake, personne: str) -> list[tuple[str, list]]:
    return [(ref["ref"], list(ref.get("rect") or [])) for ref in fake.find("Person", personne)["media_list"]]


def test_gramps_annulation_puis_rejeu(gramps):
    app, fake, registre, photo, zone = gramps
    cliche = fake.find("Media", "O8")["handle"]
    autres = {gid: liens(fake, gid) for gid in ("I2", "I3")}
    assert liens(fake, "I1") == [("media-autre", [10, 20, 50, 60])] and (cliche, []) in autres["I2"]
    assert autres["I3"] == [(cliche, [5, 5, 40, 45])]
    media_avant = {k: v for k, v in fake.find("Media", "O8").items() if k != "change"}

    premier = rattacher_gramps(gramps)
    assert liens(fake, "I1") == [("media-autre", [10, 20, 50, 60]), (cliche, [])]
    reference = registre.choix_actuel(zone, photo.empreinte, "I1").transaction
    assert reference == premier["transaction"] and len(fake.transactions) == 1

    annulation = server.arbre_annuler_modification(reference)
    assert "erreur" not in annulation and len(fake.transactions) == 1  # rien avant l'accord
    resultat = server.arbre_appliquer(annulation["jeton"])
    assert resultat.get("annule") == reference, resultat
    assert len(fake.transactions) == 2 and not fake.envois_fichiers

    assert liens(fake, "I1") == [("media-autre", [10, 20, 50, 60])]  # le lien seul a disparu, la région reste
    assert {gid: liens(fake, gid) for gid in ("I2", "I3")} == autres
    assert {k: v for k, v in fake.find("Media", "O8").items() if k != "change"} == media_avant
    assert cliche in fake.files  # l'annulation ne retire pas le fichier
    historique = chaine(registre, zone)
    assert [d.choix for d in historique] == ["accepte", "accepte"]
    assert [d.transaction for d in historique] == ["", reference]
    assert "déjà été annulée" in server.arbre_annuler_modification(reference)["erreur"]

    second = rattacher_gramps(gramps)  # rejeu sur un instantané relu après l'annulation
    assert second["transaction"] != reference and len(fake.transactions) == 3
    assert liens(fake, "I1") == [("media-autre", [10, 20, 50, 60]), (cliche, [])]
    assert {gid: liens(fake, gid) for gid in ("I2", "I3")} == autres
    assert [d.transaction for d in chaine(registre, zone)] == ["", reference, second["transaction"]]


def test_gramps_rejeu_direct_sans_doublon(gramps):
    app, fake, registre, _, zone = gramps
    cliche = fake.find("Media", "O8")["handle"]
    rattacher_gramps(gramps)
    with pytest.raises(ProposalError, match="ne modifie rien"):
        rattacher_gramps(gramps)
    assert len(fake.transactions) == 1 and app.backend.pending() == []
    assert [ref for ref, _ in liens(fake, "I1")].count(cliche) == 1
    assert len(chaine(registre, zone)) == 2


REGION_PERSONNE = "1 OBJE @O1@\n2 CROP\n3 TOP 20\n3 LEFT 15\n3 HEIGHT 30\n3 WIDTH 25\n"


def test_fichier_region_portee_par_une_personne_intacte_apres_rattachement_et_annulation(fichier):
    """Une région déjà tracée sur le cliché pour une autre personne traverse rattachement et annulation."""
    app, registre, photo, zone = fichier
    texte = app.store.text()
    assert texte.count("0 @I3@ INDI\n") == 1
    app.store.write_text(texte.replace("0 @I3@ INDI\n", "0 @I3@ INDI\n" + REGION_PERSONNE))
    app.store.write(app.store.load())
    assert app.store.text().count(REGION_PERSONNE) == 1
    app.store.commit("région préexistante sur une personne")

    premier = rattacher_fichier(fichier)
    assert app.store.text().count(REGION_PERSONNE) == 1 and app.store.text().count(REGION) == 1
    assert app.store.load().personnes["I1"].medias == ["O2", "O1"]
    annulation = server.arbre_annuler_modification(premier["commit"])
    assert server.arbre_appliquer(annulation["jeton"]).get("ecrit")
    assert app.store.text().count(REGION_PERSONNE) == 1 and app.store.text().count(REGION) == 1
    assert app.store.load().personnes["I1"].medias == ["O2"]


def test_fichier_personne_deja_liee_par_une_region_aucun_second_lien(fichier):
    """La personne identifiée porte déjà le cliché avec une région : le rattachement n'ajoute pas de doublon."""
    app, registre, photo, zone = fichier
    texte = app.store.text()
    app.store.write_text(texte.replace("0 @I1@ INDI\n", "0 @I1@ INDI\n" + REGION_PERSONNE))
    app.store.write(app.store.load())
    app.store.commit("région préexistante sur la personne identifiée")
    avant = app.store.text()
    with pytest.raises(ProposalError):
        proposer_rattachement(app.config, app.proposals, registre, "O1", [(zone, "I1")], droits_confirmes=True,
                              justification_inconnus="fonds autorisé", justification="identification vérifiée")
    assert app.store.text() == avant and avant.count(REGION_PERSONNE) == 1


# ------------------------------------------------------------------------------- annulation inscrite au registre

def lancer_revocation(monkeypatch, config, registre, reference, reponses):
    import sys

    from genealogiste_mcp import visages_cli

    cle = registre._dossier.parent / "cle-revocation"  # jamais lue : le registre de test est fourni tel quel
    monkeypatch.setattr(visages_cli, "load_config", lambda: config)
    monkeypatch.setattr(visages_cli, "lire_cle", lambda chemin: b"")
    monkeypatch.setattr(visages_cli, "Registre", lambda *a: registre)
    suite = iter(reponses)
    monkeypatch.setattr("builtins.input", lambda prompt: next(suite))
    monkeypatch.setattr(sys, "argv", ["revoquer", "--registre", str(registre._dossier), "--cle", str(cle),
                                     "--reference", reference])
    return visages_cli.revoquer_main


def test_fichier_annulation_inscrite_au_registre(fichier, monkeypatch, capsys):
    app, registre, photo, zone = fichier
    premier = rattacher_fichier(fichier)
    annulation = server.arbre_annuler_modification(premier["commit"])
    assert server.arbre_appliquer(annulation["jeton"]).get("ecrit")
    arbre_avant = app.store.text()

    with pytest.raises(SystemExit, match="annulée"):
        lancer_revocation(monkeypatch, app.config, registre, premier["commit"], ["chercheur", "non"])()
    assert registre.choix_actuel(zone, photo.empreinte, "I1").choix == "accepte"

    lancer_revocation(monkeypatch, app.config, registre, premier["commit"], ["chercheur", "REVOQUER"])()
    actuelle = registre.choix_actuel(zone, photo.empreinte, "I1")
    assert (actuelle.choix, actuelle.commit, actuelle.auteur) == ("indetermine", "", "chercheur")
    assert premier["commit"] in actuelle.justification
    assert [d.commit for d in chaine(registre, zone)].count(premier["commit"]) == 1  # historique conservé
    assert app.store.text() == arbre_avant
    assert "1 identification(s)" in capsys.readouterr().out
    # La décision n'est plus proposée au rattachement tant qu'une revue ne l'a pas acceptée de nouveau.
    with pytest.raises(ValueError, match="pas acceptée"):
        proposer_rattachement(app.config, app.proposals, registre, "O1", [(zone, "I1")], droits_confirmes=True,
                              justification_inconnus="fonds autorisé", justification="rejeu")
    # Rejouée, la commande ne trouve plus rien ; une référence inconnue non plus.
    assert registre.noter_annulation(premier["commit"], "chercheur") == 0
    assert registre.noter_annulation("inconnue", "chercheur") == 0
    enregistrer_decision(registre, photo, CADRE, "I1", "accepte", "chercheur", "revue de nouveau", media="O1")
    assert rattacher_fichier(fichier)["commit"] != premier["commit"]


def test_annulation_au_registre_exige_reference_et_auteur(tmp_path):
    registre = nouveau_registre(tmp_path)
    for reference, auteur in (("", "chercheur"), ("abc", " ")):
        with pytest.raises(ValueError, match="requis"):
            registre.noter_annulation(reference, auteur)


def test_annulation_au_registre_par_transaction_gramps(tmp_path):
    registre = nouveau_registre(tmp_path)
    Image.new("RGB", (40, 50)).save(tmp_path / "photo.png")
    photo = charger_photo([tmp_path], "photo.png")
    zone = enregistrer_decision(registre, photo, CADRE, "I1", "accepte", "chercheur", "légende", media="O1")
    autre = enregistrer_decision(registre, photo, (22, 2, 10, 10), "I2", "accepte", "chercheur", "légende", media="O1")
    registre.noter_transaction([(zone, "I1")], photo.empreinte, "O1", "tx-1")
    registre.noter_transaction([(autre, "I2")], photo.empreinte, "O1", "tx-2")
    assert registre.noter_annulation("tx-1", "chercheuse") == 1
    assert registre.choix_actuel(zone, photo.empreinte, "I1").choix == "indetermine"
    reste = registre.choix_actuel(autre, photo.empreinte, "I2")
    assert (reste.choix, reste.transaction) == ("accepte", "tx-2")
