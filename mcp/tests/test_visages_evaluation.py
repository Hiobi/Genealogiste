import hashlib
import json

import pytest

from genealogiste_mcp.visages import Candidat, retenir_candidat
from genealogiste_mcp.visages_evaluation import (
    NE_RESPECTE_PAS,
    NON_CONCLUANT,
    RESPECTE,
    Paire,
    Requete,
    accord_annotateurs,
    associer_zones,
    cout_execution,
    detection,
    difference_appariee,
    etalonner_marge,
    etalonner_seuil,
    intervalle_par_famille,
    intervalle_wilson,
    json_strict,
    lire_regle,
    masquer_effectif,
    masquer_petites_cellules,
    mesurer,
    rapport,
    recherche,
    regroupement,
    repartir_familles,
    stabilite_regroupement,
    suggestion,
    temps_execution,
    unites_familiales,
    verdict,
    verdict_budget,
    verdict_global,
)

REGLE = {
    "format": "genealogiste-visages-regle/1",
    "etalonnage": {"fmr_cible": 0.1, "population": "sans_lien", "marge": {"fixe": 0.1}},
    "plafonds_fmr": {"fratrie": 0.2, "parent_enfant": 0.2, "cousins": 0.2, "jumeaux": 0.2, "sans_lien": 0.1},
    "relations_facultatives": ["jumeaux"],
    "plafonds_fnmr": {"toutes": 0.3},
    "recherche": {"taille_galerie_reference": 10, "plafond_suggestions_erronees_absentes": 0.1,
                  "rappels_minimaux": {"rang_1": 0.5}},
    "budget": {"pic_ram_mo": 1024},
    "annotation": {"accord_zones_minimal": 0.8, "accord_identites_minimal": 0.8},
    "effectifs": {"familles_minimum": 3, "denominateur_minimum": 20, "part_maximale_famille": 0.5,
                  "cellule_minimale": 5},
    "repartition": {"graine": 1, "proportions": {"developpement": 0.4, "etalonnage": 0.3, "test": 0.3}},
    "bootstrap": {"repetitions": 200, "graine": 1},
}


def regle(**remplacements):
    return lire_regle(json.dumps(REGLE | remplacements).encode())


def test_rapport_aggregate_selon_parentes_et_ages():
    paires = [Paire(0.9, False, "fratrie", None), Paire(0.2, False, "fratrie", None),
              Paire(0.8, False, "sans_lien", None), Paire(0.7, True, "meme", 25),
              Paire(0.9, True, "meme", 25), Paire(0.1, True, "meme", None)]
    resultat = rapport(paires, 0.8)
    assert resultat["faux_rapprochements_par_relation"]["fratrie"] == {"erreurs": 1, "paires": 2, "taux": 0.5}
    assert resultat["faux_rapprochements_par_relation"]["sans_lien"]["erreurs"] == 1
    assert resultat["faux_rejets_par_ecart_age"]["20-29"] == {"erreurs": 1, "paires": 2, "taux": 0.5}
    assert resultat["faux_rejets_par_ecart_age"]["inconnu"]["erreurs"] == 1


def test_invalides():
    with pytest.raises(ValueError):
        Paire(float("nan"), True, "meme", 0)
    with pytest.raises(ValueError):
        rapport([], float("nan"))


def test_intervalle_par_familles_reproductible():
    paires = [Paire(0.9, False, "fratrie", None, "famille-a"),
              Paire(0.2, False, "fratrie", None, "famille-b")]
    result = intervalle_par_famille(paires, 0.8, meme_personne=False, repetitions=200)
    assert result == intervalle_par_famille(paires, 0.8, meme_personne=False, repetitions=200)
    assert result["familles"] == 2
    assert result["borne_basse"] == 0
    assert result["borne_haute"] == 1
    with pytest.raises(ValueError, match="deux familles"):
        intervalle_par_famille(paires[:1], 0.8, meme_personne=False)


def test_detection_ne_compte_pas_deux_fois_une_meme_zone():
    resultat = detection([(0, 0, 10, 10), (30, 30, 10, 10)], [(0, 0, 10, 10), (0, 0, 10, 10)])
    assert resultat == {"vrais_positifs": 1, "faux_positifs": 1, "faux_negatifs": 1,
                        "precision": 0.5, "rappel": 0.5}
    assert detection([], [])['rappel'] is None
    with pytest.raises(ValueError):
        detection([], [(0, 0, -1, 5)])


