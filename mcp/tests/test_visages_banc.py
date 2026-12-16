"""Banc des scores de visages (#453) : corpus entièrement synthétique, faux moteur déterministe.

Aucune image réelle, aucun poids, aucun résultat : seuls le contrat avec le lanceur d'évaluation et les
garanties de confidentialité sont vérifiés.
"""

import hashlib
import json
import os
import random
import re
from dataclasses import asdict

import pytest
from PIL import Image
from test_visages_evaluation_cli import ecrire, regle
from visages_faux import interdire_reseau

from genealogiste_mcp import visages_banc as banc
from genealogiste_mcp import visages_evaluation_cli as cli
from genealogiste_mcp.chemins import localiser
from genealogiste_mcp.visages import DLIB_REPERES_AUTORISE, SFACE_AUTORISE, YUNET_AUTORISE, Espace
from genealogiste_mcp.visages_evaluation import intersection_union, lire_regle

MEMBRES = {"pere": 40, "aine": 12, "cadet": 10, "cousin": 11, "tante": 35}
RELATIONS = [("pere", "aine", "parent_enfant"), ("pere", "cadet", "parent_enfant"), ("aine", "cadet", "fratrie"),
             ("cousin", "aine", "cousins"), ("cousin", "cadet", "cousins")]
CADRE, CADRE_VOISIN = [10, 10, 40, 50], [65, 10, 40, 50]
ESPACES = {"opencv": Espace("opencv-sface", "faux-1", SFACE_AUTORISE, "faux-pretraitement", 16),
           "dlib": Espace("dlib-resnet", "faux-2", "f" * 64, "faux-pretraitement", 16)}
SECRETS = ("FAM-", "PERS-", "ZONE-", "PHOTO-", "PRISE-", "albums", ".png")


def annotations(*, dates=True):
    """Douze familles de cinq personnes ; par famille, une scène de groupe avec un visage non identifié."""
    lignes = [{"type": "entete", "format": "genealogiste-visages-annotations/1"}]
    for f in range(12):
        famille = f"FAM-{f:02d}"
        for membre, age in MEMBRES.items():
            personne = f"{famille}/PERS-{membre}"
            naissance = 1900 + f - age
            roles = ["requete"] * 3 if membre == "tante" else ["reference", "requete", "requete"]
            for i, role in enumerate(roles):
                zone = {"type": "zone", "zone": f"{personne}/ZONE-{i}", "photo": f"{personne}/PHOTO-{i}",
                        "capture": f"{personne}/PRISE-{i}", "famille": famille, "personne": personne,
                        "age": age + 12 * i, "role": role, "cadre": CADRE, "taille": "moyen", "pose": "face",
                        "qualite": "bonne"}
                if dates:
                    zone["prise_de_vue"] = [naissance + age + 12 * i, naissance + age + 12 * i + 1]
                lignes.append(zone)
            if dates:
                lignes.append({"type": "personne", "personne": personne, "naissance": [naissance, naissance],
                               "deces": [naissance + 70, naissance + 75]})
        groupe = {"type": "zone", "photo": f"{famille}/PHOTO-groupe", "capture": f"{famille}/PRISE-groupe",
                  "famille": famille}
        lignes.append({**groupe, "zone": f"{famille}/ZONE-groupe-a", "personne": f"{famille}/PERS-pere", "age": 50,
                       "role": "requete", "cadre": CADRE, "incertain": f % 2 == 0})
        lignes.append({**groupe, "zone": f"{famille}/ZONE-groupe-b", "personne": None, "cadre": CADRE_VOISIN})
        lignes += [{"type": "relation", "a": f"{famille}/PERS-{a}", "b": f"{famille}/PERS-{b}", "relation": r}
                   for a, b, r in RELATIONS]
    return lignes


def image_distincte(rang: int) -> Image.Image:
    """Motif pseudo-aléatoire propre à chaque rang : aucune image du corpus n'est la copie d'une autre."""
    points = random.Random(f"image:{rang}").randbytes(12 * 9)
    return Image.frombytes("L", (12, 9), points).resize((120, 90), Image.Resampling.NEAREST).convert("RGB")


