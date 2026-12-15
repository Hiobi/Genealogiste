"""Purge par fonds, par photographie et par durée de conservation (#453). Fichiers et vecteurs synthétiques."""

import hashlib
import json
import socket
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from genealogiste_mcp import visages_cli
from genealogiste_mcp.visages import Espace, Vecteur, identifiant_zone
from genealogiste_mcp.visages_index import IndexVisages
from genealogiste_mcp.visages_registre import Decision, Registre

ESPACE = Espace("test", "1", "sha", "p", 2)
AUTRE_ESPACE = Espace("test", "2", "sha", "p", 2)
CADRE = (1, 2, 20, 30)


def il_y_a(jours: float) -> str:
    return (datetime.now(UTC) - timedelta(days=jours)).isoformat()


class Banc:
    """Registre et index privés d'un arbre fichier sans `arbre.ged` : la purge ne doit jamais charger l'arbre."""

    def __init__(self, config, tmp_path, monkeypatch):
        self.config, self.monkeypatch = config, monkeypatch
        config.data_dir.mkdir(parents=True, exist_ok=True)
        self.prive = tmp_path / "prive"
        self.prive.mkdir(mode=0o700)
        self.cle = tmp_path / "cle"
        visages_cli.creer_cle(self.cle)
        self.fonds = tmp_path / "fonds"
        (self.fonds / "sous-dossier").mkdir(parents=True)
        self.ailleurs = tmp_path / "ailleurs"
        self.ailleurs.mkdir()
        self.saisies: list[str] = []
        monkeypatch.setattr(visages_cli, "load_config", lambda: config)
        self.ouvrir(visages_cli.identifiant_stockage(config))

    def ouvrir(self, identifiant: str) -> None:
        cle = visages_cli.lire_cle(self.cle)
        self.registre = Registre(self.prive, identifiant, cle)
        self.index = IndexVisages(self.prive, identifiant, cle)

    def cliche(self, chemin, contenu: bytes, personne: str = "I1", *, calcule: str | None = None,
               espace: Espace = ESPACE, decision: bool = True, **champs) -> tuple[str, str]:
        """Écrit un faux cliché, son vecteur (métadonnées du parcours) et une décision acceptée."""
        chemin.write_bytes(contenu)
        empreinte = hashlib.sha256(contenu).hexdigest()
        zone = identifiant_zone(empreinte, CADRE)
        meta = {"media": "O1", "photo": empreinte, "cadre": CADRE}
        if calcule is not None:
            meta["calcule"] = calcule
        self.index.enregistrer_lot({zone: Vecteur(espace, (0.6123456789, 0.7912345678))}, metadonnees={zone: meta})
        if decision:
            self.registre.ajouter(replace(Decision.creer(zone, empreinte, personne, "accepte", "chercheuse", "légende"),
                                          **champs))
        return zone, empreinte

    def purger(self, *arguments: str, confirmation: str = "PURGER") -> None:
        def saisie(invite: str) -> str:
            self.saisies.append(invite)
            return confirmation

        self.monkeypatch.setattr("builtins.input", saisie)
        self.monkeypatch.setattr(sys, "argv", ["purger", "--registre", str(self.prive), "--cle", str(self.cle),
                                              *arguments])
        visages_cli.purger_main()

    def zones_index(self) -> set[str]:
        return {zone for zone, _ in self.index.parcourir()}

    def zones_registre(self) -> set[str]:
        return {d.zone for d in self.registre.historique()}


@pytest.fixture
def banc(config, tmp_path, monkeypatch):
    def interdit(*args, **kwargs):
        raise AssertionError("sortie réseau pendant la purge")

    for nom in ("socket", "create_connection", "getaddrinfo", "gethostbyname"):
        monkeypatch.setattr(socket, nom, interdit)
    return Banc(config, tmp_path, monkeypatch)


