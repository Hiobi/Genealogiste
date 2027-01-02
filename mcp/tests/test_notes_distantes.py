"""Contrat du coffre distant : données synthétiques, aucun transport réseau."""

import copy
import hashlib
from dataclasses import replace

import pytest

from genealogiste_mcp.notes import NotesError
from genealogiste_mcp.notes_distantes import NotesDistantes
from genealogiste_mcp.simple_sync import IssueIndeterminee, NoteDistante, ResultatEcriture


def note(chemin, contenu):
    return NoteDistante(chemin, contenu, hashlib.sha256(contenu.encode()).hexdigest())


class Coffre:
    """État partagé entre les sessions, avec réponses serveur contrôlées."""

    def __init__(self):
        self.notes = {}
        self.ecritures = []
        self.mode = "enregistre"
        self.ouvertures = 0

    def __call__(self, config):
        return self

    def __enter__(self):
        self.ouvertures += 1
        return self

    def __exit__(self, *exc):
        return False

    def inventaire(self):
        return dict(self.notes)

    def lire(self, chemin):
        return self.notes.get(chemin)

    def ecrire(self, chemin, contenu, base):
        self.ecritures.append((chemin, contenu, base))
        if self.mode == "perdue_avant":
            raise IssueIndeterminee("Réponse indisponible")
        if self.mode == "conflit":
            copie = note(chemin.removesuffix(".md") + " (conflict).md", contenu)
            self.notes[copie.chemin] = copie
            return ResultatEcriture("conflit", self.notes[chemin], copie)
        if self.mode == "fusion":
            contenu += "\nTexte concurrent conservé.\n"
        self.notes[chemin] = note(chemin, contenu)
        if self.mode == "perdue_apres":
            raise IssueIndeterminee("Réponse indisponible")
        return ResultatEcriture("fusion" if self.mode == "fusion" else "enregistre", self.notes[chemin])


@pytest.fixture
def distant(config, monkeypatch):
    for cle, valeur in {"URL": "https://sync.example/mcp", "JETON": "jeton-synthetique-secret",
                        "COFFRE": "coffre-test", "PREFIXE": "genealogie", "ACCORD_TRANSFERT": "oui"}.items():
        monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_" + cle, valeur)
    cfg = replace(config, notes_backend="simple_sync", notes_vivants="masquer",
                  hotes_autorises=["sync.example"], notes_dir=config.data_dir.parent / "coffre-local")
    coffre = Coffre()
    return NotesDistantes(cfg, client_factory=coffre), coffre, cfg


def test_generation_distante_idempotente_et_noms_stables(distant, tree):
    notes, coffre, _ = distant
    notes.generate(tree)
    assert "personnes/I1.md" in coffre.notes
    assert "Naissance" in coffre.notes["personnes/I1.md"].contenu
    avant = dict(coffre.notes)
    nombre = len(coffre.ecritures)
    notes.generate(tree)
    assert coffre.notes == avant
    assert len(coffre.ecritures) == nombre
    tree.personnes["I1"].noms[0].prenoms = "Prénom corrigé"
    notes.generate(tree, "I1")
    assert "Prénom corrigé" in coffre.notes["personnes/I1.md"].contenu
    assert set(coffre.notes) == set(avant)


def test_texte_manuel_et_proprietes_preserves(distant, tree):
    notes, coffre, _ = distant
    notes.generate(tree, "I1")
    chemin = "personnes/I1.md"
    texte = coffre.notes[chemin].contenu
    fin = texte.index("\n---\n", 4)
    texte = texte[:fin] + '\nrelecture: "manuelle"' + texte[fin:] + "\nPiste libre à conserver.\n"
    coffre.notes[chemin] = note(chemin, texte)
    tree.personnes["I1"].noms[0].prenoms = "Autre prénom"
    notes.generate(tree, "I1")
    assert "Piste libre à conserver." in coffre.notes[chemin].contenu
    assert 'relecture: "manuelle"' in coffre.notes[chemin].contenu
    assert coffre.ecritures[-1][2] is not None