def test_recherche_en_galerie_ouverte():
    resultat = recherche([(True, 1, True), (True, 4, True), (True, None, False),
                          (False, None, True), (False, None, False)])
    assert resultat["rappel_rang_1"] == pytest.approx(1 / 3)
    assert resultat["rappel_rang_5"] == pytest.approx(2 / 3)
    assert resultat["suggestions_erronees_absentes"] == 0.5
    assert resultat["abstentions"] == 2
    with pytest.raises(ValueError):
        recherche([(False, 1, True)])


def test_groupes_mixtes_et_isoles():
    resultat = regroupement({"a": "I1", "b": "I1", "c": "I2", "d": "I2"}, [["a", "b", "c"]])
    assert resultat["precision"] == pytest.approx(1 / 3)
    assert resultat["rappel"] == 0.5
    assert resultat["groupes_mixtes"] == 1 and resultat["isoles"] == 1
    with pytest.raises(ValueError):
        regroupement({"a": "I1"}, [["a"], ["a"]])


def test_mesure_du_temps():
    appels = []
    mesure = temps_execution(lambda: appels.append(1), 3)
    assert len(appels) == 3 and mesure["repetitions"] == 3
    assert 0 <= mesure["mediane"] <= mesure["p95"]
    with pytest.raises(ValueError):
        temps_execution(lambda: None, 0)


def test_regle_stricte_et_empreinte_du_fichier_exact():
    octets = json.dumps(REGLE).encode()
    lue = lire_regle(octets)
    assert lue.empreinte == hashlib.sha256(octets).hexdigest()
    assert lire_regle(octets + b"\n").empreinte != lue.empreinte
    assert lue.marge_fixe == 0.1 and lue.suggestions_erronees_cible is None
    for invalide in ({"plafonds_fmr": {"fratrie": 0.2}}, {"inconnu": 1}, {"format": "autre"}, {"budget": {}},
                     {"relations_facultatives": ["fratrie"]}, {"plafonds_fnmr": {"0-9": 0.1}},
                     {"etalonnage": REGLE["etalonnage"] | {"marge": {}}},
                     {"effectifs": REGLE["effectifs"] | {"denominateur_minimum": 2}},
                     {"repartition": {"graine": 1, "proportions": {"developpement": 0.5, "etalonnage": 0.5,
                                                                   "test": 0.5}}}):
        with pytest.raises(ValueError, match="Règle"):
            regle(**invalide)
    with pytest.raises(ValueError):
        lire_regle(b'{"format": 1, "format": 2}')
    with pytest.raises(ValueError):
        json_strict("[NaN]")


def test_repartition_deterministe_par_unites_liees():
    familles = [f"F{i}" for i in range(10)]
    unites = unites_familiales(familles, [("F3", "F1"), ("F1", "F7")])
    assert unites["F1"] == unites["F3"] == unites["F7"] == "F1"
    proportions = {"developpement": 0.4, "etalonnage": 0.3, "test": 0.3}
    lots = repartir_familles(unites, graine=5, proportions=proportions)
    assert lots == repartir_familles(dict(reversed(unites.items())), graine=5, proportions=proportions)
    assert lots["F1"] == lots["F3"] == lots["F7"]
    assert set(lots.values()) == {"developpement", "etalonnage", "test"}
    assert lots != repartir_familles(unites, graine=6, proportions=proportions)
    with pytest.raises(ValueError, match="par lot"):
        repartir_familles(unites_familiales(["A", "B", "C"], [("A", "B")]), graine=1, proportions=proportions)
    with pytest.raises(ValueError, match="inconnue"):
        unites_familiales(["A"], [("A", "Z")])