class FauxExecuter:
    """Remplace `visages_processus.executer` : un visage par zone annotée, vecteur propre à la personne.

    Les zones « aine/ZONE-2 » ne sont pas détectées ; le portrait « pere/ZONE-0 » reçoit une fausse détection.
    """

    def __init__(self, zones: list[dict], fichiers: dict[str, str], espace: Espace, graine: int) -> None:
        self.espace, self.requetes = espace, []
        self.visages: dict[str, list[tuple[list, list[float], bool]]] = {}
        for zone in zones:
            base = random.Random(f"{graine}:{zone['personne'] or zone['zone']}")
            bruit = random.Random(f"{graine}:bruit:{zone['zone']}")
            vecteur = [base.gauss(0, 1) + bruit.gauss(0, 0.15) for _ in range(espace.dimension)]
            self.visages.setdefault(fichiers[zone["photo"]], []).append(
                (zone["cadre"], vecteur, not zone["zone"].endswith("aine/ZONE-2")))
            if zone["zone"].endswith("pere/ZONE-0"):
                self.visages[fichiers[zone["photo"]]].append(([80, 60, 20, 20], [1.0] * espace.dimension, True))

    def __call__(self, requete: dict, **options) -> dict:
        self.requetes.append(requete)
        contenu = localiser(requete["racines"], requete["photo"]).read_bytes()
        visages = self.visages[requete["photo"]]

        def sur_cadre(cadre):
            return next((vecteur for vrai, vecteur, _ in visages
                         if intersection_union(tuple(map(float, cadre)), tuple(map(float, vrai))) >= 0.5), None)

        return {"empreinte": hashlib.sha256(contenu).hexdigest(), "dimensions": [120, 90], "orientation": 1,
                "espace": asdict(self.espace),
                "visages": [{"region": {"x": x + 1.0, "y": y + 1.0, "largeur": float(largeur),
                                        "hauteur": float(hauteur), "reperes": [0.0] * 10, "confiance": 0.9},
                             "vecteur": vecteur}
                            for (x, y, largeur, hauteur), vecteur, detecte in visages if detecte],
                "cadres": [{"cadre": cadre, "vecteur": sur_cadre(cadre)} for cadre in requete["cadres"]]}


class Corpus:
    def __init__(self, config, tmp_path, monkeypatch):
        self.monkeypatch = monkeypatch
        self.prive = tmp_path / "prive"
        self.prive.mkdir(mode=0o700)
        self.racine = self.prive / "photos"
        (self.racine / "albums").mkdir(parents=True)
        self.racine.chmod(0o700)
        self.lignes = annotations()
        self.zones = [ligne for ligne in self.lignes if ligne["type"] == "zone"]
        self.fichiers = {}
        for rang, photo in enumerate(dict.fromkeys(zone["photo"] for zone in self.zones)):
            self.fichiers[photo] = f"albums/{rang:04d}.png"
            image_distincte(rang).save(self.racine / self.fichiers[photo])
        self.regle = self.prive / "regle.json"
        self.regle.write_text(json.dumps(regle()))
        self.annotations = ecrire(self.prive / "annotations.jsonl", self.lignes)
        self.correspondance = self.ecrire_correspondance()
        cli.main(["repartir", "--regle", str(self.regle), "--annotations", str(self.annotations),
                  "--sortie", str(self.prive / "lots.json")])
        self.lots = json.loads((self.prive / "lots.json").read_text())["lots"]
        self.moteurs = {nom: FauxExecuter(self.zones, self.fichiers, espace, graine)
                        for graine, (nom, espace) in enumerate(ESPACES.items())}

    def ecrire_correspondance(self, alterer=None):
        lignes = [{"type": "entete", "format": banc.FORMAT_CORRESPONDANCE},
                  *({"type": "photo", "photo": photo, "fichier": fichier}
                    for photo, fichier in self.fichiers.items())]
        if alterer:
            alterer(lignes)
        return ecrire(self.prive / "correspondance.jsonl", lignes)

    def communs(self, sortie):
        return ["--regle", str(self.regle), "--annotations", str(self.annotations),
                "--lots", str(self.prive / "lots.json"), "--sortie", str(self.prive / sortie)]

    def moteur(self, moteur="opencv", *options, sortie=None):
        sortie = sortie or f"scores-{moteur}.jsonl"
        self.monkeypatch.setattr(banc, "executer", self.moteurs[moteur])
        banc.main(["moteur", *self.communs(sortie), "--moteur", moteur,
                   "--correspondance", str(self.correspondance), "--racine-photos", str(self.racine),
                   "--detection", str(self.prive / "detection.bin"),
                   "--reconnaissance", str(self.prive / "reconnaissance.bin"), *options])
        return self.prive / sortie

    def contexte(self, *options, sortie="scores-contexte.jsonl"):
        banc.main(["contexte", *self.communs(sortie), *options])
        return self.prive / sortie

    def evaluer(self, *fichiers):
        return cli.evaluer(lire_regle(self.regle.read_bytes()), self.annotations.read_bytes(),
                           [fichier.read_bytes() for fichier in fichiers])

    def lot(self, zone):
        return self.lots[zone["famille"]]


@pytest.fixture
def corpus(config, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "load_config", lambda: config)
    monkeypatch.setattr(banc, "load_config", lambda: config)
    corpus = Corpus(config, tmp_path, monkeypatch)
    corpus.tentatives_reseau = interdire_reseau(monkeypatch)
    capsys.readouterr()
    return corpus


def lire(chemin):
    return [json.loads(ligne) for ligne in chemin.read_text().splitlines()]


