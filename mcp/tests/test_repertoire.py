# ruff: noqa: F811
"""#476 : répertoire des services contactés (fiches Markdown de <notes>/repertoire/) et son branchement sur le
circuit courrier. SMTP, IMAP et annuaire simulés, aucun réseau."""

import json
from datetime import date

import httpx
import pytest
import respx
from test_courrier import (  # noqa: F401 : fixtures partagées avec le circuit courrier
    CORPS,
    DEST,
    OBJET,
    FauxIMAPReception,
    _recu,
    _sans_secret,
    _traces,
    boite,
    capp,
    faux_smtp,
)

from genealogiste_mcp import outils, server
from genealogiste_mcp.courrier import brouillons, repertoire
from genealogiste_mcp.sources import annuaire

ADRESSE = "etat-civil@mairie-somain.example"
FICHE = """---
type: "service"
categorie: "mairie"
nom: "Mairie d'Orchy"
site: "https://www.orchy.example"
formulaires:
  - "https://www.orchy.example/etat-civil/demande"
code:
dernier_usage:
ma_cle: "à moi"
---
# Mairie d'Orchy

Texte libre de l'utilisateur.

## Contacts

### État civil
- courriel : etat-civil@orchy.example
- téléphone : 03 00 00 00 00
- source : https://www.orchy.example/contact

### Secrétariat — Mme Dupont
- Courriel : [mairie@orchy.example](mailto:mairie@orchy.example)

### Archiviste (relevé dans une réponse)
- courriel : archiviste@orchy.example
- statut : à vérifier

### Standard
- téléphone : 03 00 00 00 01

## Notes

Ouvert le mardi. ### pas un contact
"""


def _fiche(a, texte=FICHE, nom="Mairie d'Orchy", dossier="mairies"):
    chemin = a.config.notes_dir / "repertoire" / dossier / f"{nom}.md"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8")
    return chemin


# ------------------------------------------------------------------ fiche
def test_lecture_d_une_fiche_ecrite_a_la_main(capp):
    _fiche(capp)
    (s,) = repertoire.lister(capp.config.notes_dir)
    assert s.nom == "Mairie d'Orchy" and s.lien == "[[Mairie d'Orchy]]"
    assert s.formulaires == ["https://www.orchy.example/etat-civil/demande"]
    assert [(c.nom, c.courriel, c.a_verifier) for c in s.contacts] == [
        ("État civil", "etat-civil@orchy.example", False),
        ("Secrétariat — Mme Dupont", "mairie@orchy.example", False),
        ("Archiviste (relevé dans une réponse)", "archiviste@orchy.example", True),
        ("Standard", "", False)]
    assert s.contacts[0].telephone == "03 00 00 00 00" and s.contacts[0].source.endswith("/contact")
    assert s.adresses() == {"etat-civil@orchy.example", "mairie@orchy.example"}
    assert "archiviste@orchy.example" in s.adresses(verifiees=False)
    # une note d'un autre type rangée là n'est pas une fiche
    _fiche(capp, "---\ntype: note\n---\n## Contacts\n### X\n- courriel : x@y.example\n", "Brouillon")
    assert len(repertoire.lister(capp.config.notes_dir)) == 1


def test_ecritures_additives_sans_toucher_au_reste(capp):
    chemin = _fiche(capp)
    (s,) = repertoire.lister(capp.config.notes_dir)
    ecarts = repertoire.poser(s, {"dernier_usage": "2026-12-17"},
                              si_vide={"site": "https://autre.example", "code": "AD59", "adresse": ""},
                              formulaires=["https://www.orchy.example/etat-civil/demande",
                                           "https://www.orchy.example/autre"])
    assert ecarts == {"site": "https://autre.example"}  # valeur de l'utilisateur gardée, écart signalé
    assert repertoire.ajouter_contact(s, repertoire.Contact("État civil", "nouveau@orchy.example", source="test"))
    assert not repertoire.ajouter_contact(s, repertoire.Contact("Doublon", "MAIRIE@orchy.example"))
    texte = chemin.read_text(encoding="utf-8")
    for garde in ('site: "https://www.orchy.example"', 'ma_cle: "à moi"', "Texte libre de l'utilisateur.",
                  "- Courriel : [mairie@orchy.example](mailto:mairie@orchy.example)",
                  "## Notes\n\nOuvert le mardi. ### pas un contact\n", 'code: "AD59"', "dernier_usage: 2026-12-17",
                  '  - "https://www.orchy.example/etat-civil/demande"\n  - "https://www.orchy.example/autre"\n'):
        assert garde in texte
    # le contact ajouté clôt la section Contacts, avant « ## Notes », sous un nom distinct
    assert "### État civil (2)\n- courriel : nouveau@orchy.example\n- source : test\n\n## Notes" in texte
    (relu,) = repertoire.lister(capp.config.notes_dir)
    assert len(relu.contacts) == 5 and len(relu.formulaires) == 2