def test_etalonnage_du_seuil_a_fmr_cible():
    scores = [i / 100 for i in range(100)]
    resultat = etalonner_seuil(scores, 0.05)
    assert resultat["fausses_correspondances"] == 5 and resultat["fmr_observe"] == 0.05
    assert 0.94 < resultat["seuil"] <= 0.95 and resultat["resolution_suffisante"]
    court = etalonner_seuil([0.2, None, 0.4], 0.05)
    assert court["seuil"] > 0.4 and court["paires"] == 3 and not court["resolution_suffisante"]
    assert etalonner_seuil([None, None], 0.5)["seuil"] == -1
    with pytest.raises(ValueError, match="impossible"):
        etalonner_seuil([1.0, 1.0], 0.1)
    with pytest.raises(ValueError):
        etalonner_seuil([], 0.1)


def test_suggestion_identique_a_la_regle_d_abstention_du_parcours():
    for scores in ((), (0.9,), (0.9, 0.85), (0.9, 0.5), (0.4, 0.1)):
        candidats = [Candidat(f"I{i}", score) for i, score in enumerate(scores)]
        attendu = retenir_candidat(candidats, 0.6, 0.1) is not None
        assert suggestion(Requete(scores, False, None), 0.6, 0.1) is attendu
    with pytest.raises(ValueError):
        Requete((0.1, 0.9), False, None)
    with pytest.raises(ValueError):
        Requete((0.9,), False, 1)


def test_etalonnage_de_la_marge_sur_requetes_absentes():
    requetes = [Requete((0.9, 0.9 - ecart), False, None) for ecart in (0.05, 0.1, 0.2, 0.4)]
    requetes += [Requete((0.9, 0.1), True, 1), Requete((0.2, 0.1), False, None)]
    resultat = etalonner_marge(requetes, 0.5, 0.2)
    assert resultat["requetes_absentes"] == 5 and resultat["suggestions_erronees"] == 1
    assert 0.2 < resultat["marge"] < 0.21
    assert etalonner_marge(requetes, 0.95, 0)["marge"] == 0
    with pytest.raises(ValueError, match="impossible"):
        etalonner_marge([Requete((0.9,), False, None)], 0.5, 0)
    with pytest.raises(ValueError, match="Aucune"):
        etalonner_marge([Requete((0.9,), True, 1)], 0.5, 0)


def test_mesure_par_unites_familiales_et_wilson():
    observations = [((f"F{i % 5}",), i % 10 == 0) for i in range(100)]
    mesure = mesurer(observations, repetitions=200, graine=1)
    assert mesure == mesurer(observations, repetitions=200, graine=1)
    assert (mesure["numerateur"], mesure["denominateur"], mesure["familles"]) == (10, 100, 5)
    assert mesure["part_maximale_famille"] == 0.2
    assert mesure["ic95"]["basse"] < 0.1 < mesure["ic95"]["haute"]
    sans_erreur = mesurer([((f"F{i % 5}", f"F{(i + 1) % 5}"), False) for i in range(50)], repetitions=200)
    assert sans_erreur["ic95"]["basse"] == 0 and sans_erreur["ic95"]["haute"] == intervalle_wilson(0, 50)[1] > 0.05
    assert sans_erreur["part_maximale_famille"] == 0.4
    assert mesurer([(("F1",), True)] * 1000, repetitions=200)["ic95"] is None
    assert mesurer([], repetitions=200)["taux"] is None
    with pytest.raises(ValueError):
        mesurer([(("",), True)])


