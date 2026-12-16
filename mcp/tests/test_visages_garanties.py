"""Garanties de confidentialité du parcours local des visages (#453, critères 6 à 8).

Réseau bloqué pendant l'analyse, cloisonnement entre arbres, chemins, vivants, fichiers privés, purge et
absence de données biométriques dans les sorties. Tout est synthétique : faux moteur, faux vecteurs.
"""

import ctypes.util
import json
import subprocess
import sys
import traceback
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from visages_faux import (
    CADRE_A,
    CADRE_B,
    CADRE_B_CORRIGE,
    CADRE_C,
    CADRE_D,
    CADRE_PORTRAIT,
    ESPACE,
    MEDIAS,
    SEUIL,
    creer_scene,
    interdire_reseau,
    valeurs_sensibles,
)

import genealogiste_mcp.visages as visages
import genealogiste_mcp.visages_processus as visages_processus
from genealogiste_mcp import outils
from genealogiste_mcp.chemins import CheminAmbigu, CheminRefuse
from genealogiste_mcp.visages import Vecteur, identifiant_zone
from genealogiste_mcp.visages_index import IndexVisages
from genealogiste_mcp.visages_interface import ChoixRevue
from genealogiste_mcp.visages_parcours import ZoneDetectee, regrouper_inconnus, revoir_groupes
from genealogiste_mcp.visages_registre import Registre
from genealogiste_mcp.visages_revue import Portrait

RACINE = Path(__file__).resolve().parents[2]


@pytest.fixture
def scene(app_famille, tmp_path, monkeypatch):
    return creer_scene(app_famille, tmp_path, monkeypatch)


@pytest.fixture
def sans_reseau(monkeypatch):
    return interdire_reseau(monkeypatch)


def revue_complete(scene):
    scene.constituer_galerie()
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_A: ChoixRevue("I1", "accepte", "ressemblance avec le portrait légendé"),
                      CADRE_B: ChoixRevue("I2", "accepte", "nommée au dos du tirage", True, CADRE_B_CORRIGE),
                      CADRE_C: ChoixRevue("I3", "rejete", "trop âgé pour ce cliché"), CADRE_D: None}
    assert scene.revoir("O1", photo, zones) == 3
    scene.reponses = {}
    return photo, zones


def options_groupes(scene):
    return dict(seuil=SEUIL, minimum=2, **scene.droits)


# --- Réseau -------------------------------------------------------------------------------------------------


def test_parcours_local_sans_aucune_ouverture_de_socket(scene, sans_reseau, monkeypatch, capsys, caplog):
    """Premier démarrage compris : registre et index vides, clé neuve, aucun modèle à récupérer."""
    assert scene.registre.historique() == [] and scene.index.lister(ESPACE) == []
    revue_complete(scene)
    scene.analyser("O4")
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.revoir_groupe", lambda apercus: [])
    assert regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE,
                              **options_groupes(scene))[0]
    revoir_groupes(scene.config, scene.arbre, scene.registre, scene.index, ESPACE, **options_groupes(scene))
    assert sans_reseau == []
    assert all(requete["operation"] == "analyser" and requete["photo"] in MEDIAS.values()
               for requete in scene.moteur.requetes)
    sorties = capsys.readouterr()
    assert sorties.out == "" and sorties.err == "" and caplog.records == []


def test_analyse_refusee_hors_backend_fichier(scene, sans_reseau):
    """Aucune lecture implicite de Gramps Web : l'analyse exige un arbre déjà chargé localement."""
    scene.app.config = replace(scene.config, backend="gramps", gramps_url="https://gramps.example")
    with pytest.raises(ValueError, match="backend fichier"):
        scene.analyser("O1")
    with pytest.raises(ValueError, match="backend fichier"):
        regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE, **options_groupes(scene))
    with pytest.raises(ValueError, match="[Bb]ackend fichier"):
        scene.revoir("O1", None, [])
    assert scene.moteur.requetes == [] and sans_reseau == []


