import json
import random
import socket
from itertools import combinations

import pytest

from genealogiste_mcp import visages_evaluation_cli as cli
from genealogiste_mcp.visages_evaluation import NE_RESPECTE_PAS, NON_CONCLUANT, RESPECTE, empreinte_sha256

MEMBRES = {"pere": 40, "aine": 12, "cadet": 10, "cousin": 11, "tante": 35}
RELATIONS = [("pere", "aine", "parent_enfant"), ("pere", "cadet", "parent_enfant"), ("aine", "cadet", "fratrie"),
             ("cousin", "aine", "cousins"), ("cousin", "cadet", "cousins")]


def regle(**remplacements):
    contenu = {
        "format": "genealogiste-visages-regle/1",
        "etalonnage": {"fmr_cible": 0.01, "population": "sans_lien", "marge": {"fixe": 0.2}},
        "plafonds_fmr": {"fratrie": 0.2, "parent_enfant": 0.2, "cousins": 0.2, "jumeaux": 0.2, "sans_lien": 0.05},
        "relations_facultatives": ["jumeaux"],
        "plafonds_fnmr": {"toutes": 0.3},
        "recherche": {"taille_galerie_reference": 16, "plafond_suggestions_erronees_absentes": 0.3,
                      "rappels_minimaux": {"rang_1": 0.5, "suggestion_correcte": 0.5}},
        "budget": {"pic_ram_mo": 2048, "p95_secondes_par_photo": 5, "debit_minimal_photos_par_seconde": 0.5},
        "annotation": {"accord_zones_minimal": 0.5, "accord_identites_minimal": 0.5},
        "effectifs": {"familles_minimum": 3, "denominateur_minimum": 10, "part_maximale_famille": 0.6,
                      "cellule_minimale": 5},
        "repartition": {"graine": 7, "proportions": {"developpement": 0.34, "etalonnage": 0.33, "test": 0.33}},
        "bootstrap": {"repetitions": 200, "graine": 3},
    }
    contenu.update(remplacements)
    return contenu


def annotations(familles=12):
    """Corpus synthétique : cinq personnes par famille, une référence et des requêtes par personne."""
    lignes = [{"type": "entete", "format": "genealogiste-visages-annotations/1"}]
    for f in range(familles):
        famille = f"FAMILLE-SECRETE-{f:02d}"
        for membre, age in MEMBRES.items():
            personne = f"{famille}/PERSONNE-{membre}"
            roles = ["requete"] * 3 if membre == "tante" else ["reference", "requete", "requete"]
            for i, role in enumerate(roles):
                zone = f"{personne}/ZONE-{i}"
                lignes.append({"type": "zone", "zone": zone, "photo": f"{zone}/PHOTO", "capture": f"{zone}/PRISE",
                               "famille": famille, "personne": personne, "age": age + 12 * i, "role": role,
                               "cadre": [10, 10, 40, 50], "taille": "moyen", "pose": "face", "qualite": "bonne"})
        lignes += [{"type": "relation", "a": f"{famille}/PERSONNE-{a}", "b": f"{famille}/PERSONNE-{b}", "relation": r}
                   for a, b, r in RELATIONS]
    return lignes