def test_purge_par_fonds(banc, capsys):
    a, sha_a = banc.cliche(banc.fonds / "a.png", b"cliche-a", "I1")
    b, _ = banc.cliche(banc.fonds / "sous-dossier" / "b.png", b"cliche-b", "I2", espace=AUTRE_ESPACE)
    inconnu, _ = banc.cliche(banc.fonds / "inconnu.png", b"cliche-inconnu", decision=False)
    hors, sha_hors = banc.cliche(banc.ailleurs / "hors.png", b"cliche-hors", "I1")
    lie, _ = banc.cliche(banc.ailleurs / "lie.png", b"cliche-lie", "I3")
    (banc.fonds / "lien.png").symlink_to(banc.ailleurs / "lie.png")  # lien sortant : jamais suivi
    (banc.fonds / "dossier-lie").symlink_to(banc.ailleurs, target_is_directory=True)
    banc.registre.exclure_rapprochement(inconnu, hors)
    banc.registre.exclure_rapprochement(a, lie)
    banc.registre.exclure_rapprochement(hors, lie)
    assert not (banc.config.data_dir / "arbre.ged").exists()
    banc.purger("--fonds", str(banc.fonds))
    assert banc.zones_registre() == {hors, lie}
    assert banc.zones_index() == {hors, lie}  # l'autre espace de modèle est purgé aussi
    assert banc.registre.exclusions({a, b, inconnu, hors, lie}) == {frozenset((hors, lie))}
    assert banc.registre.choix_actuel(hors, sha_hors, "I1").choix == "accepte"
    sorties = capsys.readouterr()
    assert "Purge terminée. 3 vecteur(s) supprimé(s), 2 décision(s) supprimée(s)." in sorties.out
    for secret in (sha_a, a, str(banc.fonds), "a.png", "I1", "I2", "0.6123456789"):
        assert secret not in sorties.out + sorties.err
    assert len(banc.saisies) == 1 and "PURGER" in banc.saisies[0]


def test_purge_par_fonds_backend_gramps_sans_connexion(banc):
    """Même commande pour un arbre Gramps Web : seul le marqueur local identifie l'arbre, aucun appel réseau."""
    banc.config.backend, banc.config.gramps_url, banc.config.gramps_user = "gramps", "https://gramps.invalid/", "moi"
    (banc.config.data_dir / "GRAMPS_ARBRE.json").write_text(
        json.dumps({"url": "https://gramps.invalid", "compte": "moi", "tree": "arbre-test"}), encoding="utf-8")
    banc.ouvrir(visages_cli.identifiant_stockage(banc.config, "arbre-test"))
    banc.cliche(banc.fonds / "a.png", b"cliche-a", transaction="tx-1")
    hors, _ = banc.cliche(banc.ailleurs / "hors.png", b"cliche-hors")
    banc.purger("--fonds", str(banc.fonds))
    assert banc.zones_registre() == {hors} and banc.zones_index() == {hors}


def test_fonds_vide_ou_sans_correspondance(banc, capsys):
    hors, _ = banc.cliche(banc.ailleurs / "hors.png", b"cliche-hors")
    banc.purger("--fonds", str(banc.fonds))
    assert "Aucun fichier lisible" in capsys.readouterr().out and not banc.saisies  # rien à confirmer
    (banc.fonds / "jamais-analyse.png").write_bytes(b"autre contenu")
    banc.purger("--fonds", str(banc.fonds))
    assert "Aucune donnée de visage ne correspond aux 1 fichier(s)" in capsys.readouterr().out
    assert banc.zones_registre() == {hors} and banc.zones_index() == {hors}
    with pytest.raises(SystemExit, match="dossier local"):
        banc.purger("--fonds", str(banc.fonds / "absent"))


def test_fonds_confirmation_refusee_ne_supprime_rien(banc):
    a, _ = banc.cliche(banc.fonds / "a.png", b"cliche-a")
    with pytest.raises(SystemExit, match="annulée"):
        banc.purger("--fonds", str(banc.fonds), confirmation="oui")
    assert banc.zones_registre() == {a} and banc.zones_index() == {a}


def test_fichier_illisible_signale_sans_chemin(banc, capsys, monkeypatch):
    a, _ = banc.cliche(banc.fonds / "a.png", b"cliche-a")
    (banc.fonds / "verrouille.png").write_bytes(b"illisible")
    ouvrir = visages_cli.os.open

    def refuser(chemin, *args, **kwargs):
        if str(chemin).endswith("verrouille.png"):
            raise PermissionError(13, "refusé", str(chemin))
        return ouvrir(chemin, *args, **kwargs)

    monkeypatch.setattr(visages_cli.os, "open", refuser)
    banc.purger("--fonds", str(banc.fonds))
    sortie = capsys.readouterr().out
    assert "1 fichier(s) illisible(s) ignoré(s)" in sortie and "verrouille" not in sortie
    assert banc.zones_index() == set()