def test_commande_de_calcul_lancee_dans_un_espace_reseau_isole(tmp_path, monkeypatch):
    detection, reconnaissance = tmp_path / "d", tmp_path / "r"
    detection.write_bytes(b"d")
    reconnaissance.write_bytes(b"r")
    import hashlib

    sha_d, sha_r = hashlib.sha256(b"d").hexdigest(), hashlib.sha256(b"r").hexdigest()
    monkeypatch.setattr(visages, "YUNET_AUTORISE", sha_d)
    monkeypatch.setattr(visages, "SFACE_AUTORISE", sha_r)
    monkeypatch.setattr(visages_processus, "find_spec", lambda nom: object())
    monkeypatch.setattr(visages_processus.shutil, "which", lambda nom: "/usr/bin/unshare")
    appels = []

    def lancer(commande, **options):
        appels.append((commande, options))
        return subprocess.CompletedProcess(commande, 0, stdout="{}", stderr="")

    monkeypatch.setattr(visages_processus.subprocess, "run", lancer)
    requete = {"operation": "analyser", "detection": str(detection), "sha_detection": sha_d,
               "reconnaissance": str(reconnaissance), "sha_reconnaissance": sha_r}
    assert visages_processus.executer(requete) == {}
    (commande, options), = appels
    assert commande[:4] == ["/usr/bin/unshare", "--user", "--map-root-user", "--net"]
    assert commande[4:] == [sys.executable, "-m", "genealogiste_mcp.visages_processus", "--enfant"]
    assert options["close_fds"] is True and options["capture_output"] is True
    monkeypatch.setattr(visages_processus.shutil, "which", lambda nom: None)
    with pytest.raises(RuntimeError, match="réseau isolé indisponible"):
        visages_processus.executer(requete)
    assert len(appels) == 1


FAUX_CV2 = '''
import errno, socket, sys

sys.tentatives_reseau = []


def tenter(etape):
    try:
        socket.socket().close()
        sys.tentatives_reseau.append([etape, "ouvert"])
    except OSError as exc:
        sys.tentatives_reseau.append([etape, errno.errorcode.get(exc.errno, str(exc.errno))])


tenter("import")
__version__ = "faux"
COLOR_RGB2BGR = 1


def cvtColor(image, conversion):
    return image


class _Detecteur:
    def setInputSize(self, dimensions):
        pass

    def detect(self, image):
        tenter("detection")
        return 1, [[1, 2, 8, 9, 3, 4, 3, 4, 3, 4, 3, 4, 3, 4, 0.95]]


class _Sortie:
    def reshape(self, _n):
        return [0.5] * 128


class _Reconnaisseur:
    def alignCrop(self, image, face):
        return image

    def feature(self, image):
        tenter("extraction")
        return _Sortie()


class FaceDetectorYN:
    @staticmethod
    def create(*arguments):
        tenter("chargement")
        return _Detecteur()


class FaceRecognizerSF:
    @staticmethod
    def create(*arguments):
        return _Reconnaisseur()
'''

ENFANT = '''
import io, json, socket, sys

sys.path.insert(0, sys.argv[1])
import genealogiste_mcp.visages as visages
import genealogiste_mcp.visages_processus as processus

requete = json.loads(sys.argv[2])
visages.YUNET_AUTORISE, visages.SFACE_AUTORISE = requete["sha_detection"], requete["sha_reconnaissance"]
socket.socket().close()
sys.stdin = io.StringIO(sys.argv[2])
processus._enfant()
print(json.dumps(sys.tentatives_reseau))
'''


@pytest.mark.skipif(sys.platform != "linux" or not ctypes.util.find_library("seccomp"),
                    reason="libseccomp disponible sous Linux")
def test_enfant_bloque_le_reseau_avant_le_premier_chargement_du_moteur(tmp_path):
    """Un moteur qui tenterait un téléchargement à l'import, au chargement ou au calcul est refusé (EPERM)."""
    import hashlib

    from PIL import Image

    faux = tmp_path / "faux"
    faux.mkdir()
    (faux / "cv2.py").write_text(FAUX_CV2, encoding="utf-8")
    (faux / "numpy.py").write_text("float32 = float\n\n\ndef asarray(valeur, **options):\n    return valeur\n",
                                   encoding="utf-8")
    photos = tmp_path / "photos"
    photos.mkdir()
    Image.new("L", (20, 20), 128).save(photos / "photo.png")
    (tmp_path / "d").write_bytes(b"d")
    (tmp_path / "r").write_bytes(b"r")
    requete = {"operation": "analyser", "racines": [str(photos)], "photo": "photo.png",
               "detection": str(tmp_path / "d"), "sha_detection": hashlib.sha256(b"d").hexdigest(),
               "reconnaissance": str(tmp_path / "r"), "sha_reconnaissance": hashlib.sha256(b"r").hexdigest()}
    resultat = subprocess.run([sys.executable, "-c", ENFANT, str(faux), json.dumps(requete)],
                              capture_output=True, text=True, timeout=60, check=False)
    assert resultat.returncode == 0, resultat.stderr
    analyse, tentatives = map(json.loads, resultat.stdout.splitlines())
    assert len(analyse["visages"]) == 1 and len(analyse["visages"][0]["vecteur"]) == 128
    assert tentatives == [[etape, "EPERM"] for etape in ("import", "chargement", "detection", "extraction")]