def test_lecture_ajout_et_session_reentrante(distant, tree):
    notes, coffre, _ = distant
    notes.executer(lambda: notes.add(tree, "I1", "Piste synthétique", "note"))
    resultat = notes.read(tree, "I1")
    assert "Piste synthétique" in resultat["contenu"]
    assert "Piste synthétique" in coffre.notes["personnes/I1.md"].contenu


def test_coffre_local_et_binaires_ne_sont_pas_transferes(distant, tree):
    notes, coffre, cfg = distant
    cfg.notes_dir.mkdir(parents=True)
    (cfg.notes_dir / "prive.md").write_text("NE PAS IMPORTER", encoding="utf-8")
    notes.generate(tree, "I1")

    def binaire():
        (notes.dir / "image.png").write_bytes(b"image synthetique")

    notes.executer(binaire)
    assert "prive.md" not in coffre.notes
    assert "image.png" not in coffre.notes
    assert all(chemin.endswith(".md") for chemin, _, _ in coffre.ecritures)


def test_suppression_locale_non_propagee(distant, tree):
    notes, coffre, _ = distant
    notes.generate(tree, "I1")
    avant = coffre.notes["personnes/I1.md"]
    notes.executer(lambda: (notes.dir / "personnes/I1.md").unlink())
    assert coffre.notes["personnes/I1.md"] == avant


@pytest.mark.parametrize("chemin", ["../echappe.md", "/absolu.md", "personnes/../echappe.md"])
def test_inventaire_dangereux_refuse(distant, tree, chemin):
    notes, coffre, _ = distant
    coffre.notes[chemin] = note(chemin, "texte")
    with pytest.raises(NotesError):
        notes.generate(tree, "I1")
    assert coffre.ecritures == []


def test_collision_de_casse_refusee(distant, tree):
    notes, coffre, _ = distant
    coffre.notes = {p: note(p, "texte") for p in ("Dossier/note.md", "dossier/NOTE.md")}
    with pytest.raises(NotesError):
        notes.generate(tree, "I1")
    assert coffre.ecritures == []


def test_lien_symbolique_local_non_televerse(distant, tree, tmp_path):
    notes, coffre, _ = distant
    notes.generate(tree, "I1")
    secret = tmp_path / "hors-coffre.txt"
    secret.write_text("Ne doit jamais être transféré", encoding="utf-8")

    def lien():
        (notes.dir / "fuite.md").symlink_to(secret)

    with pytest.raises(NotesError):
        notes.executer(lien)
    assert "fuite.md" not in coffre.notes


def test_vivants_complets_refuses(config, monkeypatch):
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_ACCORD_TRANSFERT", "oui")
    with pytest.raises(NotesError):
        NotesDistantes(replace(config, notes_backend="simple_sync", notes_vivants="complet"))


def test_generation_ne_modifie_pas_arbre(distant, tree):
    notes, _, _ = distant
    avant = copy.deepcopy(tree)
    notes.generate(tree, "I1")
    assert tree == avant


def test_fusion_concurrente_annoncee(distant, tree):
    notes, coffre, _ = distant
    notes.generate(tree, "I1")
    coffre.mode = "fusion"
    resultat = notes.add(tree, "I1", "Ajout disjoint", "note")
    assert "personnes/I1.md" in resultat["synchronisation"]["fusions"]
    assert "Ajout disjoint" in coffre.notes["personnes/I1.md"].contenu
    assert "Texte concurrent conservé." in coffre.notes["personnes/I1.md"].contenu


def test_conflit_conserve_canonique_et_intention_durable(distant, tree):
    notes, coffre, cfg = distant
    notes.generate(tree, "I1")
    chemin = "personnes/I1.md"
    canonique = coffre.notes[chemin]
    coffre.mode = "conflit"
    resultat = notes.add(tree, "I1", "Intention conflictuelle", "note")
    assert chemin in resultat["synchronisation"]["conflits"]
    assert coffre.notes[chemin] == canonique
    assert any("Intention conflictuelle" in n.contenu for p, n in coffre.notes.items() if p != chemin)
    autre = NotesDistantes(cfg, client_factory=coffre)
    etat = autre.synchronisation("etat")
    assert any(c["chemin"] == chemin for c in etat["conflits"])
    nombre = len(coffre.ecritures)
    autre.synchronisation("verifier", chemin)
    assert len(coffre.ecritures) == nombre
    assert autre.synchronisation("abandonner", chemin)["abandonne"] == chemin
    assert not any(c["chemin"] == chemin for c in autre.synchronisation("etat")["conflits"])
    assert coffre.notes[chemin] == canonique