def test_purge_par_photographie(banc, capsys):
    a, _ = banc.cliche(banc.fonds / "a.png", b"cliche-a")
    b, _ = banc.cliche(banc.fonds / "b.png", b"cliche-b", "I2")
    banc.registre.exclure_rapprochement(a, b)
    (banc.fonds / "copie.png").write_bytes(b"cliche-a")  # reconnue par son contenu, pas par son chemin
    banc.purger("--photo", str(banc.fonds / "copie.png"))
    assert banc.zones_registre() == {b} and banc.zones_index() == {b}
    assert banc.registre.exclusions({a, b}) == set()
    assert "1 vecteur(s) supprimé(s), 1 décision(s) supprimée(s)" in capsys.readouterr().out
    (banc.fonds / "lien.png").symlink_to(banc.fonds / "b.png")
    with pytest.raises(SystemExit, match="lien symbolique"):
        banc.purger("--photo", str(banc.fonds / "lien.png"))
    assert banc.zones_index() == {b}


def test_expiration_des_vecteurs_seuls(banc, capsys):
    ancien, _ = banc.cliche(banc.fonds / "ancien.png", b"ancien", calcule=il_y_a(40), date=il_y_a(40))
    recent, _ = banc.cliche(banc.fonds / "recent.png", b"recent", "I2", calcule=il_y_a(2), date=il_y_a(40))
    sans_date, _ = banc.cliche(banc.fonds / "sans-date.png", b"sans date", "I3")
    sans_fuseau, _ = banc.cliche(banc.fonds / "sans-fuseau.png", b"sans fuseau", "I4",
                                 calcule=datetime.now().isoformat(), espace=AUTRE_ESPACE)
    banc.purger("--expire", "30")
    assert banc.zones_index() == {recent}
    assert banc.zones_registre() == {ancien, recent, sans_date, sans_fuseau}  # décisions intactes sans l'option
    assert "Purge terminée. 3 vecteur(s) supprimé(s). Les décisions sont conservées." in capsys.readouterr().out
    assert len(banc.saisies) == 1 and "PURGER" in banc.saisies[0]


def test_expiration_avec_decisions_epargne_les_liens_ecrits(banc, capsys):
    ancien, _ = banc.cliche(banc.fonds / "ancien.png", b"ancien", calcule=il_y_a(40), date=il_y_a(40))
    commite, sha_commite = banc.cliche(banc.fonds / "commite.png", b"commite", "I2", calcule=il_y_a(40),
                                       date=il_y_a(40), commit="abc1234")
    transmis, _ = banc.cliche(banc.fonds / "transmis.png", b"transmis", "I3", calcule=il_y_a(40),
                              date=il_y_a(40), transaction="tx-1")
    revu, sha_revu = banc.cliche(banc.fonds / "revu.png", b"revu", "I4", calcule=il_y_a(40), date=il_y_a(40))
    banc.registre.ajouter(Decision.creer(revu, sha_revu, "I4", "rejete", "chercheuse", "erreur"))
    # Lien écrit puis rejet ancien : retirer le seul rejet réactiverait l'identification acceptée.
    banc.registre.ajouter(replace(Decision.creer(commite, sha_commite, "I2", "rejete", "chercheuse", "erreur"),
                                  date=il_y_a(35)))
    banc.registre.exclure_rapprochement(ancien, revu)
    banc.purger("--expire", "30", "--avec-decisions")
    assert banc.zones_index() == set()
    assert banc.zones_registre() == {commite, transmis, revu}
    assert banc.registre.choix_actuel(commite, sha_commite, "I2").choix == "rejete"
    assert [d.choix for d in banc.registre.historique() if d.zone == revu] == ["accepte", "rejete"]
    assert banc.registre.exclusions({ancien, revu}) == {frozenset((ancien, revu))}  # non datées : conservées
    sortie = capsys.readouterr().out
    assert "4 vecteur(s) supprimé(s), 1 décision(s) supprimée(s)" in sortie and "lien écrit" in sortie