# --- Sorties sans donnée biométrique ------------------------------------------------------------------------


def test_representations_sans_valeurs_de_vecteur():
    vecteur = Vecteur(ESPACE, (0.987654321, 0.0543219876))
    zone = ZoneDetectee("a" * 64, CADRE_A, 0.9, vecteur)
    portrait = Portrait("a" * 64, "b" * 64, "I1", vecteur)
    for objet in (vecteur, zone, portrait, [vecteur], {"zone": zone}):
        texte = repr(objet) + str(objet) + f"{objet}"
        assert "0.98765" not in texte and "0.05432" not in texte
    assert vecteur == Vecteur(ESPACE, (0.987654321, 0.0543219876)) and vecteur != Vecteur(ESPACE, (1.0, 0.0))


def messages(exc: BaseException) -> str:
    """Tout ce qu'un journal ou un terminal recevrait de l'exception, causes et contextes compris."""
    return "".join(traceback.format_exception(exc)) + repr(exc) + repr(exc.args)


@pytest.mark.parametrize("vecteur", [[float("nan"), 0.987654321], [0.987654321], [0.0, 0.0],
                                     [0.987654321, 0.0543219876, 0.123454321]])
def test_vecteur_invalide_du_moteur_ni_divulgue_ni_indexe(scene, monkeypatch, vecteur):
    def moteur(requete):
        resultat = scene.moteur(requete)
        resultat["visages"][1]["vecteur"] = vecteur
        return resultat

    monkeypatch.setattr("genealogiste_mcp.visages_parcours.executer", moteur)
    with pytest.raises(ValueError, match="Vecteur") as erreur:
        scene.analyser("O1")
    assert not [valeur for valeur in (*valeurs_sensibles(), "0.123454321") if valeur in messages(erreur.value)]
    assert scene.index.lister(ESPACE) == []


def test_echecs_du_processus_isole_sans_fuite(tmp_path, monkeypatch):
    monkeypatch.setattr(visages_processus.shutil, "which", lambda nom: "/usr/bin/unshare")
    fuite = '{"visages": [{"vecteur": [0.987654321, 0.0543219876]}]'

    def echec(commande, **options):
        return subprocess.CompletedProcess(commande, 1, stdout=fuite, stderr="Traceback 0.987654321")

    def tronque(commande, **options):
        return subprocess.CompletedProcess(commande, 0, stdout=fuite, stderr="")

    def liste(commande, **options):
        return subprocess.CompletedProcess(commande, 0, stdout="[0.987654321]", stderr="")

    def lent(commande, **options):
        raise subprocess.TimeoutExpired(commande, options["timeout"], output=fuite, stderr="0.987654321")

    for lancement, motif in ((echec, "échoué"), (tronque, "Réponse invalide"), (liste, "Réponse invalide"),
                             (lent, "Délai dépassé")):
        monkeypatch.setattr(visages_processus.subprocess, "run", lancement)
        with pytest.raises(RuntimeError, match=motif) as erreur:
            visages_processus.executer({"operation": "verifier_isolation"})
        exc = erreur.value
        assert exc.__cause__ is None and exc.__context__ is None, motif
        assert "0.98765" not in messages(exc) and "0.05432" not in messages(exc)
        assert not any("0.98765" in str(valeur) for valeur in vars(exc).values())


def test_fichiers_prives_chiffres_et_arbre_intact(scene):
    etat_avant = scene.app.store._git("status", "--porcelain")
    fichiers_avant = sorted(p for p in scene.config.data_dir.rglob("*") if ".git" not in p.parts)
    revue_complete(scene)
    assert scene.app.store._git("status", "--porcelain") == etat_avant
    assert sorted(p for p in scene.config.data_dir.rglob("*") if ".git" not in p.parts) == fichiers_avant
    scene.verifier_originaux()
    fichiers = sorted(scene.prive.iterdir())
    assert {f.suffix for f in fichiers} == {".sqlite", ".fernet", ".lock"}
    clair = (*valeurs_sensibles(), "chercheuse", "légende", "ressemblance", "nommée", "faux-moteur",
             "groupe.png", "portrait", "cosinus", '"I1"', '"O1"')
    for fichier in fichiers:
        assert fichier.stat().st_mode & 0o077 == 0, fichier.name
        contenu = fichier.read_bytes()
        assert not [mot for mot in clair if mot.encode() in contenu], fichier.name