def scores(zones, lots, moteur="moteur-a", temoin=False, fratrie=0.1, graine=1, sans=()):
    """Scores synthétiques : même personne élevée, autres faibles, fratries réglables."""
    rng = random.Random(graine)
    lignes = [{"type": "entete", "format": "genealogiste-visages-scores/1", "moteur": moteur, "temoin": temoin,
               "version": "synthetique"}]
    paires = {}
    for lot in ("etalonnage", "test"):
        du_lot = [z for z in zones if lots[z["famille"]] == lot]
        for a, b in combinations(du_lot, 2):
            if a["personne"] == b["personne"]:
                score = 0.8 - 0.004 * abs(a["age"] - b["age"])
            elif a["famille"] == b["famille"] and {a["personne"][-4:], b["personne"][-4:]} == {"aine", "adet"}:
                score = fratrie
            else:
                score = 0.1
            paires[a["zone"], b["zone"]] = paires[b["zone"], a["zone"]] = score + rng.uniform(-0.05, 0.05)
            lignes.append({"type": "paire", "a": a["zone"], "b": b["zone"], "score": paires[a["zone"], b["zone"]]})
        references = [z for z in du_lot if z["role"] == "reference"]
        for requete in (z for z in du_lot if z["role"] == "requete"):
            candidats = sorted(({"personne": r["personne"], "score": paires[requete["zone"], r["zone"]]}
                                for r in references), key=lambda c: -c["score"])
            lignes.append({"type": "requete", "zone": requete["zone"], "taille_galerie": len(references),
                           "presente": any(r["personne"] == requete["personne"] for r in references),
                           "candidats": candidats[:5]})
        if lot == "test":
            lignes += [{"type": "detection", "photo": z["photo"], "cadres": [z["cadre"]]} for z in du_lot]
            par_personne = {}
            for z in du_lot:
                par_personne.setdefault(z["personne"], []).append(z["zone"])
            lignes += [{"type": "groupes", "ordre": ordre, "groupes": list(par_personne.values())}
                       for ordre in ("o1", "o2")]
    lignes.append({"type": "cout", "cpu": "processeur de test", "fils": 4, "gpu": False, "photos": 100,
                   "p95_secondes_par_photo": 1.5, "debit_photos_par_seconde": 2, "pic_ram_mo": 500})
    return [ligne for ligne in lignes if ligne["type"] not in sans]


def ecrire(chemin, contenu):
    texte = contenu if isinstance(contenu, str) else "\n".join(json.dumps(ligne) for ligne in contenu) + "\n"
    chemin.write_text(texte, encoding="utf-8")
    chemin.chmod(0o600)
    return chemin


@pytest.fixture
def banc(config, tmp_path, monkeypatch, capsys):
    """Répertoire privé hors dépôt avec règle, annotations et répartition ; réseau interdit."""
    def interdit(*args, **kwargs):
        raise AssertionError("accès réseau interdit pendant l'évaluation")

    monkeypatch.setattr(socket, "socket", interdit)
    monkeypatch.setattr(socket, "create_connection", interdit)
    monkeypatch.setattr(cli, "load_config", lambda: config)
    prive = tmp_path / "prive"
    prive.mkdir(mode=0o700)

    class Banc:
        dossier = prive
        zones = [ligne for ligne in annotations() if ligne["type"] == "zone"]

        def regle(self, **remplacements):
            chemin = prive / f"regle-{len(list(prive.iterdir()))}.json"
            chemin.write_text(json.dumps(regle(**remplacements)))
            return chemin, empreinte_sha256(chemin.read_bytes())

        def evaluer(self, *fichiers, sortie="rapport.json", **remplacements):
            chemin, empreinte = self.regle(**remplacements)
            arguments = ["evaluer", "--regle", str(chemin), "--empreinte-regle", empreinte,
                         "--annotations", str(prive / "annotations.jsonl"), "--sortie", str(prive / sortie)]
            for fichier in fichiers:
                arguments += ["--scores", str(fichier)]
            cli.main(arguments)
            return json.loads((prive / sortie).read_text())

    banc = Banc()
    ecrire(prive / "annotations.jsonl", annotations())
    chemin, _ = banc.regle()
    cli.main(["repartir", "--regle", str(chemin), "--annotations", str(prive / "annotations.jsonl"),
              "--sortie", str(prive / "lots.json")])
    banc.lots = json.loads((prive / "lots.json").read_text())["lots"]
    capsys.readouterr()
    return banc


def test_repartition_par_familles_entieres(banc):
    assert sorted(banc.lots.values()).count("test") == 4
    assert set(banc.lots.values()) == {"developpement", "etalonnage", "test"}
    assert (banc.dossier / "lots.json").stat().st_mode & 0o077 == 0