@pytest.mark.parametrize("mode,confirmee", [("perdue_apres", True), ("perdue_avant", False)])
def test_reponse_perdue_jamais_rejouee_et_verification_explicite(distant, tree, mode, confirmee):
    notes, coffre, cfg = distant
    notes.generate(tree, "I1")
    chemin = "personnes/I1.md"
    coffre.mode = mode
    notes.add(tree, "I1", "Intention à vérifier", "note")
    nombre = len(coffre.ecritures)
    autre = NotesDistantes(cfg, client_factory=coffre)
    autre.synchronisation("verifier", chemin)
    assert len(coffre.ecritures) == nombre
    reste = any(c["chemin"] == chemin for c in autre.synchronisation("etat")["conflits"])
    assert reste is not confirmee
    if not confirmee:
        autre.generate(tree, "I1")
        assert len(coffre.ecritures) == nombre


def test_secret_absent_des_resultats_et_journaux(distant, tree, caplog):
    notes, coffre, _ = distant
    resultat = notes.generate(tree, "I1")
    assert "jeton-synthetique-secret" not in repr(resultat) + caplog.text
    assert all("jeton-synthetique-secret" not in contenu for _, contenu, _ in coffre.ecritures)


@pytest.mark.parametrize("action", ["generer", "ajouter"])
def test_fiche_preexistante_non_reconnue_jamais_reecrite(distant, tree, action):
    notes, coffre, _ = distant
    original = note("personnes/I1.md", "# Mon document\n\nTexte privé sans marqueurs.\n")
    coffre.notes[original.chemin] = original
    with pytest.raises(NotesError, match="non reconnue"):
        if action == "generer":
            notes.generate(tree, "I1")
        else:
            notes.add(tree, "I1", "Ajout")
    assert coffre.notes[original.chemin] == original
    assert not coffre.ecritures


def test_cache_prive_exclu_du_depot_arbre(distant, tree):
    import subprocess

    from genealogiste_mcp.tree.store import TreeStore

    notes, _, cfg = distant
    store = TreeStore(cfg.data_dir)
    store.ensure()
    notes.generate(tree, "I1")
    rel = (notes.dir / "personnes/I1.md").relative_to(cfg.data_dir).as_posix()
    resultat = subprocess.run(["git", "check-ignore", "--", rel], cwd=cfg.data_dir, capture_output=True)
    assert resultat.returncode == 0


def test_cache_modifie_apres_interruption_conserve_sans_envoi(distant, tree):
    notes, coffre, cfg = distant
    notes.generate(tree, "I1")
    chemin = "personnes/I1.md"
    canonique = coffre.notes[chemin]
    (notes.dir / chemin).write_text(canonique.contenu + "\nIntention après interruption.\n", encoding="utf-8")
    nombre = len(coffre.ecritures)
    autre = NotesDistantes(cfg, client_factory=coffre)
    resultat = autre.generate(tree, "I1")
    assert resultat["erreurs"]
    assert len(coffre.ecritures) == nombre and coffre.notes[chemin] == canonique
    assert any(c["chemin"] == chemin for c in autre.synchronisation()["conflits"])
    autre.synchronisation("abandonner", chemin)
    autre.generate(tree, "I1")
    assert not autre.synchronisation()["conflits"]


def test_erreur_metier_ne_publie_pas_les_modifications_partielles(distant, tree):
    notes, coffre, _ = distant
    notes.generate(tree, "I1")
    nombre = len(coffre.ecritures)

    def operation():
        (notes.dir / "brouillon.md").write_text("Brouillon interrompu", encoding="utf-8")
        return {"erreur": "Validation refusée"}

    resultat = notes.executer(operation)
    assert resultat["erreur"] == "Validation refusée"
    assert "brouillon.md" in resultat["synchronisation"]["bloquees"]
    assert len(coffre.ecritures) == nombre and "brouillon.md" not in coffre.notes