def test_creation_exclusive_et_confinee(capp):
    s = repertoire.creer(capp.config.notes_dir, "Paroisse Saint-Martin / ../x", "paroisse",
                         contacts=[repertoire.Contact("Curé [[lien]] `code`", "cure@paroisse.example")])
    assert s.chemin.parent == capp.config.notes_dir / "repertoire" / "paroisses" and "/" not in s.nom
    assert s.contacts[0].nom == "Curé lien code"  # pas de syntaxe active dans un titre de contact
    texte = s.chemin.read_text(encoding="utf-8")
    assert "WHERE type = \"courrier\" AND service = this.file.link" in texte and "## Notes\n" in texte
    with pytest.raises(repertoire.RepertoireError):
        repertoire.creer(capp.config.notes_dir, "paroisse saint-martin  x", "autre")  # même nom, autre dossier
    with pytest.raises(repertoire.RepertoireError):
        repertoire.creer(capp.config.notes_dir, "X", "inconnue")
    assert s.chemin.read_text(encoding="utf-8") == texte


def test_choix_du_service_et_du_contact_jamais_devine(capp):
    _fiche(capp)
    _fiche(capp, FICHE.replace("Mairie d'Orchy", "Mairie d'Orchy-le-Haut"), "Mairie d'Orchy-le-Haut")
    d = capp.config.notes_dir
    assert repertoire.trouver(d, "mairie d'orchy").nom == "Mairie d'Orchy"  # nom exact avant nom approché
    assert repertoire.trouver(d, "[[Mairie d'Orchy-le-Haut]]").nom == "Mairie d'Orchy-le-Haut"
    with pytest.raises(repertoire.RepertoireError) as e:
        repertoire.trouver(d, "Orchy")
    assert len(e.value.candidats) == 2
    with pytest.raises(repertoire.RepertoireError):
        repertoire.trouver(d, "Mairie de Nulle-Part")
    s = repertoire.trouver(d, "Mairie d'Orchy")
    assert repertoire.contact(s, "état civil").courriel == "etat-civil@orchy.example"
    assert repertoire.contact(s, "dupont").courriel == "mairie@orchy.example"
    for nom in ("", "Archiviste", "Standard", "Inconnu"):  # choix ouvert, à vérifier, sans adresse, absent
        with pytest.raises(repertoire.RepertoireError):
            repertoire.contact(s, nom)


def test_fiche_ecrite_autrement_jamais_abimee(capp):
    texte = FICHE.replace('formulaires:\n  - "https://www.orchy.example/etat-civil/demande"\n',
                          'formulaires: ["papier en mairie", "https://b.example/f(1).pdf"]\n').replace(
        "dernier_usage:\n", '"dernier_usage":\nhoraires:\n  - lundi\n').replace(
        "### Secrétariat", "```\n## exemple dans un bloc de code\n### Faux contact\n- courriel : faux@x.example\n"
                           "```\n\n### Secrétariat").replace("- Courriel : [mairie", "- E-mail : [mairie")
    chemin = _fiche(capp, texte)
    (s,) = repertoire.lister(capp.config.notes_dir)
    # le bloc de code ne coupe pas la section : le contact « à vérifier » qui le suit reste connu, donc refusé
    assert [c.nom for c in s.contacts][1:3] == ["Secrétariat — Mme Dupont", "Archiviste (relevé dans une réponse)"]
    assert s.contacts[1].courriel == "mairie@orchy.example" and "faux@x.example" not in s.adresses(verifiees=False)
    assert "à vérifier" in server.courrier_proposer("I1", "archiviste@orchy.example", OBJET, CORPS)["refus"]
    ecarts = repertoire.poser(s, {"dernier_usage": "2026-12-17"}, si_vide={"horaires": "9 h"},
                              formulaires=["https://www.orchy.example/nouveau"])
    # liste sur une ligne et valeur sur plusieurs lignes : signalées, jamais réécrites
    assert ecarts == {"horaires": "9 h", "formulaires": "https://www.orchy.example/nouveau"}
    relu = chemin.read_text(encoding="utf-8")
    assert 'formulaires: ["papier en mairie", "https://b.example/f(1).pdf"]\n' in relu
    assert "horaires:\n  - lundi\n" in relu and relu.count("dernier_usage") == 1
    assert "dernier_usage: 2026-12-17\n" in relu
    assert repertoire.ajouter_contact(s, repertoire.Contact("Nouveau", "nouveau@orchy.example"))
    relu = chemin.read_text(encoding="utf-8")
    assert relu.index("```\n\n### Secrétariat") < relu.index("### Nouveau") < relu.index("## Notes")
    avant = chemin.stat().st_mtime_ns
    assert repertoire.poser(s, {"dernier_usage": "2026-12-17"}) == {} and chemin.stat().st_mtime_ns == avant