def test_rapport_respecte_reproductible_et_sans_identite(banc, capsys):
    moteur = ecrire(banc.dossier / "a.jsonl", scores(banc.zones, banc.lots))
    rapport = banc.evaluer(moteur)
    section = rapport["moteurs"]["moteur-a"]
    assert section["verdict"] == RESPECTE
    assert section["decision"] == "limites_respectees_decision_humaine_requise"
    assert section["criteres"]["fmr.jumeaux"]["verdict"] == "non_evalue"
    assert section["test"]["fmr"]["jumeaux"] == {"masquee": True, "effectif_inferieur_a": 5}
    fratrie = section["test"]["fmr"]["fratrie"]
    assert fratrie["denominateur"] == 36 and fratrie["familles"] == 4
    assert fratrie["ic95"]["basse"] <= fratrie["taux"] <= fratrie["ic95"]["haute"]
    assert section["test"]["fnmr"]["10-19"]["denominateur"] > 0
    assert section["test"]["fnmr"]["enfance_adulte"]["denominateur"] > 0
    recherche = section["test"]["recherche"]["16"]
    assert recherche["rang_1"]["denominateur"] == 32
    assert recherche["suggestions_erronees_absentes"]["denominateur"] == 12
    assert section["test"]["detection"]["rappel"]["toutes"]["taux"] == 1
    assert section["test"]["regroupement"]["stabilite_jaccard_minimale"] == 1
    assert section["etalonnage"]["seuil"]["fmr_observe"] <= 0.01
    empreintes = rapport["reproductibilite"]["empreintes_sha256"]
    assert empreintes["annotations"] == empreinte_sha256((banc.dossier / "annotations.jsonl").read_bytes())
    assert empreintes["scores"]["moteur-a"] == empreinte_sha256(moteur.read_bytes())
    assert rapport["reproductibilite"]["graine_bootstrap"] == 3
    sortie = capsys.readouterr()
    texte = (banc.dossier / "rapport.json").read_text()
    for secret in ("SECRETE", "PERSONNE", "ZONE-", "PHOTO", "PRISE", str(banc.dossier)):
        assert secret not in texte and secret not in sortie.out and secret not in sortie.err
    assert "moteur-a : respecte" in sortie.out
    assert (banc.dossier / "rapport.json").stat().st_mode & 0o077 == 0
    banc.evaluer(moteur, sortie="rapport-2.json")
    assert (banc.dossier / "rapport-2.json").read_bytes() == (banc.dossier / "rapport.json").read_bytes()


def test_confusion_des_fratries_et_comparaison_au_temoin(banc):
    bon = ecrire(banc.dossier / "a.jsonl", scores(banc.zones, banc.lots))
    confus = ecrire(banc.dossier / "b.jsonl", scores(banc.zones, banc.lots, moteur="temoin-b", temoin=True,
                                                      fratrie=0.7, graine=2))
    rapport = banc.evaluer(bon, confus)
    section = rapport["moteurs"]["temoin-b"]
    assert section["criteres"]["fmr.fratrie"]["verdict"] == NE_RESPECTE_PAS
    assert section["verdict"] == NE_RESPECTE_PAS
    assert section["decision"] == "conserver_mode_experimental_ou_marquage_manuel"
    assert rapport["moteurs"]["moteur-a"]["verdict"] == RESPECTE
    (comparaison,) = rapport["comparaisons"]
    assert (comparaison["moteur"], comparaison["reference"]) == ("moteur-a", "temoin-b")
    ecart = comparaison["ecarts_de_taux"]["fmr.imposteurs"]
    assert ecart["ecart"] < 0 and ecart["ic95"]["haute"] < 0 and ecart["familles"] == 4


def test_effectifs_insuffisants_non_concluant(banc):
    moteur = ecrire(banc.dossier / "a.jsonl", scores(banc.zones, banc.lots))
    effectifs = {"familles_minimum": 30, "denominateur_minimum": 10, "part_maximale_famille": 0.6,
                 "cellule_minimale": 5}
    section = banc.evaluer(moteur, effectifs=effectifs)["moteurs"]["moteur-a"]
    assert section["verdict"] == NON_CONCLUANT
    assert "familles_insuffisantes" in section["criteres"]["fnmr.toutes"]["motifs"]
    assert section["decision"] == "conserver_mode_experimental_ou_marquage_manuel"