def test_application_arbre_et_worker_distant_sans_interblocage(distant, tree, monkeypatch):
    from genealogiste_mcp import server, simple_sync

    _, coffre, cfg = distant
    monkeypatch.setenv("GENEALOGISTE_SIMPLE_SYNC_AUTO", "oui")
    monkeypatch.setattr(simple_sync, "Client", coffre)
    cfg.notes_attente = 5
    a = server.App(cfg, sleeper=lambda _: None)
    a.store.write(tree)
    a.store.commit("Fixture synthétique")
    server.set_app(a)
    try:
        proposition = server.arbre_proposer(
            [{"op": "modifier_personne", "id": "I1", "noms": [{"prenoms": "Jean corrigé", "nom": "MARTIN"}]}],
            "Correction synthétique", "Recette du worker distant")
        resultat = server.arbre_appliquer(proposition["jeton"])
        a.attendre_notes(5)
        assert resultat.get("commit")
        assert "Jean corrigé" in coffre.notes["personnes/I1.md"].contenu
        assert a.notes_etats[proposition["jeton"]]["etat"] == "terminee"
    finally:
        server.set_app(None)


def test_ajout_trop_volumineux_ne_bloque_pas_le_coffre(distant, tree):
    notes, coffre, _ = distant
    notes.generate(tree, "I1")
    original = coffre.notes["personnes/I1.md"].contenu
    with pytest.raises(NotesError):
        notes.add(tree, "I1", "x" * (2 * 1024 * 1024))
    assert notes.read(tree, "I1")["contenu"] == original
    assert not notes.synchronisation()["conflits"]


@pytest.mark.parametrize("texte,section", [("", "note"), ("texte", "invalide")])
def test_ajout_invalide_sans_creation_ni_intention(distant, tree, texte, section):
    notes, coffre, _ = distant
    with pytest.raises(NotesError):
        notes.add(tree, "I1", texte, section)
    assert not coffre.ecritures and not notes.synchronisation()["conflits"]


def test_ajout_fiche_masquee_sans_creation(distant, tree):
    notes, coffre, _ = distant
    tree.personnes["I1"].vivant = "Y"
    with pytest.raises(NotesError, match="vivante"):
        notes.add(tree, "I1", "Non publié")
    assert not coffre.ecritures and not notes.synchronisation()["conflits"]


def test_copie_de_conflit_patronyme_reste_intacte(distant, tree):
    notes, coffre, _ = distant
    notes.generate(tree)
    chemin = "patronymes/MARTIN (conflict 2026-12-29 1230 recette).md"
    copie = note(chemin, coffre.notes["patronymes/MARTIN.md"].contenu + "\nProposition à relire.\n")
    coffre.notes[chemin] = copie
    notes.generate(tree)
    assert coffre.notes[chemin] == copie
    visibles = notes.executer(lambda: {"notes": [p.relative_to(notes.dir).as_posix() for p in notes.dir.rglob("*.md")]})
    assert chemin not in visibles["notes"]


def test_verification_clot_suppression_differee_confirmee(distant, tree):
    """Une suppression différée se clôt par verifier dès que la note a disparu du coffre distant ; tant qu'elle
    existe, l'intention reste. Aucune écriture ni suppression distante n'est émise."""
    notes, coffre, _ = distant
    notes.generate(tree, "I1")
    chemin = "personnes/I1.md"
    notes.executer(lambda: (notes.dir / chemin).unlink())
    assert [c["etat"] for c in notes.synchronisation("etat")["conflits"]] == ["suppression_differee"]
    nombre = len(coffre.ecritures)
    r = notes.synchronisation("verifier", chemin)
    assert "confirme" not in r and r["conflits"][0]["etat"] == "suppression_differee"
    assert "supprimer" in r["note"] and chemin in coffre.notes
    del coffre.notes[chemin]  # suppression faite à la main dans Obsidian
    r = notes.synchronisation("verifier", chemin)
    assert r["confirme"] == chemin and r["suppression"] is True
    assert notes.synchronisation("etat")["conflits"] == []
    assert not (notes.dir / chemin).exists() and len(coffre.ecritures) == nombre
    assert "erreurs" not in notes.generate(tree, "I2")  # les écritures reprennent