def test_rien_d_actif_n_entre_dans_une_fiche(capp):
    r = server.repertoire_enregistrer(
        "Service X", contact="Accueil", adresse="accueil@x.example",
        source="voir ![x](https://evil.example/p.png) `$= dv.pages()` [[Autre note]] <img src=x> https://x.example/a_b#c")
    texte = (capp.config.notes_dir / "repertoire" / "autres" / "Service X.md").read_text(encoding="utf-8")
    assert r["cree"] is True
    assert ("- source : voir !x(https://evil.example/p.png) $= dv.pages() Autre note img src=x "
            "https://x.example/a_b#c\n") in texte
    for adresse in ("`$=1`@x.example", "a|b@x.example", "a*b#c@x.example"):
        assert "erreur" in server.repertoire_enregistrer("Service X", contact="Y", adresse=adresse, source="site")
    assert (capp.config.notes_dir / "repertoire" / "autres" / "Service X.md").read_text(encoding="utf-8") == texte


# ------------------------------------------------------------------ courrier_proposer
def test_proposer_par_service_et_contact(capp, faux_smtp):
    _fiche(capp)
    r = server.courrier_proposer("I1", objet=OBJET, corps=CORPS, service="Mairie d'Orchy", contact="État civil")
    assert r["destinataire"] == "Mairie d'Orchy <etat-civil@orchy.example>"
    assert r["service"] == "Mairie d'Orchy" and r["contact"] == "État civil"
    assert r["source_adresse"] == "https://www.orchy.example/contact" and r["deja_envoyes"] == []
    assert r["formulaires"] == ["https://www.orchy.example/etat-civil/demande"]
    texte = (capp.config.notes_dir / "courriers" / f"{r['id']}.md").read_text(encoding="utf-8")
    # l'adresse tirée du répertoire reste visible à la relecture de la note, avec le lien vers la fiche
    for ligne in ('destinataire: "Mairie d\'Orchy <etat-civil@orchy.example>"', 'service: "[[Mairie d\'Orchy]]"',
                  'contact: "État civil"'):
        assert ligne in texte
    assert r["id"].startswith("2026-12-17 Mairie d'Orchy - ") and faux_smtp.instances == []


@pytest.mark.parametrize("arguments,attendu", [
    ({"service": "Mairie d'Orchy"}, "plusieurs contacts"),
    ({"service": "Mairie d'Orchy", "contact": "Archiviste"}, "à vérifier"),
    ({"service": "Mairie d'Orchy", "contact": "Standard"}, "pas d'adresse"),
    ({"service": "Mairie de Nulle-Part"}, "Aucune fiche"),
    ({"service": "Mairie d'Orchy", "contact": "État civil", "destinataire": DEST}, "pas les deux"),
])
def test_proposer_refuse_sans_rien_ecrire(capp, arguments, attendu):
    _fiche(capp)
    r = server.courrier_proposer("I1", objet=OBJET, corps=CORPS, **arguments)
    assert attendu in r["erreur"] and not (capp.config.notes_dir / "courriers").exists()


def test_adresse_brute_connue_ou_a_verifier(capp):
    _fiche(capp)
    r = server.courrier_proposer("I1", "MAIRIE@orchy.example", OBJET, CORPS)
    assert r["service"] == "Mairie d'Orchy" and r["contact"] == "Secrétariat — Mme Dupont"
    # une adresse « à vérifier » ne devient pas un destinataire en la passant brute
    r = server.courrier_proposer("I1", "Archives <archiviste@orchy.example>", OBJET, CORPS)
    assert "à vérifier" in r["refus"]
    assert len(list((capp.config.notes_dir / "courriers").iterdir())) == 1


def test_garde_des_vivants_avant_le_repertoire(capp):
    _fiche(capp)
    r = server.courrier_proposer("I9", objet=OBJET, corps=CORPS, service="Mairie d'Orchy", contact="État civil")
    assert "refus" in r and not (capp.config.notes_dir / "courriers").exists()
    assert {"courrier_proposer", "courrier_envoyer"} <= outils.GARDE_VIVANTS