def sans_cout(chemin):
    return [ligne for ligne in chemin.read_bytes().splitlines() if b'"type": "cout"' not in ligne]


def sans_fuite(corpus, texte):
    assert not any(secret in texte for secret in (*SECRETS, str(corpus.prive)))
    assert not re.search(r"\d\.\d{3,}", texte)  # ni score ni composante de vecteur


def test_bout_en_bout_le_lanceur_accepte_la_sortie_du_banc(corpus, capsys):
    sortie = corpus.moteur()
    affiche = capsys.readouterr()
    sans_fuite(corpus, affiche.out + affiche.err)
    assert "opencv" in affiche.out and "aucun résultat" in affiche.out
    assert sortie.stat().st_mode & 0o777 == 0o600
    assert sorted(p.name for p in corpus.prive.iterdir() if "scores" in p.name) == ["scores-opencv.jsonl"]
    assert corpus.tentatives_reseau == []

    requetes = corpus.moteurs["opencv"].requetes
    attendues = {corpus.fichiers[z["photo"]] for z in corpus.zones if corpus.lot(z) != "developpement"}
    assert {r["photo"] for r in requetes} == attendues and len(requetes) == len(attendues)
    assert all(r["operation"] == "analyser" and r["moteur"] == "opencv" and r["cadres"] == [] and r["masques"] == []
               and (r["sha_detection"], r["sha_reconnaissance"]) == (YUNET_AUTORISE, SFACE_AUTORISE)
               and r["racines"] == [str(corpus.racine)] for r in requetes)

    entete, *lignes = lire(sortie)
    assert entete == {"type": "entete", "format": "genealogiste-visages-scores/1", "moteur": "opencv",
                      "temoin": False, "version": "faux-1", "empreinte_modele": SFACE_AUTORISE,
                      "pretraitement": "faux-pretraitement", "dimension": 16,
                      "configuration": "espace=opencv-sface; zones=detection_iou_0.5; galerie=moyenne_cosinus; "
                                       "regroupement_minimum=2"}
    par_type = {genre: [ligne for ligne in lignes if ligne["type"] == genre]
                for genre in ("paire", "requete", "detection", "groupes", "cout")}
    assert sum(map(len, par_type.values())) == len(lignes)
    assert all(len(ligne["candidats"]) in (0, 16) and ligne["taille_galerie"] == 16 for ligne in par_type["requete"])
    assert [ligne["ordre"] for ligne in par_type["groupes"]] == ["ordre-1", "ordre-2", "ordre-3"]
    (cout,) = par_type["cout"]
    assert cout["photos"] == len(attendues) and cout["gpu"] is False and cout["fils"] >= 1
    assert cout["resolution"] == "grand côté de 120 à 120 px, médiane 120 px"
    assert cout["octets_pour_1000_visages"] > 16_000 and cout["secondes_a_froid"] >= 0
    assert {"mediane_secondes_par_photo", "p95_secondes_par_photo", "debit_photos_par_seconde"} <= cout.keys()

    rapport = corpus.evaluer(sortie)
    test = rapport["moteurs"]["opencv"]["test"]
    assert test["cout"]["photos"] == len(attendues)
    # Quatre familles de test : un visage non détecté par famille, sur 17 zones annotées.
    rappel = test["detection"]["rappel"]["toutes"]
    assert (rappel["numerateur"], rappel["denominateur"]) == (64, 68)
    precision = test["detection"]["precision"]
    assert (precision["numerateur"], precision["denominateur"]) == (64, 68)
    assert test["echecs_de_bout_en_bout_paires"]["numerateur"] > 0
    assert test["recherche"]["16"]["echecs_de_bout_en_bout"]["numerateur"] == 4
    assert test["recherche"]["16"]["rang_1"]["denominateur"] > 0
    assert test["regroupement"]["ordres"] == 3
    assert test["fmr"]["fratrie"]["denominateur"] == 36
    assert rapport["moteurs"]["opencv"]["etalonnage"]["seuil"]["paires"] > 0
    assert rapport["reproductibilite"]["empreintes_sha256"]["scores"]["opencv"] == hashlib.sha256(
        sortie.read_bytes()).hexdigest()