def test_mesures_absentes_non_concluantes_et_lacunes(banc):
    moteur = ecrire(banc.dossier / "a.jsonl", scores(banc.zones, banc.lots, sans=("cout", "requete")))
    rapport = banc.evaluer(moteur)
    criteres = rapport["moteurs"]["moteur-a"]["criteres"]
    assert criteres["budget.pic_ram_mo"]["motifs"] == ["mesure_absente"]
    assert criteres["recherche.rang_1"]["verdict"] == NON_CONCLUANT
    assert rapport["moteurs"]["moteur-a"]["verdict"] == NON_CONCLUANT
    assert "fmr.jumeaux" in rapport["lacunes_effectif_inferieur_au_denominateur_minimum"]


def test_marge_etalonnee_sur_le_lot_de_calibration(banc):
    moteur = ecrire(banc.dossier / "a.jsonl", scores(banc.zones, banc.lots))
    etalonnage = {"fmr_cible": 0.01, "population": "imposteurs", "marge": {"suggestions_erronees_cible": 0.1}}
    section = banc.evaluer(moteur, etalonnage=etalonnage)["moteurs"]["moteur-a"]
    assert section["etalonnage"]["marge"]["mode"] == "etalonnee"
    assert section["etalonnage"]["marge"]["taux_observe"] <= 0.1
    assert section["etalonnage"]["marge"]["requetes_absentes"] == 12


@pytest.mark.parametrize("alteration, message", [
    (lambda lignes, zones: lignes.append({"type": "paire", "a": zones[0]["zone"], "b": zones[0]["zone"] + "x",
                                          "score": 0.5}), "zone absente"),
    (lambda lignes, zones: lignes[1].update(score=float("nan")), "JSON invalide"),
    (lambda lignes, zones: lignes[1].update(score=2), "hors bornes"),
    (lambda lignes, zones: lignes[1].update(nom="Dupont"), "champ inconnu"),
    (lambda lignes, zones: lignes.append(dict(lignes[1])), "en double"),
])
def test_scores_invalides_refuses_sans_citer_de_valeur(banc, capsys, alteration, message):
    lignes = scores(banc.zones, banc.lots)
    alteration(lignes, banc.zones)
    with pytest.raises(SystemExit) as erreur:
        banc.evaluer(ecrire(banc.dossier / "a.jsonl", lignes))
    assert message in str(erreur.value) and "ligne" in str(erreur.value)
    assert "SECRETE" not in str(erreur.value) and "Dupont" not in str(erreur.value)
    assert not (banc.dossier / "rapport.json").exists()


def test_fuites_entre_lots_et_prises_de_vue_refusees(banc):
    lignes = scores(banc.zones, banc.lots)
    par_lot = {lot: next(z for z in banc.zones if banc.lots[z["famille"]] == lot) for lot in ("etalonnage", "test")}
    lignes.append({"type": "paire", "a": par_lot["etalonnage"]["zone"], "b": par_lot["test"]["zone"], "score": 0.1})
    with pytest.raises(SystemExit, match="cheval sur deux lots"):
        banc.evaluer(ecrire(banc.dossier / "a.jsonl", lignes))
    copie = dict(par_lot["test"], zone="copie", photo="recadrage")
    ecrire(banc.dossier / "annotations.jsonl", [*annotations(), copie])
    lignes = scores(banc.zones, banc.lots)
    lignes.append({"type": "paire", "a": "copie", "b": par_lot["test"]["zone"], "score": 0.99})
    with pytest.raises(SystemExit, match="même prise de vue"):
        banc.evaluer(ecrire(banc.dossier / "a2.jsonl", lignes))


def test_protocole_non_constant_refuse(banc):
    complet = ecrire(banc.dossier / "a.jsonl", scores(banc.zones, banc.lots))
    lignes = scores(banc.zones, banc.lots, moteur="temoin-b", temoin=True)
    del lignes[1]
    with pytest.raises(SystemExit, match="protocole non constant"):
        banc.evaluer(complet, ecrire(banc.dossier / "b.jsonl", lignes))