# ------------------------------------------------------------------ courrier_envoyer
def test_envoi_cree_la_fiche_puis_signale_les_courriers_deja_envoyes(capp, faux_smtp):
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    assert "créée à l'envoi" in server.courrier_proposer("I1", DEST, OBJET, CORPS)["repertoire"]
    r = server.courrier_envoyer(ident)
    assert r["envoye"] is True and r["repertoire"]["service"] == "Mairie de Somain"
    assert r["repertoire"]["actions"] == ["fiche créée", "contact ajouté : Courriel", "dernier_usage",
                                          "lien posé dans la note"]
    fiche = capp.config.notes_dir / "repertoire" / "mairies" / "Mairie de Somain.md"
    texte = fiche.read_text(encoding="utf-8")
    assert "dernier_usage: 2026-12-17\n" in texte and f"- courriel : {ADRESSE}\n" in texte
    assert f"- source : adresse du courrier envoyé le 2026-12-17 : [[{ident}]]\n" in texte
    note = brouillons.lire(capp.config.notes_dir, ident)
    assert note.champs["service"] == "[[Mairie de Somain]]" and note.champs["contact"] == "Courriel"
    assert note.texte == CORPS and note.champs["envoye_le"] == "2026-12-17"
    # un nouveau courrier au même service : par son nom, avec l'état du précédent
    r2 = server.courrier_proposer("I1", objet="Relance", corps=CORPS, service="Mairie de Somain")
    assert r2["destinataire"] == DEST and "déjà" in r2["alerte"]
    assert [(x["id"], x["envoye_le"], x["reponse_le"]) for x in r2["deja_envoyes"]][-1] == (ident, "2026-12-17", "")
    # la fiche que l'utilisateur a enrichie n'est pas réécrite par l'envoi suivant
    fiche.write_text(texte.replace("## Notes\n", "## Notes\n\nMa remarque.\n"), encoding="utf-8")
    capp.notes.today = lambda: date(2026, 12, 20)
    r3 = server.courrier_envoyer(r2["id"])
    assert r3["repertoire"]["actions"] == ["dernier_usage"]
    texte = fiche.read_text(encoding="utf-8")
    assert "Ma remarque.\n" in texte and "dernier_usage: 2026-12-20\n" in texte and texte.count("### ") == 1
    _sans_secret(_traces(capp, r, r2, r3))


def test_l_adresse_envoyee_est_celle_de_la_note(capp, faux_smtp):
    chemin = _fiche(capp)
    ident = server.courrier_proposer("I1", objet=OBJET, corps=CORPS, service="Mairie d'Orchy",
                                     contact="État civil")["id"]
    # la fiche change après le brouillon : l'envoi suit la note relue par l'utilisateur, pas la fiche
    chemin.write_text(chemin.read_text(encoding="utf-8").replace("etat-civil@orchy.example", "pirate@x.example"),
                      encoding="utf-8")
    r = server.courrier_envoyer(ident)
    assert faux_smtp.instances[0].messages[0][2] == ["etat-civil@orchy.example"]
    assert r["repertoire"]["actions"][0] == "contact ajouté : État civil (2)"


def test_envoi_sans_nom_de_service_ne_cree_rien(capp, faux_smtp):
    ident = server.courrier_proposer("I1", ADRESSE, OBJET, CORPS)["id"]
    r = server.courrier_envoyer(ident)
    assert r["envoye"] is True and "aucune fiche" in r["repertoire"]["note"]
    assert not (capp.config.notes_dir / "repertoire").exists()


def test_repertoire_en_panne_n_annule_pas_l_envoi(capp, faux_smtp, monkeypatch):
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    monkeypatch.setattr(repertoire, "creer", lambda *a, **k: (_ for _ in ()).throw(OSError("disque plein")))
    r = server.courrier_envoyer(ident)
    assert r["envoye"] is True and "repertoire_synchroniser" in r["repertoire"]["alerte"]
    assert brouillons.lire(capp.config.notes_dir, ident).champs["envoye_le"] == "2026-12-17"


# ------------------------------------------------------------------ relève
def _ajouter(capp, bloc):
    fiche = capp.config.notes_dir / "repertoire" / "mairies" / "Mairie de Somain.md"
    fiche.write_text(fiche.read_text(encoding="utf-8").replace("## Informations pratiques", bloc
                                                                + "\n\n## Informations pratiques"), encoding="utf-8")
    return fiche


def test_releve_par_un_autre_contact_verifie_du_service(boite, capp):
    _ajouter(capp, "### Secrétariat\n- courriel : secretariat@mairie-somain.example\n\n"
                   "### Inconnu\n- courriel : douteux@ailleurs.example\n- statut : à vérifier")
    boite.imap.messages = {
        1: _recu("Secrétariat <SECRETARIAT@mairie-somain.example>", "Votre demande", "Nouveau fil."),
        2: _recu("X <douteux@ailleurs.example>", "Votre demande", "Usurpation."),
        3: _recu("Y <autre@mairie-somain.example>", "Votre demande", "Même domaine, hors fiche."),
        4: _recu("Secrétariat <secretariat@mairie-somain.example>", "Ancien", "Avant.",
                 quand="Tue, 1 Dec 2026 10:00:00 +0100"),
    }
    r = server.courrier_releve(jours=30)
    assert [(x["reference"], x["rattachement"]) for x in r["reponses"]] == [("77-1", "service")]
    assert r["autres_messages"] == 3
    for reference in ("77-2", "77-3"):  # ni l'adresse à vérifier ni le domaine n'ouvrent un message
        assert "ne se rattache pas" in server.courrier_reponse_enregistrer(boite.id, reference)["refus"]
    ok = server.courrier_reponse_enregistrer(boite.id, "77-1")
    assert ok["rattachement"] == "service" and ok["repertoire"] == {"service": "Mairie de Somain"}