def test_repertoires_non_prives_ou_lies_refuses(tmp_path):
    cle = Fernet.generate_key()
    public = tmp_path / "public"
    public.mkdir(mode=0o755)
    public.chmod(0o755)
    with pytest.raises(ValueError, match="non privé"):
        IndexVisages(public, "a" * 64, cle)
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)
    lien = tmp_path / "lien"
    lien.symlink_to(prive, target_is_directory=True)
    for classe in (IndexVisages, Registre):
        with pytest.raises(ValueError, match="lien symbolique"):
            classe(lien, "a" * 64, cle)
        with pytest.raises(ValueError, match="inexistant"):
            classe(tmp_path / "absent", "a" * 64, cle)
        with pytest.raises(ValueError, match="arbre invalide"):
            classe(prive, "../autre", cle)
    assert list(prive.iterdir()) == []


# --- Cloisonnement entre arbres -----------------------------------------------------------------------------


def test_cloisonnement_entre_arbres_dans_un_meme_repertoire(scene):
    photo, zones = revue_complete(scene)
    autre_registre = Registre(scene.prive, "b" * 64, scene.cle)
    autre_index = IndexVisages(scene.prive, "b" * 64, scene.cle)
    assert autre_registre.historique() == [] and autre_index.lister(ESPACE) == []
    assert autre_index.lire(zones[0].identifiant, ESPACE) is None
    assert regrouper_inconnus(scene.config, scene.arbre, autre_registre, autre_index, ESPACE,
                              **options_groupes(scene)) == ([], [])
    premier_registre, premier_index = scene.registre, scene.index
    scene.registre, scene.index = autre_registre, autre_index
    assert scene.revoir("O1", photo, zones) == 0
    assert all(candidats == [] for candidats in scene.presentes.values())

    decisions = len(premier_registre.historique())
    assert autre_index.purger() == 0 and autre_registre.purger(tout=True) == 0
    assert len(premier_registre.historique()) == decisions and len(premier_index.lister(ESPACE)) == 5  # le vecteur du cadre corrigé a été retiré


def test_index_ou_registre_recopie_sous_un_autre_arbre_refuse(scene):
    _, zones = revue_complete(scene)
    for suffixe in (".sqlite", ".fernet"):
        (scene.prive / ("b" * 64 + suffixe)).write_bytes((scene.prive / ("a" * 64 + suffixe)).read_bytes())
        (scene.prive / ("b" * 64 + suffixe)).chmod(0o600)
    autre_index = IndexVisages(scene.prive, "b" * 64, scene.cle)
    with pytest.raises(ValueError, match="Index incompatible"):
        autre_index.lire(zones[0].identifiant, ESPACE)
    with pytest.raises(ValueError, match="Index incompatible"):
        autre_index.lister(ESPACE)
    with pytest.raises(ValueError, match="Registre incompatible"):
        Registre(scene.prive, "b" * 64, scene.cle).historique()


# --- Chemins ------------------------------------------------------------------------------------------------


def test_chemins_ambigus_distants_ou_sortants_refuses_avant_le_calcul(scene, tmp_path):
    from PIL import Image

    scene.config.media_dir.mkdir(exist_ok=True)
    Image.new("L", (200, 60), 7).save(scene.config.media_dir / "groupe.png")
    with pytest.raises(CheminAmbigu):
        scene.analyser("O1")
    (scene.config.media_dir / "groupe.png").unlink()

    exterieur = tmp_path / "exterieur.png"
    Image.new("L", (200, 60), 9).save(exterieur)
    (scene.config.data_dir / "lien.png").symlink_to(exterieur)
    for reference, motif in (("lien.png", "absente ou illisible"), (str(exterieur), "hors des répertoires"),
                             ("../exterieur.png", "hors des répertoires"),
                             ("https://example.org/groupe.png", "fichier local"),
                             ("file:///etc/passwd", "fichier local"), ("absente.png", "absente ou illisible")):
        scene.arbre.medias["O1"].fichier = reference
        with pytest.raises(ValueError, match=motif) as erreur:
            scene.analyser("O1")
        assert isinstance(erreur.value, CheminRefuse) == (motif == "hors des répertoires")
    assert scene.moteur.requetes == [] and scene.index.lister(ESPACE) == []
    scene.verifier_originaux()


