"""#470 : brouillon d'un courrier dans une note Obsidian et envoi SMTP. SMTP et IMAP simulés, aucun réseau.

Le mot de passe de test ne doit apparaître dans aucune sortie : réponses d'outil, journal de recherche, journal
d'exploitation, notes, diagnostic, représentation de la configuration."""

import json
import shutil
import smtplib
import ssl
from datetime import date
from email import message_from_bytes, policy

import pytest

from genealogiste_mcp import diagnostic, outils, server
from genealogiste_mcp.config import Config, load_config
from genealogiste_mcp.courrier import brouillons, smtp

SECRET = "S3cr3t+Mot/de passe&é"
DEST = "Mairie de Somain <etat-civil@mairie-somain.example>"
OBJET = "Demande de copie intégrale d'un acte de décès"
CORPS = ("Madame, Monsieur,\n\nJe sollicite la copie intégrale de l'acte de décès de Jean MARTIN.\n\n"
         "Cordialement,\nUn descendant")


class FauxSMTP:
    """Serveur SMTP simulé : note les étapes, n'ouvre aucune connexion."""

    instances: list = []
    extensions = ("starttls",)
    echec_auth = False
    echec_connexion: BaseException | None = None

    def __init__(self, hote, port, timeout=None, context=None):
        if FauxSMTP.echec_connexion:
            raise FauxSMTP.echec_connexion
        self.hote, self.port, self.contexte_ssl = hote, port, context
        self.etapes, self.messages = [], []
        FauxSMTP.instances.append(self)

    def ehlo(self):
        self.etapes.append("ehlo")

    def has_extn(self, nom):
        return nom in self.extensions

    def starttls(self, context=None):
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        self.etapes.append("starttls")

    def login(self, utilisateur, mot_de_passe):
        self.etapes.append("login")
        assert mot_de_passe == SECRET
        if FauxSMTP.echec_auth:
            # un serveur bavard qui renvoie le mot de passe, brut et encodé : le pire cas à nettoyer
            raise smtplib.SMTPAuthenticationError(
                535, f"5.7.8 bad credentials {SECRET} {smtp._b64(SECRET)}".encode())

    def send_message(self, msg, from_addr=None, to_addrs=None):
        self.etapes.append("envoi")
        self.messages.append((msg, from_addr, list(to_addrs)))
        return {}

    def quit(self):
        self.etapes.append("quit")

    def close(self):
        pass


class FauxSMTPSSL(FauxSMTP):
    extensions = ()


class FauxIMAP:
    instances: list = []

    def __init__(self, hote, port, ssl_context=None, timeout=None):
        self.hote, self.port, self.depots = hote, port, []
        FauxIMAP.instances.append(self)

    def login(self, utilisateur, mot_de_passe):
        assert mot_de_passe == SECRET

    def append(self, dossier, drapeaux, quand, octets):
        self.depots.append((dossier, octets))
        return "OK", [b"APPEND completed"]

    def logout(self):
        pass


@pytest.fixture
def faux_smtp(monkeypatch):
    FauxSMTP.instances, FauxIMAP.instances = [], []
    FauxSMTP.echec_auth, FauxSMTP.echec_connexion = False, None
    monkeypatch.setattr(smtp.smtplib, "SMTP", FauxSMTP)
    monkeypatch.setattr(smtp.smtplib, "SMTP_SSL", FauxSMTPSSL)
    monkeypatch.setattr(smtp.imaplib, "IMAP4_SSL", FauxIMAP)
    monkeypatch.setenv(smtp.HOTE, "smtp.fournisseur.example")
    monkeypatch.setenv(smtp.UTILISATEUR, "moi@fournisseur.example")
    monkeypatch.setenv(smtp.MOT_DE_PASSE, SECRET)
    monkeypatch.setenv(smtp.EXPEDITEUR, "moi@fournisseur.example")
    return FauxSMTP