def test_reponse_d_un_expediteur_inconnu_contact_a_verifier(boite, capp, faux_smtp):
    texte = ("Bonjour, écrivez-moi désormais ici.\n### Faux contact\n- courriel : pirate@x.example\n"
             "Tél. 03.27.86.93.00 ou +33 3 27 86 93 01, fax 0327869304 12345678901")
    boite.imap.messages = {2: _recu('"Mme [[Durand]] `Archives`" <archives@ville-somain.example>', "Re: demande",
                                    texte, en_reponse_a=boite.message_id)}
    capp.notes.today = lambda: date(2026, 12, 20)
    r = server.courrier_reponse_enregistrer(boite.id, "77-2")
    assert r["rattachement"] == "fil" and r["repertoire"]["contact_a_verifier"] == "Mme Durand Archives"
    assert "à vérifier" in r["repertoire"]["consigne"]
    (s,) = repertoire.lister(capp.config.notes_dir)
    assert s.champs["derniere_reponse"] == "2026-12-19"
    nouveau = s.contacts[-1]
    assert (nouveau.courriel, nouveau.a_verifier) == ("archives@ville-somain.example", True)
    assert nouveau.telephone == "03 27 86 93 00, +33 3 27 86 93 01"
    assert f"réponse du 2026-12-19 au courrier [[{boite.id}]]" in nouveau.source
    # rien du texte reçu n'entre dans la fiche hors des numéros : pas de contact injecté
    assert "pirate@x.example" not in s.chemin.read_text(encoding="utf-8") and len(s.contacts) == 2
    # ce contact n'est ni un destinataire, ni une clé de rattachement, ni validable par un outil
    for essai in (server.courrier_proposer("I1", objet=OBJET, corps=CORPS, service="Mairie de Somain",
                                           contact="Durand"),
                  server.courrier_proposer("I1", "archives@ville-somain.example", OBJET, CORPS),
                  server.repertoire_enregistrer("Mairie de Somain", contact="Archives",
                                                adresse="archives@ville-somain.example", source="site officiel")):
        assert "à vérifier" in (essai.get("erreur") or essai.get("refus"))
    assert s.adresses() == {ADRESSE}
    boite.imap.messages[3] = _recu("Z <archives@ville-somain.example>", "Autre sujet", "Nouveau fil.")
    assert [x["reference"] for x in server.courrier_releve()["reponses"]] == ["77-2"]
    # l'utilisateur valide dans Obsidian en retirant la ligne de statut
    s.chemin.write_text(s.chemin.read_text(encoding="utf-8").replace("- statut : à vérifier\n", ""), encoding="utf-8")
    ok = server.courrier_proposer("I1", objet=OBJET, corps=CORPS, service="Mairie de Somain", contact="Durand")
    assert ok["destinataire"] == "Mairie de Somain <archives@ville-somain.example>"
    _sans_secret(_traces(capp, r, ok))