# --- Vivants et éléments privés -----------------------------------------------------------------------------


def test_vivants_et_prives_refuses_avant_le_calcul(scene):
    with pytest.raises(ValueError, match="vivante"):
        scene.analyser("O1", ["I9"])
    with pytest.raises(ValueError, match="inconnue"):
        scene.analyser("O1", ["I404"])
    scene.arbre.personnes["I1"].prive = True
    with pytest.raises(ValueError, match="privée"):
        scene.analyser("O1", ["I1"])
    scene.arbre.personnes["I1"].prive = False
    scene.arbre.personnes["I9"].medias.append("O1")
    with pytest.raises(ValueError, match="vivante"):
        scene.analyser("O1")
    scene.arbre.personnes["I9"].medias.clear()
    scene.arbre.medias["O1"].prive = True
    with pytest.raises(ValueError, match="privé"):
        scene.analyser("O1")
    with pytest.raises(ValueError, match="inconnu"):
        scene.analyser("O404")
    scene.droits["droits_confirmes"] = False
    with pytest.raises(ValueError, match="Droits"):
        scene.analyser("O2")
    scene.droits.update(droits_confirmes=True, justification_inconnus="  ")
    with pytest.raises(ValueError, match="Droits"):
        scene.analyser("O2")
    assert scene.moteur.requetes == [] and scene.index.lister(ESPACE) == []


def test_identification_manuelle_d_un_vivant_refusee_sans_trace(scene):
    photo, zones = scene.analyser("O1")
    scene.reponses = {CADRE_A: ChoixRevue("I9", "accepte", "ressemblance", True, CADRE_A)}
    with pytest.raises(ValueError, match="vivante"):
        scene.revoir("O1", photo, zones)
    assert scene.registre.historique() == []


def test_vivant_ou_prive_apparu_apres_indexation_ecarte_des_groupes_et_de_la_galerie(scene):
    photo, zones = revue_complete(scene)
    _, zones_album = scene.analyser("O4")
    inconnus = {zones[3].identifiant, zones_album[0].identifiant}
    groupes, _ = regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE,
                                    **options_groupes(scene))
    assert [set(groupe) for groupe in groupes] == [inconnus]

    scene.arbre.personnes["I9"].medias.append("O4")
    groupes, isoles = regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE,
                                         **options_groupes(scene))
    assert groupes == [] and zones_album[0].identifiant not in isoles
    scene.arbre.personnes["I9"].medias.clear()
    scene.arbre.medias["O4"].prive = True
    groupes, isoles = regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE,
                                         **options_groupes(scene))
    assert groupes == [] and zones_album[0].identifiant not in isoles

    scene.revoir("O1", photo, zones)
    assert [c.personne for c in scene.presentes[CADRE_D]] == ["I1", "I3"]
    scene.arbre.personnes["I3"].prive = True
    scene.arbre.medias["O2"].prive = True
    scene.revoir("O1", photo, zones)
    assert scene.presentes[CADRE_D] == []


# --- Purge --------------------------------------------------------------------------------------------------


def chiffres(scene) -> list[bytes]:
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(scene.prive / ("a" * 64 + ".sqlite"))) as base:
        return [valeur for (valeur,) in base.execute("SELECT valeur FROM vecteurs")]


@pytest.fixture(params=["effacement par défaut", "sans effacement par défaut"])
def sqlite_sans_effacement(request, monkeypatch):
    """Rejoue le test sur un SQLite compilé sans SECURE_DELETE (Python distribué par uv, intégration continue)."""
    if request.param == "effacement par défaut":
        return
    import sqlite3

    ouvrir = sqlite3.connect

    def connecter(*args, **kwargs):
        base = ouvrir(*args, **kwargs)
        base.execute("PRAGMA secure_delete=OFF")
        return base

    monkeypatch.setattr("genealogiste_mcp.visages_index.sqlite3.connect", connecter)