def test_visage_non_detecte_reste_un_echec_de_bout_en_bout(corpus):
    lignes = lire(corpus.moteur())
    manquees = {z["zone"] for z in corpus.zones if z["zone"].endswith("aine/ZONE-2")
                and corpus.lot(z) != "developpement"}
    paires = [ligne for ligne in lignes if ligne["type"] == "paire"]
    assert manquees and all((ligne["score"] is None) == bool(manquees & {ligne["a"], ligne["b"]}) for ligne in paires)
    requetes = {ligne["zone"]: ligne for ligne in lignes if ligne["type"] == "requete"}
    assert all(requetes[zone]["candidats"] == [] and requetes[zone]["presente"] is True for zone in manquees)
    assert all(not manquees.intersection(groupe) for ligne in lignes if ligne["type"] == "groupes"
               for groupe in ligne["groupes"])
    # Zones incertaines et visages non identifiés : hors des paires, mais la requête incertaine est produite.
    ecartees = {z["zone"] for z in corpus.zones if z.get("incertain") or z["personne"] is None}
    assert len(ecartees) == 18 and not any(ecartees & {ligne["a"], ligne["b"]} for ligne in paires)
    assert any(ligne["a"].endswith("ZONE-groupe-a") or ligne["b"].endswith("ZONE-groupe-a") for ligne in paires)
    assert any(zone.endswith("ZONE-groupe-a") for zone in requetes)
    assert not any(zone.endswith("ZONE-groupe-b") for zone in requetes)
    detections = {ligne["photo"]: ligne["cadres"] for ligne in lignes if ligne["type"] == "detection"}
    assert {corpus.lots[photo.split("/")[0]] for photo in detections} == {"test"}
    assert any(len(cadres) == 2 for cadres in detections.values())


def test_protocole_constant_entre_deux_moteurs_et_le_temoin_contexte(corpus, capsys):
    opencv, dlib, contexte = corpus.moteur(), corpus.moteur("dlib"), corpus.contexte()
    affiche = capsys.readouterr()
    sans_fuite(corpus, affiche.out + affiche.err)
    assert all(r["moteur"] == "dlib" and r["sha_detection"] == DLIB_REPERES_AUTORISE
               for r in corpus.moteurs["dlib"].requetes)

    def cles(chemin, genre, *champs):
        return {tuple(ligne[champ] for champ in champs) for ligne in lire(chemin) if ligne["type"] == genre}

    assert cles(opencv, "paire", "a", "b") == cles(dlib, "paire", "a", "b")
    assert (cles(opencv, "requete", "zone", "taille_galerie", "presente")
            == cles(dlib, "requete", "zone", "taille_galerie", "presente")
            == cles(contexte, "requete", "zone", "taille_galerie", "presente"))
    assert cles(opencv, "detection", "photo") == cles(dlib, "detection", "photo")
    assert sans_cout(opencv) != sans_cout(dlib)

    entete, *lignes = lire(contexte)
    assert entete["moteur"] == "contexte-seul" and entete["temoin"] is True
    assert {ligne["type"] for ligne in lignes} == {"requete"}
    assert {c["score"] for ligne in lignes for c in ligne["candidats"]} <= {-1.0, 0.0, 1.0}
    assert all(len(ligne["candidats"]) == 16 for ligne in lignes)
    assert contexte.stat().st_mode & 0o777 == 0o600

    rapport = corpus.evaluer(opencv, dlib, contexte)
    assert set(rapport["moteurs"]) == {"opencv", "dlib", "contexte-seul"}
    temoin = rapport["moteurs"]["contexte-seul"]
    assert temoin["description"]["temoin"] is True and temoin["test"]["recherche"]["16"]["rang_1"]["denominateur"] > 0
    comparaisons = {(c["moteur"], c["reference"]): c["ecarts_de_taux"] for c in rapport["comparaisons"]}
    assert set(comparaisons) == {("dlib", "contexte-seul"), ("opencv", "contexte-seul"), ("dlib", "opencv")}
    assert "recherche.rang_1" in comparaisons["opencv", "contexte-seul"]
    assert "fmr.imposteurs" in comparaisons["dlib", "opencv"]


def test_determinisme_octet_pour_octet_hors_mesures_de_cout(corpus):
    premier, second = corpus.moteur(), corpus.moteur(sortie="scores-rejoues.jsonl")
    assert sans_cout(premier) == sans_cout(second) and len(sans_cout(premier)) == len(lire(premier)) - 1
    assert corpus.contexte().read_bytes() == corpus.contexte(sortie="contexte-rejoue.jsonl").read_bytes()


def test_variante_sur_cadres_annotes_declaree_comme_temoin(corpus):
    sortie = corpus.moteur("opencv", "--zones", "cadres")
    assert sortie.name == "scores-opencv.jsonl"
    entete, *lignes = lire(sortie)
    assert entete["moteur"] == "opencv+cadres" and entete["temoin"] is True
    assert "zones=cadre_annote" in entete["configuration"]
    assert all(ligne["score"] is not None for ligne in lignes if ligne["type"] == "paire")
    assert all(r["cadres"] in ([CADRE], [CADRE, CADRE_VOISIN]) for r in corpus.moteurs["opencv"].requetes)
    bout_en_bout = corpus.moteur(sortie="scores-bout-en-bout.jsonl")
    rapport = corpus.evaluer(bout_en_bout, sortie)
    assert rapport["moteurs"]["opencv+cadres"]["test"]["echecs_de_bout_en_bout_paires"]["numerateur"] == 0
    # Sans extraction sur cadre dans la réponse du processus, la variante est refusée, jamais remplacée.
    ancien = corpus.moteurs["opencv"]
    corpus.moteurs["opencv"] = lambda requete: {k: v for k, v in ancien(requete).items() if k != "cadres"}
    with pytest.raises(SystemExit, match="extraction sur cadre annoté indisponible"):
        corpus.moteur("opencv", "--zones", "cadres", sortie="scores-sans-cadres.jsonl")
    assert not (corpus.prive / "scores-sans-cadres.jsonl").exists()