@pytest.fixture
def capp(tmp_path, fixtures):
    """App avec coffre de notes et arbre famille.ged (I1 Jean MARTIN décédé, I9 Lucas MARTIN vivant)."""
    cfg = Config(data_dir=tmp_path / "donnees", cache_path=tmp_path / "cache.sqlite", notes_dir=tmp_path / "vault",
                 wikitree_app_id="genealogiste-tests")
    a = server.App(cfg, sleeper=lambda s: None)
    a.notes.today = lambda: date(2026, 12, 17)
    server.set_app(a)
    shutil.copy(fixtures / "famille.ged", a.store.path)
    a.store.write(a.store.load())
    a.store.commit("fixture")
    yield a
    server.set_app(None)


def _traces(a, *reponses) -> str:
    """Tout ce qui sort du serveur : réponses, journal de recherche, journal d'exploitation, notes, configuration."""
    morceaux = [json.dumps(r, ensure_ascii=False, default=str) for r in reponses]
    morceaux += [repr(a.config), json.dumps(a.journal.entries(), ensure_ascii=False, default=str)]
    for racine in (a.config.data_dir, a.config.notes_dir):
        morceaux += [f.read_text(encoding="utf-8", errors="replace") for f in racine.rglob("*")
                     if f.is_file() and ".git" not in f.parts]
    return "\n".join(morceaux)


def _sans_secret(texte: str) -> None:
    for forme in (SECRET, smtp._b64(SECRET), "S3cr3t"):
        assert forme not in texte


# ------------------------------------------------------------------ brouillon
def test_proposer_cree_la_note_sans_rien_envoyer(capp, faux_smtp):
    r = server.courrier_proposer("I1", DEST, OBJET, CORPS)
    assert r["envoye"] is False and r["smtp_configure"] is True and r["texte"] == CORPS
    note = capp.config.notes_dir / "courriers" / f"{r['id']}.md"
    texte = note.read_text(encoding="utf-8")
    assert r["id"].startswith("2026-12-17 Mairie de Somain - ")
    for ligne in ('type: "courrier"', 'personne_id: "I1"', f'destinataire: "{DEST}"', f'objet: "{OBJET}"',
                  "envoye_le:\n", "reponse_le:\n", "## Texte envoyé\n\nMadame, Monsieur,"):
        assert ligne in texte
    assert faux_smtp.instances == []
    # jamais d'écrasement : un second brouillon identique reçoit un suffixe
    r2 = server.courrier_proposer("I1", DEST, OBJET, CORPS)
    assert r2["id"] == r["id"] + " (2)" and note.read_text(encoding="utf-8") == texte


@pytest.mark.parametrize("destinataire,objet,corps,champ", [
    ("pas une adresse", OBJET, CORPS, "destinataire"),
    ("a@b.example, c@d.example", OBJET, CORPS, "destinataire"),
    ("a@b.example\nBcc: x@y.example", OBJET, CORPS, "destinataire"),
    (DEST, "Objet\nBcc: x@y.example", CORPS, "objet"),
    (DEST, OBJET, "  ", "corps"),
    (DEST, OBJET, "Bonjour\n## Réponse\nfin", "corps"),
])
def test_proposer_refuse_un_courrier_invalide(capp, destinataire, objet, corps, champ):
    r = server.courrier_proposer("I1", destinataire, objet, corps)
    assert r["erreur"].startswith(champ)
    assert not (capp.config.notes_dir / "courriers").exists() or not list(
        (capp.config.notes_dir / "courriers").iterdir())


def test_proposer_sans_notes(app_famille):
    assert "GENEALOGISTE_NOTES_DIR" in server.courrier_proposer("I1", DEST, OBJET, CORPS)["erreur"]


@pytest.mark.parametrize("personne", ["I9", "", "I404"])
def test_proposer_refuse_vivant_inconnu_ou_absent(capp, faux_smtp, personne):
    r = server.courrier_proposer(personne, DEST, OBJET, CORPS)
    assert "refus" in r
    assert not (capp.config.notes_dir / "courriers").exists()


def test_proposer_refuse_un_texte_sur_un_vivant(capp):
    r = server.courrier_proposer("I1", DEST, "Acte de naissance de Lucas MARTIN", "Bonjour, je cherche Lucas MARTIN.")
    assert r["vivant"] == "I9" and "conseil" in r