def test_purge_par_visage_personne_et_complete(scene, monkeypatch, sqlite_sans_effacement):
    photo, zones = revue_complete(scene)
    zone_a = zones[0].identifiant
    blocs = chiffres(scene)
    assert len(blocs) == 5  # six zones calculées, moins celle dont le cadre a été corrigé
    fichier_index = scene.prive / ("a" * 64 + ".sqlite")
    fichier_registre = scene.prive / ("a" * 64 + ".fernet")

    assert scene.index.supprimer(zone_a) and scene.registre.purger(zone=zone_a) == 1
    assert scene.index.lire(zone_a, ESPACE) is None
    assert not [d for d in scene.registre.historique() if d.zone == zone_a]
    assert len([bloc for bloc in blocs if bloc in fichier_index.read_bytes()]) == 4

    assert scene.registre.purger(personne="I3") == 2
    assert {d.personne for d in scene.registre.historique()} == {"I1", "I2"}

    ancien_registre = fichier_registre.read_bytes()
    assert scene.index.purger() == 4 and scene.registre.purger(tout=True) == 2
    assert not [bloc for bloc in blocs if bloc in fichier_index.read_bytes()]
    assert fichier_registre.read_bytes() != ancien_registre
    assert scene.registre.historique() == [] and scene.index.lister(ESPACE) == []
    assert not list(scene.prive.glob(".visages-*"))

    assert scene.revoir("O1", photo, zones) == 0
    assert all(candidats == [] for candidats in scene.presentes.values())
    assert regrouper_inconnus(scene.config, scene.arbre, scene.registre, scene.index, ESPACE,
                              **options_groupes(scene)) == ([], [])
    scene.verifier_originaux()


def test_purge_d_une_zone_retire_aussi_ses_scissions(scene, monkeypatch):
    _, zones = scene.analyser("O1")
    _, zones_album = scene.analyser("O4")
    paire = {zones[3].identifiant, zones_album[0].identifiant}
    monkeypatch.setattr("genealogiste_mcp.visages_parcours.revoir_groupe",
                        lambda apercus: [(apercus[0][0], apercus[1][0])])
    assert revoir_groupes(scene.config, scene.arbre, scene.registre, scene.index, ESPACE,
                          **options_groupes(scene)) == 1
    assert scene.registre.exclusions(paire) == {frozenset(paire)}
    scene.registre.purger(zone=zones_album[0].identifiant)
    assert scene.registre.exclusions(paire) == set()
    assert identifiant_zone(scene.analyser("O4")[0].empreinte, CADRE_PORTRAIT) == zones_album[0].identifiant


# --- Intégration continue hors ligne et absence d'outil MCP -------------------------------------------------


def test_aucun_poids_ni_modele_dans_le_depot():
    suffixes = {".onnx", ".dat", ".caffemodel", ".pb", ".pt", ".pth", ".npy", ".npz", ".bz2", ".tflite", ".h5"}
    trouves = [p for dossier in ("mcp/src", "mcp/tests", "docs", "scripts") for p in (RACINE / dossier).rglob("*")
               if p.suffix.lower() in suffixes]
    assert trouves == []


def test_modules_de_calcul_sans_client_reseau():
    """Hors lanceur et volet Gramps Web, aucun module de visages n'emploie de client HTTP."""
    for fichier in (RACINE / "mcp/src/genealogiste_mcp").glob("visages*.py"):
        if fichier.name in {"visages_gramps.py", "visages_cli.py"}:
            continue
        texte = fichier.read_text(encoding="utf-8")
        assert not [mot for mot in ("httpx", "urllib", "requests", "HttpClient", "http.client") if mot in texte], \
            fichier.name


def test_seuls_outils_mcp_de_visages_comparer_et_suggerer_sur_accord():
    """Trois outils sans écriture, soumis à l'accord de l'utilisateur à chaque appel et refusés sans surveillance.
    Indexation, décisions d'identité, rattachement, purge et révocation restent hors MCP."""
    NOMS = ["visages_comparer", "visages_comparer_dossier", "visages_suggerer"]
    assert sorted(nom for nom in outils.OUTILS if "visage" in nom) == NOMS
    for nom in NOMS:
        assert outils.OUTILS[nom][1] == outils.ECRITURE and outils.decision(nom) == outils.ASK
        assert nom not in outils.CONDITIONS
        assert outils.PREFIXE_PLUGIN + nom in outils.profil_sans_surveillance()["permissions"]["deny"]
    serveur = (RACINE / "mcp/src/genealogiste_mcp/server.py").read_text(encoding="utf-8")
    assert serveur.count("visages_outils.") == 3
    assert not [mot for mot in ("visages_registre", "visages_index", "visages_parcours", "visages_rattachement",
                                "visages_gramps", "enregistrer_decision") if mot in serveur]
    scripts = (RACINE / "mcp/pyproject.toml").read_text(encoding="utf-8")
    assert 'genealogiste-visages = "genealogiste_mcp.visages_cli:main"' in scripts