def test_lot_de_developpement_sur_option(corpus):
    sortie = corpus.moteur("opencv", "--avec-developpement")
    assert len(corpus.moteurs["opencv"].requetes) == len(corpus.fichiers)
    lots = {corpus.lots[ligne["a"].split("/")[0]] for ligne in lire(sortie) if ligne["type"] == "paire"}
    assert lots == {"developpement", "etalonnage", "test"}
    assert corpus.evaluer(sortie)["moteurs"]["opencv"]["test"]["fmr"]["fratrie"]["denominateur"] == 36


@pytest.mark.parametrize("incident", ["absente", "alteree", "empreinte", "lien_sortant", "non_declaree"])
def test_photo_absente_ou_alteree_refusee_avant_tout_calcul(corpus, tmp_path, capsys, incident):
    zone = next(z for z in corpus.zones if corpus.lot(z) == "test")
    fichier = corpus.racine / corpus.fichiers[zone["photo"]]
    numero = list(corpus.fichiers).index(zone["photo"]) + 2
    message = f"correspondance, ligne {numero} : photographie absente, illisible, altérée"
    if incident == "absente":
        fichier.unlink()
    elif incident == "alteree":
        fichier.write_bytes(b"ceci n'est pas une image")
    elif incident == "empreinte":
        corpus.ecrire_correspondance(lambda lignes: lignes[numero - 1].update(sha256="0" * 64))
        message = f"correspondance, ligne {numero} : empreinte SHA-256 différente"
    elif incident == "lien_sortant":
        dehors = tmp_path / "dehors.png"
        fichier.rename(dehors)
        fichier.symlink_to(dehors)
    else:
        corpus.ecrire_correspondance(lambda lignes: lignes.pop(numero - 1))
        message = "correspondance : une photographie des lots traités n'a pas de fichier déclaré"
    with pytest.raises(SystemExit) as erreur:
        corpus.moteur()
    assert message in str(erreur.value)
    affiche = capsys.readouterr()
    sans_fuite(corpus, str(erreur.value) + affiche.out + affiche.err)
    assert corpus.moteurs["opencv"].requetes == []
    assert not (corpus.prive / "scores-opencv.jsonl").exists()


@pytest.mark.parametrize("copie", ["identique", "reenregistree"])
def test_copie_annotee_dans_une_autre_prise_de_vue_refusee(corpus, capsys, copie):
    """Une copie (même contenu, ou réenregistrée en JPEG) comptée comme une autre prise de vue fausserait les taux."""
    premiere, seconde = [z for z in corpus.zones if corpus.lot(z) == "test" and z["personne"]][:2]
    assert premiere["capture"] != seconde["capture"]
    source = corpus.racine / corpus.fichiers[premiere["photo"]]
    cible = corpus.racine / corpus.fichiers[seconde["photo"]]
    if copie == "identique":
        cible.write_bytes(source.read_bytes())
    else:
        cible = cible.with_suffix(".jpg")
        Image.open(source).resize((240, 180)).save(cible, quality=85)
        corpus.fichiers[seconde["photo"]] = f"albums/{cible.name}"
        corpus.ecrire_correspondance()
    lignes = sorted(list(corpus.fichiers).index(z["photo"]) + 2 for z in (premiere, seconde))
    with pytest.raises(SystemExit) as erreur:
        corpus.moteur()
    assert f"correspondance, lignes {lignes[0]} et {lignes[1]} : photographies identiques ou quasi" in str(erreur.value)
    affiche = capsys.readouterr()
    sans_fuite(corpus, str(erreur.value) + affiche.out + affiche.err)
    assert corpus.moteurs["opencv"].requetes == []
    assert not (corpus.prive / "scores-opencv.jsonl").exists()


def test_copie_dans_la_meme_prise_de_vue_acceptee(corpus):
    """Copies déclarées dans une même `capture` : le protocole écarte déjà leurs paires, le banc les admet."""
    (corpus.racine / "albums" / "copie.png").write_bytes((corpus.racine / "albums" / "0000.png").read_bytes())
    fichiers = {"a": banc.Fichier(2, "albums/0000.png", None), "b": banc.Fichier(3, "albums/copie.png", None)}
    assert set(banc.verifier_photos(corpus.racine, ["a", "b"], fichiers, {"a": "c1", "b": "c1"})) == {"a", "b"}
    with pytest.raises(cli.ErreurEntree, match="lignes 2 et 3"):
        banc.verifier_photos(corpus.racine, ["a", "b"], fichiers, {"a": "c1", "b": "c2"})