# ------------------------------------------------------------------ envoi
def test_envoi_nominal_starttls(capp, faux_smtp):
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    r = server.courrier_envoyer(ident)
    assert r["envoye"] is True and r["envoye_le"] == "2026-12-17" and r["copie"] == "aucune"
    (s,) = faux_smtp.instances
    assert (s.hote, s.port) == ("smtp.fournisseur.example", 587)
    assert s.etapes == ["ehlo", "starttls", "ehlo", "login", "envoi", "quit"]
    msg, expediteur, cibles = s.messages[0]
    assert expediteur == "moi@fournisseur.example" and cibles == ["etat-civil@mairie-somain.example"]
    assert msg["Subject"] == OBJET and msg["To"] == DEST and msg["Bcc"] is None
    assert msg.get_content().strip() == CORPS
    # envoye_le renseigné, reste de la note intact
    texte = (capp.config.notes_dir / "courriers" / f"{ident}.md").read_text(encoding="utf-8")
    assert "envoye_le: 2026-12-17\n" in texte and "reponse_le:\n" in texte and CORPS in texte
    (entree,) = [e for e in capp.journal.entries() if e["source"] == "courrier"]
    assert entree["statut"] == "manuel" and entree["personne"] == "I1"
    assert entree["parametres"] == {"id": ident, "destinataire": "etat-civil@mairie-somain.example", "objet": OBJET}
    _sans_secret(_traces(capp, r))


def test_le_texte_envoye_est_celui_de_la_note(capp, faux_smtp):
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    note = capp.config.notes_dir / "courriers" / f"{ident}.md"
    note.write_text(note.read_text(encoding="utf-8").replace("Un descendant", "Un descendant de Jean MARTIN"),
                    encoding="utf-8")
    assert server.courrier_envoyer(ident)["envoye"] is True
    assert faux_smtp.instances[0].messages[0][0].get_content().strip().endswith("Un descendant de Jean MARTIN")


def test_pas_de_second_envoi(capp, faux_smtp):
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    assert server.courrier_envoyer(ident)["envoye"] is True
    r = server.courrier_envoyer(ident)
    assert "déjà envoyé le 2026-12-17" in r["refus"] and len(faux_smtp.instances) == 1


def test_ssl_implicite_sur_le_port_465(capp, faux_smtp, monkeypatch):
    monkeypatch.setenv(smtp.PORT, "465")
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    assert server.courrier_envoyer(ident)["envoye"] is True
    (s,) = faux_smtp.instances
    assert isinstance(s, FauxSMTPSSL) and s.port == 465 and "starttls" not in s.etapes
    assert s.contexte_ssl.verify_mode == ssl.CERT_REQUIRED and s.contexte_ssl.check_hostname


def test_jamais_en_clair_sans_starttls(capp, faux_smtp, monkeypatch):
    monkeypatch.setattr(FauxSMTP, "extensions", ())
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    r = server.courrier_envoyer(ident)
    assert r["envoye"] is False and "STARTTLS" in r["erreur"]
    assert "login" not in faux_smtp.instances[0].etapes and faux_smtp.instances[0].messages == []