def test_decision_tracant_un_lien_purgee_par_un_filtre_explicite(banc):
    commite, _ = banc.cliche(banc.fonds / "commite.png", b"commite", calcule=il_y_a(40), date=il_y_a(40),
                             commit="abc1234")
    banc.purger("--expire", "30", "--avec-decisions")
    assert banc.zones_registre() == {commite}
    banc.purger("--fonds", str(banc.fonds))
    assert banc.zones_registre() == set()


def test_expiration_confirmation_refusee_et_arguments_invalides(banc):
    ancien, _ = banc.cliche(banc.fonds / "ancien.png", b"ancien", calcule=il_y_a(40), date=il_y_a(40))
    with pytest.raises(SystemExit, match="annulée"):
        banc.purger("--expire", "30", "--avec-decisions", confirmation="")
    for arguments in (("--expire", "0"), ("--expire", "-3"), ("--tout", "--avec-decisions"),
                      ("--expire", "30", "--tout"), ("--fonds", str(banc.fonds), "--avec-decisions")):
        with pytest.raises(SystemExit) as erreur:
            banc.purger(*arguments)
        assert erreur.value.code == 2
    assert banc.zones_registre() == {ancien} and banc.zones_index() == {ancien}


def test_index_parcourt_tous_les_espaces_et_efface_reellement(banc):
    a, sha_a = banc.cliche(banc.fonds / "a.png", b"cliche-a", decision=False)
    b, sha_b = banc.cliche(banc.fonds / "b.png", b"cliche-b", espace=AUTRE_ESPACE, decision=False)
    assert [zone for zone, _, _ in banc.index.lister(ESPACE)] == [a]
    assert {zone: meta["photo"] for zone, meta in banc.index.parcourir()} == {a: sha_a, b: sha_b}
    assert banc.index.zones_des_photos({sha_b, "0" * 64}) == {b}
    with pytest.raises(ValueError, match="fuseau"):
        banc.index.zones_expirees(datetime.now())
    with pytest.raises(ValueError, match="zone invalide"):
        banc.index.supprimer_lot({"pas-une-zone"})
    fichier = next(banc.prive.glob("*.sqlite"))
    import sqlite3

    with sqlite3.connect(fichier) as base:
        chiffre = base.execute("SELECT valeur FROM vecteurs WHERE zone = ?", (b,)).fetchone()[0]
    assert chiffre in fichier.read_bytes()
    assert banc.index.supprimer_lot({b, "f" * 64}) == 1
    assert chiffre not in fichier.read_bytes()  # secure_delete : la ligne chiffrée ne reste pas dans les pages libres
    assert banc.index.lire(a, ESPACE) is not None
    autre = IndexVisages(banc.prive, "c" * 64, visages_cli.lire_cle(banc.cle))
    assert autre.parcourir() == []


def test_registre_purge_photos_et_anciennes(banc):
    a, sha_a = banc.cliche(banc.fonds / "a.png", b"cliche-a", date=il_y_a(40))
    b, sha_b = banc.cliche(banc.fonds / "b.png", b"cliche-b", "I2", date=il_y_a(40))
    banc.registre.exclure_rapprochement(a, "zone-de-l-index")
    banc.registre.exclure_rapprochement(b, "autre-zone")
    assert banc.registre.purger_photos({"0" * 64}) == 0
    assert banc.registre.purger_photos(set(), {"zone-de-l-index"}) == 0
    assert banc.registre.exclusions({a, b, "zone-de-l-index", "autre-zone"}) == {frozenset((b, "autre-zone"))}
    assert banc.registre.purger_photos({sha_a}) == 1
    with pytest.raises(ValueError, match="fuseau"):
        banc.registre.purger_anciennes(datetime.now())
    assert banc.registre.purger_anciennes(datetime.now(UTC) - timedelta(days=60)) == 0
    assert banc.registre.purger_anciennes(datetime.now(UTC) - timedelta(days=30)) == 1
    assert banc.registre.historique() == []
    assert banc.registre.exclusions({b, "autre-zone"}) == {frozenset((b, "autre-zone"))}