def test_photo_modifiee_pendant_l_analyse(corpus):
    moteur = corpus.moteurs["opencv"]
    corpus.moteurs["opencv"] = lambda requete: {**moteur(requete), "empreinte": "0" * 64}
    with pytest.raises(SystemExit, match=r"correspondance, ligne \d+ : la photographie a changé"):
        corpus.moteur()
    assert not (corpus.prive / "scores-opencv.jsonl").exists()


@pytest.mark.parametrize("alteration, message", [
    (lambda lignes: lignes[1].update(fichier="https://exemple.invalid/a.png"), "ligne 2 : champ « fichier » invalide"),
    (lambda lignes: lignes[1].update(fichier="file:///etc/passwd"), "champ « fichier » invalide"),
    (lambda lignes: lignes[1].update(fichier="/etc/passwd"), "champ « fichier » invalide"),
    (lambda lignes: lignes[1].update(fichier="albums/../../ailleurs.png"), "champ « fichier » invalide"),
    (lambda lignes: lignes[1].update(fichier="albums\\0000.png"), "champ « fichier » invalide"),
    (lambda lignes: lignes[1].update(fichier="~/photo.png"), "champ « fichier » invalide"),
    (lambda lignes: lignes[1].update(fichier=""), "champ « fichier » invalide"),
    (lambda lignes: lignes[1].update(fichier=3), "champ « fichier » invalide"),
    (lambda lignes: lignes[1].update(sha256="abc"), "champ « sha256 » invalide"),
    (lambda lignes: lignes[1].update(nom="Dupont"), "ligne 2 : champ inconnu"),
    (lambda lignes: lignes[2].update(fichier=lignes[1]["fichier"]), "ligne 3 : photographie ou fichier en double"),
    (lambda lignes: lignes.append(dict(lignes[1])), "photographie ou fichier en double"),
    (lambda lignes: lignes[1].update(photo="PHOTO-inconnue"), "ligne 2 : photographie absente des annotations"),
    (lambda lignes: lignes[1].update(type="url"), "ligne 2 : type de ligne inconnu"),
    (lambda lignes: lignes[0].update(format="autre/1"), "première ligne d'en-tête"),
])
def test_correspondance_invalide_refusee_sans_citer_de_valeur(corpus, capsys, alteration, message):
    corpus.ecrire_correspondance(alteration)
    with pytest.raises(SystemExit) as erreur:
        corpus.moteur()
    assert message in str(erreur.value)
    affiche = capsys.readouterr()
    sans_fuite(corpus, str(erreur.value) + affiche.out + affiche.err)
    assert "Dupont" not in str(erreur.value) and "exemple" not in str(erreur.value)
    assert corpus.moteurs["opencv"].requetes == [] and not (corpus.prive / "scores-opencv.jsonl").exists()


def test_emplacements_non_prives_refuses(corpus, config, tmp_path):
    depot = tmp_path / "depot"
    (depot / ".git").mkdir(parents=True)
    depot.chmod(0o700)
    ouvert = tmp_path / "ouvert"
    ouvert.mkdir()
    ouvert.chmod(0o755)
    (corpus.prive / "existant.jsonl").write_text("{}")
    for sortie, message in ((config.data_dir / "scores.jsonl", "hors du dépôt, de l'arbre"),
                            (cli.Path(banc.__file__).parents[3] / "docs" / "scores.jsonl", "hors du dépôt"),
                            (depot / "scores.jsonl", "dépôt Git"), (ouvert / "scores.jsonl", "mode 700"),
                            (corpus.prive / "existant.jsonl", "jamais écrasé")):
        with pytest.raises(SystemExit, match=message):
            corpus.moteur(sortie=str(sortie))
        with pytest.raises(SystemExit, match=message):
            corpus.contexte(sortie=str(sortie))
    assert not (depot / "scores.jsonl").exists() and not (ouvert / "scores.jsonl").exists()

    corpus.correspondance.chmod(0o644)
    with pytest.raises(SystemExit, match="correspondance : fichier privé \\(mode 600\\)"):
        corpus.moteur()
    corpus.correspondance.chmod(0o600)
    corpus.racine.chmod(0o755)
    with pytest.raises(SystemExit, match="racine des photographies : répertoire privé \\(mode 700\\)"):
        corpus.moteur()
    corpus.racine.chmod(0o700)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    racine = corpus.racine
    try:
        corpus.racine = config.data_dir
        with pytest.raises(SystemExit, match="racine des photographies : emplacement refusé"):
            corpus.moteur()
    finally:
        corpus.racine = racine
    assert corpus.moteurs["opencv"].requetes == []
    assert not (corpus.prive / "scores-opencv.jsonl").exists()