def test_regle_modifiee_apres_pre_enregistrement_refusee(banc):
    moteur = ecrire(banc.dossier / "a.jsonl", scores(banc.zones, banc.lots))
    chemin, empreinte = banc.regle()
    chemin.write_text(chemin.read_text().replace("0.05", "0.5"))
    with pytest.raises(SystemExit, match="empreinte"):
        cli.main(["evaluer", "--regle", str(chemin), "--empreinte-regle", empreinte, "--annotations",
                  str(banc.dossier / "annotations.jsonl"), "--scores", str(moteur),
                  "--sortie", str(banc.dossier / "rapport.json")])
    chemin.write_text(json.dumps(regle(surprise=1)))
    with pytest.raises(SystemExit, match="champs absents ou inconnus"):
        cli.main(["empreinte", "--regle", str(chemin)])


def test_empreinte_affichee(banc, capsys):
    chemin, empreinte = banc.regle()
    cli.main(["empreinte", "--regle", str(chemin)])
    assert capsys.readouterr().out.strip() == empreinte


def test_sorties_et_entrees_refusees_hors_cadre_prive(banc, config, tmp_path):
    moteur = ecrire(banc.dossier / "a.jsonl", scores(banc.zones, banc.lots))
    chemin, empreinte = banc.regle()
    base = ["evaluer", "--regle", str(chemin), "--empreinte-regle", empreinte,
            "--annotations", str(banc.dossier / "annotations.jsonl"), "--scores", str(moteur), "--sortie"]
    depot = tmp_path / "depot"
    (depot / ".git").mkdir(parents=True)
    depot.chmod(0o700)
    ouvert = tmp_path / "ouvert"
    ouvert.mkdir(mode=0o755)
    ouvert.chmod(0o755)
    (banc.dossier / "existant.json").write_text("{}")
    for sortie, message in ((config.data_dir / "rapport.json", "hors du dépôt, de l'arbre"),
                            (cli.Path(cli.__file__).parents[3] / "docs" / "rapport.json", "hors du dépôt"),
                            (depot / "rapport.json", "dépôt Git"), (ouvert / "rapport.json", "mode 700"),
                            (banc.dossier / "existant.json", "jamais écrasé")):
        with pytest.raises(SystemExit, match=message):
            cli.main([*base, str(sortie)])
    assert not (depot / "rapport.json").exists() and not (config.data_dir / "rapport.json").exists()
    moteur.chmod(0o644)
    with pytest.raises(SystemExit, match="mode 600"):
        cli.main([*base, str(banc.dossier / "rapport.json")])
    moteur.chmod(0o600)
    (depot / "annotations.jsonl").write_text("")
    base[base.index("--annotations") + 1] = str(depot / "annotations.jsonl")
    with pytest.raises(SystemExit, match="dépôt Git"):
        cli.main([*base, str(banc.dossier / "rapport.json")])


def test_accord_de_deux_lecteurs(banc, capsys):
    premier = annotations()
    second = [dict(ligne) for ligne in annotations()]
    zones = [ligne for ligne in second if ligne["type"] == "zone"]
    for zone in zones:
        zone["zone"] += "/SECOND"
    zones[0]["cadre"] = [500, 500, 40, 50]
    zones[1]["personne"] = zones[4]["personne"]
    ecrire(banc.dossier / "l1.jsonl", premier)
    ecrire(banc.dossier / "l2.jsonl", second)
    chemin, _ = banc.regle()
    cli.main(["accord", "--regle", str(chemin), "--premier", str(banc.dossier / "l1.jsonl"),
              "--second", str(banc.dossier / "l2.jsonl"), "--sortie", str(banc.dossier / "accord.json")])
    rapport = json.loads((banc.dossier / "accord.json").read_text())
    assert rapport["accord"]["zones"]["numerateur"] == 179 and rapport["accord"]["zones"]["denominateur"] == 181
    assert rapport["accord"]["identites"]["numerateur"] == 178
    assert 0.9 < rapport["kappa_identites"]["kappa"] < 1
    assert rapport["verdict"] == RESPECTE
    assert "SECRETE" not in json.dumps(rapport) + capsys.readouterr().out