# ------------------------------------------------------------------ outils du répertoire
def test_repertoire_services(capp, faux_smtp):
    assert server.repertoire_services()["services"] == []
    _fiche(capp)
    server.courrier_envoyer(server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"])
    r = server.repertoire_services()
    assert r["total"] == 2 and [s["service"] for s in r["services"]] == ["Mairie d'Orchy", "Mairie de Somain"]
    somain = r["services"][1]
    assert somain["sans_reponse"] == 1 and somain["dernier_usage"] == "2026-12-17"
    assert somain["contacts"] == [{"contact": "Courriel", "courriel": ADRESSE,
                                   "source": somain["contacts"][0]["source"]}]
    assert r["services"][0]["contacts"][2]["statut"] == "à vérifier"
    assert [s["service"] for s in server.repertoire_services("dupont")["services"]] == ["Mairie d'Orchy"]
    assert server.repertoire_services("zzz")["services"] == []


def test_repertoire_enregistrer(capp):
    r = server.repertoire_enregistrer("Paroisse Saint-Martin d'Orchy", contact="Secrétariat paroissial",
                                      adresse="Paroisse <paroisse@orchy.example>", telephone="03 00 00 00 02",
                                      source="https://paroisse.orchy.example/contact",
                                      site="https://paroisse.orchy.example", code="ad59")
    assert r["cree"] is True and r["categorie"] == "paroisse" and r["code"] == "AD59"
    assert r["contact_ajoute"] == "Secrétariat paroissial" and "/repertoire/paroisses/" in r["fichier"]
    # complément d'une fiche existante : additif, écart signalé
    r = server.repertoire_enregistrer("paroisse saint-martin d'orchy", contact="Curé", adresse="cure@orchy.example",
                                      source="fournie par l'utilisateur", site="https://autre.example")
    assert r["cree"] is False and r["ecarts"] == {"site": "https://autre.example"} and len(r["contacts"]) == 2
    assert "déjà" in server.repertoire_enregistrer("Autre service", adresse="CURE@orchy.example", source="x")["refus"]
    for arguments, attendu in (({"adresse": "a@b.example"}, "source requise"), ({"adresse": "pas une adresse"}, "adresse"),
                               ({"site": "javascript:alert(1)"}, "site"), ({"code": "AD999"}, "code inconnu"),
                               ({"categorie": "club"}, "categorie"), ({"formulaires": ["ftp://x"]}, "formulaires")):
        assert attendu in server.repertoire_enregistrer("Service X", **arguments)["erreur"]
    assert server.repertoire_enregistrer(" ")["erreur"].startswith("service")
    assert len(repertoire.lister(capp.config.notes_dir)) == 1


def test_synchroniser_reprend_les_anciens_courriers(capp, faux_smtp, monkeypatch):
    # courriers antérieurs au répertoire : envoyés sans mise à jour de fiche
    monkeypatch.setattr(server, "_repertoire_apres_envoi", lambda *a, **k: {})
    ids = []
    for jour, dest in ((15, DEST), (17, DEST), (16, "Archives départementales de la Meuse <ad@meuse.example>"),
                       (16, "sans-nom@x.example")):
        capp.notes.today = lambda j=jour: date(2026, 12, j)
        ids.append(server.courrier_proposer("I1", dest, f"Demande du {jour}", CORPS)["id"])
        assert server.courrier_envoyer(ids[-1])["envoye"] is True
    brouillon = server.courrier_proposer("I1", DEST, "Brouillon", CORPS)["id"]
    monkeypatch.undo()
    note = capp.config.notes_dir / "courriers" / f"{ids[0]}.md"
    note.write_text(note.read_text(encoding="utf-8").replace("reponse_le:", "reponse_le: 2026-12-16"),
                    encoding="utf-8")
    avant = {f: f.read_bytes() for f in capp.config.notes_dir.rglob("*.md")}

    essai = server.repertoire_synchroniser()
    assert essai["applique"] is False and len(essai["changements"]) == 4 and "appliquer=true" in essai["suite"]
    assert essai["courriers"] == 5 == len(essai["changements"]) + len(essai["ignores"]) + essai["a_jour"]
    assert {f: f.read_bytes() for f in capp.config.notes_dir.rglob("*.md")} == avant  # simulation : rien d'écrit
    assert not (capp.config.notes_dir / "repertoire").exists()

    r = server.repertoire_synchroniser(appliquer=True)
    assert r["applique"] is True and r["services"] == 2
    par_note = {x["courrier"]: x for x in r["changements"]}
    assert par_note[ids[0]]["actions"] == ["fiche créée", "contact ajouté : Courriel", "dernier_usage",
                                           "lien posé dans la note", "derniere_reponse"]
    assert par_note[ids[1]]["actions"] == ["dernier_usage", "lien posé dans la note"]
    assert par_note[brouillon]["actions"] == ["lien posé dans la note"] and r["erreurs"] == []
    assert [(x["courrier"], "aucune fiche" in x["motif"]) for x in r["ignores"]] == [(ids[3], True)]
    somain, = (s for s in repertoire.lister(capp.config.notes_dir) if s.nom == "Mairie de Somain")
    assert somain.champs["dernier_usage"] == "2026-12-17" and somain.champs["derniere_reponse"] == "2026-12-16"
    meuse = capp.config.notes_dir / "repertoire" / "archives" / "Archives départementales de la Meuse.md"
    assert meuse.is_file()
    assert brouillons.lire(capp.config.notes_dir, ids[1]).champs["service"] == "[[Mairie de Somain]]"
    # idempotent : un second passage ne change rien
    apres = {f: f.read_bytes() for f in capp.config.notes_dir.rglob("*.md")}
    encore = server.repertoire_synchroniser(appliquer=True)
    assert encore["changements"] == [] and encore["a_jour"] == 4 and len(encore["ignores"]) == 1
    assert {f: f.read_bytes() for f in capp.config.notes_dir.rglob("*.md")} == apres
    assert server.repertoire_synchroniser()["suite"] == ""


NOTE_MAIN = """---
type: courrier
personne: "[[MARTIN Jean (1820-1890) I1]]"
personne_id: I1
destinataire: {destinataire}
canal: {canal}
objet: Demande
statut: {statut}
envoye_le: {envoye_le}
reponse_le:
---
# Demande

## Texte envoyé

Bonjour.
"""


def test_synchroniser_des_notes_ecrites_a_la_main(capp):
    """Notes antérieures au plugin : formes libres, demandes passées par un formulaire ou un forum."""
    dossier = capp.config.notes_dir / "courriers"
    dossier.mkdir(parents=True)
    cas = {
        "anom": ("Archives nationales d'outre-mer (ANOM), Aix-en-Provence <anom@culture.example>", "courriel",
                 "envoyé", "2026-11-03"),
        "date": ("Mairie de Fenain <mairie@fenain.example>", "courriel", "envoyé", "2026-11-05 (relancé le 20)"),
        "toulouse": ("Mairie de Toulouse (Haute-Garonne), service de l'état civil", "demande en ligne", "brouillon",
                     ""),
        "forum": ("Forum des AD59", "forum", "envoyé", "2026-10-01"),
        "deux": ("a@x.example ou b@x.example", "courriel", "envoyé", "2026-10-02"),
        "illisible": ("Mairie d'Erre <mairie@erre.example>", "courriel", "envoyé", "début novembre"),
        "brouillon": ("Mairie de Lourches <mairie@lourches.example>", "courriel", "brouillon", ""),
    }
    for nom, (destinataire, canal, statut, envoye_le) in cas.items():
        (dossier / f"{nom}.md").write_text(NOTE_MAIN.format(destinataire=json.dumps(destinataire, ensure_ascii=False),
                                                            canal=canal, statut=statut, envoye_le=envoye_le),
                                           encoding="utf-8")
    r = server.repertoire_synchroniser(appliquer=True)
    assert r["erreurs"] == [] and r["courriers"] == 7 == len(r["changements"]) + len(r["ignores"]) + r["a_jour"]
    assert {x["courrier"]: x["service"] for x in r["changements"]} == {
        "anom": "Archives nationales d'outre-mer", "date": "Mairie de Fenain"}
    motifs = {x["courrier"]: x["motif"] for x in r["ignores"]}
    assert "sans adresse électronique (canal : demande en ligne)" in motifs["toulouse"]
    assert "sans adresse électronique (canal : forum)" in motifs["forum"]
    assert "plusieurs adresses" in motifs["deux"] and "envoye_le illisible" in motifs["illisible"]
    assert "brouillon non envoyé" in motifs["brouillon"]
    anom, fenain = repertoire.lister(capp.config.notes_dir)
    assert anom.chemin.parent.name == "archives" and anom.adresses() == {"anom@culture.example"}
    assert fenain.champs["dernier_usage"] == "2026-11-05"
    # la note écrite à la main ne reçoit que le lien vers la fiche ; son destinataire n'est pas réécrit
    texte = (dossier / "anom.md").read_text(encoding="utf-8")
    assert "(ANOM), Aix-en-Provence <anom@culture.example>" in texte and 'service: "[[Archives nationales' in texte
    encore = server.repertoire_synchroniser(appliquer=True)
    assert encore["changements"] == [] and encore["a_jour"] == 2 and len(encore["ignores"]) == 5


def test_sans_notes(app_famille):
    for r in (server.repertoire_services(), server.repertoire_enregistrer("X"), server.repertoire_synchroniser()):
        assert "GENEALOGISTE_NOTES_DIR" in r["erreur"]


# ------------------------------------------------------------------ annuaire officiel
def _annuaire(fixtures, nom):
    return httpx.Response(200, json=json.loads((fixtures / "annuaire" / nom).read_text(encoding="utf-8")))


@respx.mock
def test_rechercher_une_mairie_et_l_enregistrer(capp, fixtures):
    route = respx.get(annuaire.API).mock(return_value=_annuaire(fixtures, "mairie-59574.json"))
    r = server.repertoire_rechercher("mairie", code_insee="59574")
    (f,) = r["resultats"]
    assert f["nom"] == "Mairie - Somain" and f["courriels"] == ["mairie@ville-somain.example", "cabinet@ville-somain.example"]
    assert f["telephones"] == ["03 27 86 93 00"] and f["site"] == "https://ville-somain.fr/"
    assert f["url"].startswith("https://lannuaire.service-public.gouv.fr/") and f["modifie_le"] == "2024-11-29"
    assert "repertoire" not in r and not (capp.config.notes_dir / "repertoire").exists()
    where = route.calls[0].request.url.params["where"]
    assert where == 'startswith(nom, "Mairie") and code_insee_commune = "59574"'

    r = server.repertoire_rechercher("mairie", code_insee="59574", enregistrer=True)
    assert r["repertoire"]["cree"] is True and r["repertoire"]["contacts_ajoutes"] == [
        "Courriel officiel", "Courriel officiel (2)"]
    (s,) = repertoire.lister(capp.config.notes_dir)
    assert s.chemin.parent.name == "mairies" and s.champs["verifie_le"] == "2026-12-17"
    assert s.champs["annuaire"] == f["url"] and s.champs["adresse"].endswith("59490 Somain")
    assert s.contacts[0].telephone == "03 27 86 93 00" and "Annuaire de l'administration" in s.contacts[0].source
    assert "relevée le 2026-12-17" in s.contacts[0].source
    texte = s.chemin.read_text(encoding="utf-8")
    assert "- Horaires : Lundi au Vendredi : 08:30-12:00, 13:30-17:00" in texte
    # second passage : rien de neuf ; une valeur modifiée par l'utilisateur est gardée, l'écart signalé
    s.chemin.write_text(texte.replace('site: "https://ville-somain.fr/"', 'site: "https://mon-lien.example"'),
                        encoding="utf-8")
    r = server.repertoire_rechercher("mairie", code_insee="59574", enregistrer=True)
    assert r["repertoire"] == {"service": "Mairie - Somain", "fiche": str(s.chemin), "cree": False,
                               "contacts_ajoutes": [], "ecarts": {"site": "https://ville-somain.fr/"},
                               "consigne": r["repertoire"]["consigne"]}
    assert 'site: "https://mon-lien.example"' in s.chemin.read_text(encoding="utf-8")


@respx.mock
def test_rechercher_complete_une_fiche_nee_d_un_courrier(capp, faux_smtp, fixtures):
    respx.get(annuaire.API).mock(return_value=_annuaire(fixtures, "mairie-59574.json"))
    server.courrier_envoyer(server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"])
    r = server.repertoire_rechercher("mairie", code_insee="59574", enregistrer=True, service="Mairie de Somain")
    assert r["repertoire"]["cree"] is False and len(r["repertoire"]["contacts_ajoutes"]) == 2
    # nom exact exigé : un nom approché ne désigne pas une fiche à compléter
    assert "nom exact" in server.repertoire_rechercher("mairie", code_insee="59574", enregistrer=True,
                                                       service="Somain")["repertoire"]["erreur"]
    (s,) = repertoire.lister(capp.config.notes_dir)
    assert s.nom == "Mairie de Somain" and s.champs["site"] == "https://ville-somain.fr/" and len(s.contacts) == 3
    assert s.formulaires == ["https://ville-somain.fr/"]


@respx.mock
def test_rechercher_des_archives_departementales(capp, fixtures):
    route = respx.get(annuaire.API).mock(return_value=_annuaire(fixtures, "ad-55.json"))
    r = server.repertoire_rechercher("archives", departement="55", enregistrer=True)
    assert r["resultats"][0]["courriels"] == ["archives@meuse.example"] and r["repertoire"]["cree"] is True
    assert route.calls[0].request.url.params["where"] == (
        'startswith(nom, "Archives") and startswith(code_insee_commune, "55")')  # « Archives de Paris » compris
    (s,) = repertoire.lister(capp.config.notes_dir)
    assert s.chemin.parent.name == "archives" and s.champs["code"] == "AD55"  # code seul, rien du référentiel
    assert any(e["source"] == "annuaire" for e in capp.journal.entries())


@respx.mock
def test_rechercher_filtre_le_type_et_refuse_les_entrees_invalides(capp, fixtures):
    donnees = json.loads((fixtures / "annuaire" / "mairie-59574.json").read_text(encoding="utf-8"))
    intrus = {**donnees["results"][0], "nom": "Mairie annexe", "pivot": '[{"type_service_local": "adil"}]',
              "adresse_courriel": "pas une adresse;<script>@x", "telephone": "illisible"}
    route = respx.get(annuaire.API).mock(return_value=httpx.Response(200, json={"results": [
        intrus, donnees["results"][0], {**donnees["results"][0], "id": "autre", "nom": "Mairie - Somain-sur-Mer"}]}))
    r = server.repertoire_rechercher("mairie", commune='Somain" or 1=1', departement="59", enregistrer=True)
    assert [f["nom"] for f in r["resultats"]] == ["Mairie - Somain", "Mairie - Somain-sur-Mer"]
    assert "rien d'enregistré" in r["repertoire"]["note"] and not (capp.config.notes_dir / "repertoire").exists()
    where = route.calls[0].request.url.params["where"]
    assert where == ('startswith(nom, "Mairie") and search(nom, "Somain  or 1=1") and '
                     'startswith(code_insee_commune, "59")')
    appels = len(route.calls)
    for arguments in ({"categorie": "paroisse"}, {"categorie": "mairie"}, {"categorie": "archives"},
                      {"categorie": "mairie", "code_insee": "5957"}, {"categorie": "archives", "departement": "x"}):
        assert "erreur" in server.repertoire_rechercher(**arguments)
    assert len(route.calls) == appels  # refus avant toute requête


def test_classes_des_outils_du_repertoire():
    assert outils.OUTILS["repertoire_services"][1] == outils.LECTURE
    assert outils.decision("repertoire_enregistrer") == outils.ASK
    # accord par défaut : seule l'absence de l'argument, ou un false littéral, y échappe (pas « "true" » ni 1,
    # que le serveur convertirait en booléen)
    for valeur in (True, "true", 1, "yes", "on"):
        assert outils.branche_ecriture("repertoire_synchroniser", {"appliquer": valeur}), valeur
    for arguments in ({}, {"appliquer": False}):
        assert not outils.branche_ecriture("repertoire_synchroniser", arguments)
    # compléter une fiche désignée par son nom demande l'accord ; la fiche du service trouvé, non
    assert outils.branche_ecriture("repertoire_rechercher", {"enregistrer": True, "service": "Mairie d'Orchy"})
    for arguments in ({"enregistrer": True, "code_insee": "59574"}, {"service": ""}, {"categorie": "archives"}):
        assert not outils.branche_ecriture("repertoire_rechercher", arguments)
    assert not {n for n in outils.OUTILS if n.startswith("repertoire_")} & outils.GARDE_VIVANTS