def test_repartition_etrangere_ou_annotations_modifiees_refusees(corpus):
    lots = corpus.prive / "lots.json"
    contenu = json.loads(lots.read_text())
    familles = sorted(contenu["lots"])
    contenu["lots"][familles[0]], contenu["lots"][familles[-1]] = "test", "developpement"
    lots.write_text(json.dumps(contenu))
    if contenu["lots"] != corpus.lots:
        with pytest.raises(SystemExit, match="lots : répartition différente"):
            corpus.moteur()
    lots.write_text(json.dumps({**contenu, "lots": corpus.lots}))
    ecrire(corpus.annotations, [*corpus.lignes[:-1]])
    with pytest.raises(SystemExit, match="lots : répartition établie avec une autre règle ou d'autres annotations"):
        corpus.contexte()
    lots.write_text("{")
    with pytest.raises(SystemExit, match="lots : JSON invalide"):
        corpus.contexte()
    assert corpus.moteurs["opencv"].requetes == []


def test_galerie_trop_petite_et_cadre_manquant(corpus):
    with pytest.raises(SystemExit, match="moins de personnes que la taille de galerie demandée"):
        corpus.moteur("opencv", "--taille-galerie", "17")
    sortie = corpus.moteur("opencv", "--taille-galerie", "8", "--taille-galerie", "16")
    requetes = [ligne for ligne in lire(sortie) if ligne["type"] == "requete"]
    assert {ligne["taille_galerie"] for ligne in requetes} == {8, 16}
    assert all(len(ligne["candidats"]) <= ligne["taille_galerie"] for ligne in requetes)
    assert any(not ligne["presente"] for ligne in requetes if ligne["taille_galerie"] == 8)
    assert set(corpus.evaluer(sortie)["moteurs"]["opencv"]["test"]["recherche"]) == {"8", "16"}
    del corpus.lignes[1]["cadre"]
    ecrire(corpus.annotations, corpus.lignes)
    (corpus.prive / "lots.json").unlink()
    cli.main(["repartir", "--regle", str(corpus.regle), "--annotations", str(corpus.annotations),
              "--sortie", str(corpus.prive / "lots.json")])
    with pytest.raises(SystemExit, match="un cadre est requis pour chaque zone"):
        corpus.moteur("opencv", "--avec-developpement", sortie="scores-sans-cadre.jsonl")


def test_aucune_fuite_quand_le_moteur_echoue(corpus, capsys):
    secret = str(corpus.racine / "albums" / "0000.png")

    def bavard(requete):
        raise RuntimeError(f"échec sur {secret} : vecteur [0.123456789, 0.987654321]")

    corpus.moteurs["opencv"] = bavard
    with pytest.raises(SystemExit) as erreur:
        corpus.moteur()
    assert re.search(r"moteur, photographie de la ligne \d+ de la correspondance : échec du calcul local isolé",
                     str(erreur.value))

    def sobre(requete):
        raise RuntimeError("Bibliothèques du moteur absentes : installer l'option « visages »")

    corpus.moteurs["opencv"] = sobre
    with pytest.raises(SystemExit, match="installer l'option « visages »"):
        corpus.moteur()

    def imprevu(requete):
        raise KeyError(f"FAM-00/PERS-pere dans {secret}")

    corpus.moteurs["opencv"] = imprevu
    with pytest.raises(SystemExit) as inattendue:
        corpus.moteur()
    assert "échec inattendu du banc" in str(inattendue.value) and inattendue.value.__cause__ is None
    affiche = capsys.readouterr()
    sans_fuite(corpus, str(erreur.value) + str(inattendue.value) + affiche.out + affiche.err)
    assert not list(corpus.prive.glob("*scores-opencv*")) and not list(corpus.prive.glob(".*"))


def test_interruption_sans_fichier_partiel_puis_reprise(corpus, monkeypatch):
    complet = corpus.moteurs["opencv"]

    def interrompu(requete):
        if len(complet.requetes) >= 5:
            raise KeyboardInterrupt
        return complet(requete)

    corpus.moteurs["opencv"] = interrompu
    with pytest.raises(KeyboardInterrupt):
        corpus.moteur()
    assert not list(corpus.prive.glob("*scores-opencv*")) and not list(corpus.prive.glob(".*"))

    # Coupure pendant l'écriture : le fichier provisoire, sans en-tête, serait refusé par le lanceur.
    corpus.moteurs["opencv"] = complet
    observe = []

    def coupure(descripteur):
        (provisoire,) = corpus.prive.glob(".*")
        observe.append(provisoire.read_bytes())
        raise OSError("disque plein")

    monkeypatch.setattr(banc.os, "fsync", coupure)
    with pytest.raises(SystemExit, match="sortie : écriture impossible"):
        corpus.moteur()
    monkeypatch.undo()
    assert observe and observe[0].count(b"\n") > 100
    with pytest.raises(cli.ErreurEntree, match="première ligne d'en-tête"):
        cli.charger_scores(observe[0], "scores")
    assert not list(corpus.prive.glob("*scores-opencv*")) and not list(corpus.prive.glob(".*"))

    # Reste d'une exécution tuée : jamais repris ni écrasé en silence.
    reste = corpus.prive / ".scores-opencv.jsonl.partiel"
    reste.write_bytes(observe[0])
    monkeypatch.setattr(cli, "load_config", banc.load_config)
    with pytest.raises(SystemExit, match="reste d'une exécution interrompue"):
        corpus.moteur()
    reste.unlink()
    assert corpus.evaluer(corpus.moteur())["moteurs"]["opencv"]["test"]["fmr"]["fratrie"]["denominateur"] == 36