def test_copie_cachee(capp, faux_smtp, monkeypatch):
    monkeypatch.setenv(smtp.COPIE, "cci")
    r = server.courrier_envoyer(server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"])
    msg, _, cibles = faux_smtp.instances[0].messages[0]
    assert cibles == ["etat-civil@mairie-somain.example", "moi@fournisseur.example"] and msg["Bcc"] is None
    assert r["copie"] == "copie cachée à l'expéditeur"


def test_copie_imap(capp, faux_smtp, monkeypatch):
    monkeypatch.setenv(smtp.COPIE, "imap")
    monkeypatch.setenv(smtp.IMAP_DOSSIER, "Envoyés")
    r = server.courrier_envoyer(server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"])
    (boite,) = FauxIMAP.instances
    assert (boite.hote, boite.port) == ("smtp.fournisseur.example", 993)
    dossier, octets = boite.depots[0]
    assert dossier == '"Envoy&AOk-s"' and b"\r\n" in octets
    assert message_from_bytes(octets, policy=policy.default)["Subject"] == OBJET
    assert r["envoye"] is True and "Envoyés" in r["copie"]


def test_echec_authentification_sans_fuite(capp, faux_smtp):
    faux_smtp.echec_auth = True
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    r = server.courrier_envoyer(ident)
    assert r["envoye"] is False and r["etape"] == "authentification"
    assert "Authentification refusée" in r["erreur"] and "535" in r["erreur"] and smtp.MASQUE in r["erreur"]
    texte = (capp.config.notes_dir / "courriers" / f"{ident}.md").read_text(encoding="utf-8")
    assert "envoye_le:\n" in texte  # rien d'envoyé : la note est inchangée, un nouvel essai reste possible
    (entree,) = [e for e in capp.journal.entries() if e["source"] == "courrier"]
    assert entree["statut"] == "erreur"
    _sans_secret(_traces(capp, r))


@pytest.mark.parametrize("exception,attendu", [
    (ssl.SSLCertVerificationError(1, f"certificate verify failed {SECRET}"), "Certificat du serveur refusé"),
    (TimeoutError(f"timed out {SECRET}"), "Délai dépassé"),
    (ConnectionRefusedError(111, f"refused {SECRET}"), "Connexion impossible"),
    (RuntimeError(f"imprévu {SECRET}"), "Erreur inattendue"),
])
def test_erreurs_nettoyees_sans_trace(capp, faux_smtp, exception, attendu):
    faux_smtp.echec_connexion = exception
    r = server.courrier_envoyer(server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"])
    assert r["envoye"] is False and attendu in r["erreur"] and "Traceback" not in r["erreur"]
    _sans_secret(_traces(capp, r))


def test_dossier_imap_utf7_modifie():
    assert smtp.dossier_imap("Sent") == '"Sent"' and smtp.dossier_imap("Sent Items") == '"Sent Items"'
    assert smtp.dossier_imap("Éléments envoyés") == '"&AMk-l&AOk-ments envoy&AOk-s"'
    assert smtp.dossier_imap("R&D") == '"R&-D"'


def test_masquer_toutes_les_formes():
    r = smtp.Reglages("h", 587, "u@x.example", SECRET, "u@x.example")
    brut = " | ".join([SECRET, smtp._b64(SECRET), smtp._b64(f"\0u@x.example\0{SECRET}"),
                       "S3cr3t%2BMot%2Fde%20passe%26%C3%A9", repr(SECRET)])
    propre = smtp.masquer(brut, r)
    _sans_secret(propre)
    assert SECRET not in repr(r) and "u@x.example" not in repr(r)


def test_sans_reglages_aucune_connexion(capp, faux_smtp, monkeypatch):
    monkeypatch.delenv(smtp.MOT_DE_PASSE)
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)
    assert ident["smtp_configure"] is False
    r = server.courrier_envoyer(ident["id"])
    assert r["envoye"] is False and smtp.MOT_DE_PASSE in r["erreur"] and faux_smtp.instances == []


def test_refus_pour_un_vivant_a_l_envoi(capp, faux_smtp):
    """La garde est rejouée à l'envoi sur la note telle qu'elle est : personne_id ou texte modifiés à la main."""
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    note = capp.config.notes_dir / "courriers" / f"{ident}.md"
    origine = note.read_text(encoding="utf-8")
    for modifie in (origine.replace('personne_id: "I1"', 'personne_id: "I9"'),
                    origine.replace('personne_id: "I1"\n', ""),
                    origine.replace(CORPS, "Bonjour, je cherche l'adresse de Lucas MARTIN.")):
        note.write_text(modifie, encoding="utf-8")
        r = server.courrier_envoyer(ident)
        assert "refus" in r and "envoye" not in r
    assert faux_smtp.instances == []
    assert "envoye_le:\n" in note.read_text(encoding="utf-8")


def test_vivant_devenu_tel_apres_le_brouillon(capp, faux_smtp):
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    arbre = capp.store.load()
    arbre.personnes["I1"].vivant = "Y"  # _VIVANT Y : l'emporte sur le décès enregistré
    capp.store.write(arbre)
    capp.store.commit("I1 marqué vivant")
    assert "refus" in server.courrier_envoyer(ident) and faux_smtp.instances == []


def test_hors_ligne_et_id_invalide(capp, faux_smtp):
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    for mauvais in ("../index", "inconnu", "/etc/passwd"):
        assert "erreur" in server.courrier_envoyer(mauvais)
    capp.config.offline = True
    assert "hors ligne" in server.courrier_envoyer(ident)["erreur"] and faux_smtp.instances == []


# ------------------------------------------------------------------ validation et catalogue
def test_validation_requise_avant_chaque_envoi(capp, faux_smtp):
    assert outils.OUTILS["courrier_proposer"] == (outils.PROPOSITION, outils.PROPOSITION)
    assert outils.OUTILS["courrier_envoyer"] == (outils.IDENTIFIANTS, outils.ECRITURE)
    assert outils.decision("courrier_proposer") == "allow" and outils.decision("courrier_envoyer") == "ask"
    assert "courrier_envoyer" not in outils.CONDITIONS  # aucune branche sans accord
    assert {"courrier_proposer", "courrier_envoyer"} <= outils.GARDE_VIVANTS
    # garde-fou serveur : session sans surveillance (GENEALOGISTE_ECRITURE=interdite), refus avant tout effet
    ident = server.courrier_proposer("I1", DEST, OBJET, CORPS)["id"]
    capp.config.ecriture = "interdite"
    r = server._garde_ecriture("courrier_envoyer", server.courrier_envoyer, (ident,), {})
    assert r["refus"] == "ecriture_interdite"
    assert server._garde_ecriture("courrier_proposer", server.courrier_proposer, ("I1", DEST, OBJET, CORPS), {}) is None


# ------------------------------------------------------------------ configuration : présence seulement
def test_reglages_smtp_hors_de_la_configuration(capp, faux_smtp, monkeypatch, capsys):
    cfg = load_config()
    for valeur in (SECRET, "smtp.fournisseur.example", "moi@fournisseur.example"):
        assert valeur not in repr(cfg) and valeur not in json.dumps(cfg.__dict__, default=str)
    assert smtp.presence()[smtp.MOT_DE_PASSE] == "présent" and smtp.presence()[smtp.PORT] == "absent"
    (ctl,) = [c for c in diagnostic.controles_locaux(capp, None, capp.config) if c["controle"] == "configuration"]
    rendu = json.dumps(ctl, ensure_ascii=False, default=str)
    assert '"mot_de_passe": "présent"' in rendu and '"hote": "présent"' in rendu
    for valeur in (SECRET, "smtp.fournisseur.example", "moi@fournisseur.example"):
        assert valeur not in rendu
    monkeypatch.setattr("sys.argv", ["genealogiste-mcp", "--check"])
    monkeypatch.setattr(server, "verifier_demarrage", lambda: None)
    server.main()
    sortie = capsys.readouterr()
    assert "Courrier SMTP : HOTE présent, PORT absent" in sortie.out and "MOT_DE_PASSE présent" in sortie.out
    for valeur in (SECRET, "smtp.fournisseur.example", "moi@fournisseur.example"):
        assert valeur not in sortie.out + sortie.err


def test_reglages_invalides_sans_valeur(monkeypatch, faux_smtp):
    monkeypatch.setenv(smtp.PORT, "abc")
    r = smtp.envoyer(DEST, OBJET, CORPS)
    assert r == {"envoye": False, "etape": "configuration", "erreur": f"{smtp.PORT} : numéro de port invalide"}
    monkeypatch.setenv(smtp.PORT, "587")
    monkeypatch.setenv(smtp.SECURITE, "aucune")
    assert smtp.SECURITE in smtp.envoyer(DEST, OBJET, CORPS)["erreur"] and faux_smtp.instances == []


def test_note_ecrite_a_la_main(capp, faux_smtp):
    """Une note créée d'après le modèle du kit est envoyable si elle porte personne_id."""
    dossier = capp.config.notes_dir / brouillons.DOSSIER
    dossier.mkdir(parents=True)
    (dossier / "Somain décès.md").write_text(
        "---\ntype: courrier\npersonne: \"[[Jean MARTIN]]\"\npersonne_id: I1\ndestinataire: etat-civil@mairie-somain.example\n"
        f"objet: {OBJET}\nenvoye_le:\nreponse_le:\n---\n# Demande\n\n## Texte envoyé\n\n{CORPS}\n\n## Réponse\n",
        encoding="utf-8")
    r = server.courrier_envoyer("Somain décès")
    assert r["envoye"] is True and faux_smtp.instances[0].messages[0][2] == ["etat-civil@mairie-somain.example"]