def test_verdict_a_trois_etats():
    r = regle()

    def mesure(erreurs, total, familles=5):
        return mesurer([((f"F{i % familles}",), i < erreurs) for i in range(total)], repetitions=200)

    assert verdict(mesure(0, 200), r, plafond=0.1)["verdict"] == RESPECTE
    assert verdict(mesure(100, 200), r, plafond=0.1)["verdict"] == NE_RESPECTE_PAS
    proche = verdict(mesure(20, 200), r, plafond=0.1)
    assert proche == {"verdict": NON_CONCLUANT, "motifs": ["intervalle_chevauche_la_limite"], "plafond": 0.1}
    assert verdict(mesure(200, 200), r, plancher=0.5)["verdict"] == RESPECTE
    assert verdict(mesure(10, 200), r, plancher=0.5)["verdict"] == NE_RESPECTE_PAS
    assert verdict(mesure(10, 10), r, plafond=0.1)["motifs"] == ["denominateur_insuffisant"]
    assert verdict(mesure(200, 200, familles=2), r, plafond=0.1)["motifs"] == ["familles_insuffisantes"]
    unique = verdict(mesure(1000, 1000, familles=1), r, plafond=0.1)
    assert unique["verdict"] == NON_CONCLUANT and "famille_dominante" in unique["motifs"]
    assert verdict(None, r, plafond=0.1)["motifs"] == ["mesure_absente"]
    with pytest.raises(ValueError):
        verdict(None, r)
    assert verdict_budget(500, maximum=1024)["verdict"] == RESPECTE
    assert verdict_budget(0.1, minimum=1)["verdict"] == NE_RESPECTE_PAS
    assert verdict_budget(None, maximum=1)["verdict"] == NON_CONCLUANT
    assert verdict_global([RESPECTE, RESPECTE]) == RESPECTE
    assert verdict_global([RESPECTE, NON_CONCLUANT]) == NON_CONCLUANT
    assert verdict_global([NON_CONCLUANT, NE_RESPECTE_PAS]) == NE_RESPECTE_PAS
    assert verdict_global([]) == NON_CONCLUANT


def test_difference_appariee_entre_moteurs():
    unites = [(f"F{i % 4}",) for i in range(80)]
    premier = [(u, False) for u in unites]
    second = [(u, i % 3 == 0) for i, u in enumerate(unites)]
    ecart = difference_appariee(premier, second, repetitions=200, graine=2)
    assert ecart["ecart"] == -27 / 80 and ecart["ic95"]["haute"] < 0 and ecart["familles"] == 4
    with pytest.raises(ValueError, match="non constant"):
        difference_appariee(premier, second[:-1])


def test_petites_cellules_masquees():
    brut = {"a": {"numerateur": 1, "denominateur": 3, "taux": 1 / 3}, "b": {"erreurs": 0, "paires": 40, "taux": 0},
            "liste": [{"denominateur": 0}], "seuil": 0.4}
    masque = masquer_petites_cellules(brut, 5)
    assert masque["a"] == masque["liste"][0] == {"masquee": True, "effectif_inferieur_a": 5}
    assert masque["b"] == brut["b"] and masque["seuil"] == 0.4
    assert brut["a"]["denominateur"] == 3
    assert [masquer_effectif(n, 5) for n in (0, 3, 5)] == [0, "<5", 5]
    seuil = rapport([Paire(0.9, False, "fratrie", None)], 0.8)
    assert masquer_petites_cellules(seuil, 5)["faux_rapprochements_par_relation"]["fratrie"]["masquee"]


def test_accord_entre_annotateurs():
    accord = accord_annotateurs(["a", "a", "b", "b"], ["a", "a", "b", "a"])
    assert accord["accord_observe"] == 0.75 and accord["kappa"] == pytest.approx(0.5)
    assert accord_annotateurs(["a"], ["a"])["kappa"] is None
    assert accord_annotateurs([], [])["denominateur"] == 0
    with pytest.raises(ValueError):
        accord_annotateurs(["a"], [])


def test_association_fragmentation_et_stabilite():
    assert associer_zones([(0, 0, 10, 10), (30, 30, 10, 10)], [(31, 31, 10, 10), (90, 90, 5, 5)]) == [None, 0]
    resultat = regroupement({"a": "I1", "b": "I1", "c": "I1", "d": "I2"}, [["a", "b"], ["d"]])
    assert resultat["fragmentation"] == 1 and resultat["isoles"] == 2
    assert stabilite_regroupement([[["a", "b"], ["c"]], [["b", "a"]], [["a", "b", "c"]]]) == {
        "ordres": 3, "jaccard_minimal": pytest.approx(1 / 3)}
    assert stabilite_regroupement([[["a"]]])["jaccard_minimal"] is None


def test_cout_execution():
    cout = cout_execution(lambda element: sum(range(1000)), [1, 2, 3, 4])
    assert cout["photos"] == 4 and cout["mediane_secondes_par_photo"] <= cout["p95_secondes_par_photo"]
    assert cout["debit_photos_par_seconde"] > 0 and (cout["pic_ram_mo"] is None or cout["pic_ram_mo"] > 1)
    with pytest.raises(ValueError):
        cout_execution(lambda element: None, [])