def test_temoin_contexte_irrealisable_sans_dates(corpus):
    ecrire(corpus.annotations, annotations(dates=False))
    (corpus.prive / "lots.json").unlink()
    cli.main(["repartir", "--regle", str(corpus.regle), "--annotations", str(corpus.annotations),
              "--sortie", str(corpus.prive / "lots.json")])
    with pytest.raises(SystemExit, match="témoin « contexte seul » irréalisable"):
        corpus.contexte()
    assert not (corpus.prive / "scores-contexte.jsonl").exists()
    # Le format sans dates reste accepté par le banc des moteurs et par le lanceur.
    assert "opencv" in corpus.evaluer(corpus.moteur())["moteurs"]


def test_temoin_contexte_classe_selon_la_seule_chronologie(corpus):
    regle_lue = lire_regle(corpus.regle.read_bytes())
    lignes = [dict(ligne) for ligne in corpus.lignes]
    for ligne in lignes:
        if ligne["type"] == "personne" and ligne["personne"].endswith("PERS-pere"):
            ligne["naissance"], ligne["deces"] = [1700, 1700], [1760, 1760]
        elif ligne["type"] == "personne" and ligne["personne"].endswith("PERS-cousin"):
            del ligne["naissance"], ligne["deces"]
    charge = cli.charger_corpus(("\n".join(map(json.dumps, lignes))).encode(), "annotations", regle_lue)
    plan = banc.planifier(charge, regle_lue, [16])
    _, *requetes = banc.scores_contexte(charge, regle_lue, plan)
    assert requetes and len(requetes) == len(plan.requetes)
    for ligne in requetes:
        scores = {candidat["personne"].split("PERS-")[1]: candidat["score"] for candidat in ligne["candidats"]
                  if candidat["personne"].split("/")[0] == ligne["zone"].split("/")[0]}
        if charge.zones[ligne["zone"]].prise_de_vue is None:  # scène de groupe non datée : aucun indice
            assert set(scores.values()) == {0.0}
        else:
            assert scores["pere"] == -1.0 and scores["cousin"] == 0.0 and scores["aine"] in (-1.0, 1.0)
        assert [c["score"] for c in ligne["candidats"]] == sorted((c["score"] for c in ligne["candidats"]),
                                                                  reverse=True)
    # Le tirage des ex æquo ignore l'identité annotée : la bonne personne n'est pas systématiquement première.
    premiers = [ligne["candidats"][0]["personne"] == charge.zones[ligne["zone"]].personne for ligne in requetes]
    assert not all(premiers)


@pytest.mark.parametrize("champ, valeur", [("prise_de_vue", [1950, 1940]), ("prise_de_vue", [1950]),
                                           ("prise_de_vue", "1950"), ("prise_de_vue", [1950.5, 1951])])
def test_intervalle_de_prise_de_vue_invalide(champ, valeur):
    lignes = annotations()
    lignes[1][champ] = valeur
    with pytest.raises(cli.ErreurEntree, match="annotations, ligne 2 : champ « prise_de_vue » invalide"):
        cli.charger_corpus("\n".join(map(json.dumps, lignes)).encode(), "annotations")


def test_ligne_personne_inconnue_ou_en_double():
    lignes = annotations()
    for ajout in ({"type": "personne", "personne": "PERS-inconnue"},
                  next(ligne for ligne in lignes if ligne["type"] == "personne")):
        with pytest.raises(cli.ErreurEntree, match="personne sans zone ou décrite deux fois"):
            cli.charger_corpus("\n".join(map(json.dumps, [*lignes, ajout])).encode(), "annotations")


def test_point_d_entree_declare():
    import tomllib

    projet = tomllib.loads((cli.Path(banc.__file__).parents[2] / "pyproject.toml").read_text())
    assert projet["project"]["scripts"]["genealogiste-visages-banc"] == "genealogiste_mcp.visages_banc:main"
    assert os.access(banc.__file__, os.R_OK)
