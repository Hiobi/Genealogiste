import pytest

from genealogiste_mcp import server
from genealogiste_mcp.models import Tree
from genealogiste_mcp.tree.ops import OpError, apply_ops


@pytest.mark.parametrize("valeur,attendu", [
    ("Test", ["Test"]), (["Test", "Suite"], ["Test", "Suite"]), ([], []),
])
@pytest.mark.parametrize("format_texte", ["texte", "markdown"])
def test_ajouter_personne_notes_entieres(valeur, attendu, format_texte):
    ctx = apply_ops(Tree(), [{"op": "ajouter_personne", "noms": [{"nom": "EXEMPLE"}],
                             "notes": valeur, "format_texte": format_texte}])
    assert ctx.tree.personnes["I1"].notes == attendu


@pytest.mark.parametrize("valeur,attendu", [
    ("Test", ["Avant", "Test"]), (["Test", "Suite"], ["Avant", "Test", "Suite"]), ([], ["Avant"]),
])
@pytest.mark.parametrize("format_texte", ["texte", "markdown"])
def test_modifier_personne_notes_entieres(valeur, attendu, format_texte):
    ctx = apply_ops(Tree(), [
        {"op": "ajouter_personne", "ref": "p", "noms": [{"nom": "EXEMPLE"}], "notes": ["Avant"]},
        {"op": "modifier_personne", "id": "$p", "notes_ajout": valeur, "format_texte": format_texte},
    ])
    assert ctx.tree.personnes["I1"].notes == attendu


@pytest.mark.parametrize("champ", ["notes", "notes_ajout"])
@pytest.mark.parametrize("valeur", [None, 42, {"texte": "Test"}, ["Test", 42]])
def test_notes_invalides_refusees_sans_modifier_arbre(champ, valeur):
    arbre = apply_ops(Tree(), [{"op": "ajouter_personne", "noms": [{"nom": "EXEMPLE"}]}]).tree
    op = ({"op": "ajouter_personne", "noms": [{"nom": "EXEMPLE"}]} if champ == "notes"
          else {"op": "modifier_personne", "id": "I1"})
    with pytest.raises(OpError, match=rf"{champ} : texte ou liste de textes attendu"):
        apply_ops(arbre, [{**op, champ: valeur}])
    assert len(arbre.personnes) == 1
    assert arbre.personnes["I1"].notes == []


def test_propose_does_not_write(app_famille):
    before = app_famille.store.text()
    p = server.arbre_proposer(
        [{"op": "ajouter_evenement", "cible": "I4", "evenement": {"type": "DEAT", "date": "vers 1880",
                                                                  "non_source": True, "motif": "tradition familiale"}}],
        "Décès de Jean MARTIN (I4)", "Indice tiré d'un recensement.")
    assert "jeton" in p and "+1 DEAT" in p["diff"] and "ABT 1880" in p["diff"]
    assert app_famille.store.text() == before


def test_apply_commits_with_justification(app_famille):
    p = server.arbre_proposer(
        [{"op": "ajouter_citation", "cible": {"type": "evenement", "uid": "11111111-1111-4111-8111-111111111113"},
          "citation": {"source": "S1", "page": "Décès 1885, acte n° 3", "type_source": "originale",
                       "information": "primaire"}}],
        "Acte de décès de Jean MARTIN", "Acte lu sur le registre des décès de Rochefort, 1885.")
    assert "Validé" not in p["message_de_commit"]  # rien n'est validé à la proposition (#17)
    r = server.arbre_appliquer(p["jeton"])
    assert r["commit"]
    log = server.arbre_historique(1)[0]["message"]
    assert "Justification : Acte lu" in log and "2 E 299, Registres d'état civil de Rochefort" in log
    assert f"Validé explicitement par l'utilisateur (proposition {p['jeton']})" in log
    death = next(f for f in server.arbre_statut_preuve("I1") if f["fait"] == "DEAT")
    assert death["statut"] == "probable"


def test_token_single_use_and_stale(app_famille):
    p1 = server.arbre_proposer([{"op": "marquer_vivant", "id": "I7", "vivant": "N"}], "t", "j")
    p2 = server.arbre_proposer([{"op": "marquer_vivant", "id": "I6", "vivant": "N"}], "t", "j")
    assert "commit" in server.arbre_appliquer(p1["jeton"])
    assert "erreur" in server.arbre_appliquer(p1["jeton"])  # usage unique
    assert "a changé" in server.arbre_appliquer(p2["jeton"])["erreur"]  # base obsolète


def test_justification_required(app_famille):
    assert "erreur" in server.arbre_proposer([{"op": "marquer_vivant", "id": "I7", "vivant": "N"}], "t", " ")


def test_refs_and_validation(app_famille):
    p = server.arbre_proposer([
        {"op": "ajouter_source", "ref": "s", "titre": "Recensement 1856", "type_source": "originale"},
        {"op": "ajouter_personne", "ref": "x", "noms": [{"prenoms": "Anne", "nom": "MARTIN"}], "sexe": "F",
         "evenements": [{"type": "BIRT", "date": "12 vendémiaire an III",
                         "citations": [{"source": "$s", "page": "f° 3"}]}]},
        {"op": "lier_enfant", "famille": "F2", "enfant": "$x", "citations": [{"source": "$s", "page": "f° 3"}]},
    ], "Ajout d'Anne", "Recensement 1856.")
    assert p["references_creees"] == {"s": "S5", "x": "I10"}
    assert "FRENCH_R 12 VEND 3" in p["diff"]
    bad = server.arbre_proposer([{"op": "ajouter_evenement", "cible": "I1",
                                  "evenement": {"type": "BIRT", "citations": [{"source": "S99"}]}}], "t", "j")
    assert "source inconnue" in bad["erreur"]
    bad = server.arbre_proposer([{"op": "ajouter_evenement", "cible": "I1",
                                  "evenement": {"type": "BIRT", "date": "un jour",
                                                "citations": [{"source": "S1"}]}}], "t", "j")
    assert "Date non reconnue" in bad["erreur"]


def test_manual_status_only_negative(app_famille):
    r = server.arbre_proposer([{"op": "definir_statut", "cible": {"type": "evenement",
                               "uid": "33333333-3333-4333-8333-333333333332"}, "statut": "confirme",
                               "justification": "x"}], "t", "j")
    assert "calculés" in r["erreur"]
    p = server.arbre_proposer([{"op": "definir_statut", "cible": {"type": "evenement",
                               "uid": "33333333-3333-4333-8333-333333333332"}, "statut": "refute",
                               "justification": "Arbre en ligne sans source, contredit par l'acte n° 120"}],
                              "Réfutation", "L'acte de naissance prime.")
    server.arbre_appliquer(p["jeton"])
    births = [f for f in server.arbre_statut_preuve("I3") if f["fait"] == "BIRT"]
    assert {f["statut"] for f in births} == {"probable", "refute"}


def test_merge_never_automatic_and_requires_justification(app_famille):
    r = server.arbre_proposer([{"op": "fusionner_personnes", "conserver": "I1", "absorber": "I4"}], "t", "j")
    assert "justification obligatoire" in r["erreur"]
    p = server.arbre_proposer([{"op": "fusionner_personnes", "conserver": "I1", "absorber": "I4",
                                "justification": "test"}], "Fusion", "test")
    assert "-0 @I4@ INDI" in p["diff"]
    server.arbre_appliquer(p["jeton"])
    t = app_famille.tree()
    assert "I4" not in t.personnes
    assert "F3" in t.personnes["I1"].famc
    assert t.familles["F3"].child("I1")


def test_merge_refuses_different_sex(app_famille):
    r = server.arbre_proposer([{"op": "fusionner_personnes", "conserver": "I1", "absorber": "I2",
                                "justification": "x"}], "t", "j")
    assert "Sexes différents" in r["erreur"]


def test_split(app_famille):
    p = server.arbre_proposer([{"op": "scinder_personne", "id": "I3", "ref": "n",
                                "evenements": ["33333333-3333-4333-8333-333333333332"],
                                "justification": "Deux Pierre distincts : celui de 1848 vient d'un autre arbre"}],
                              "Scission", "voir justification")
    server.arbre_appliquer(p["jeton"])
    t = app_famille.tree()
    new = t.personnes[p["references_creees"]["n"]]
    assert [e.date for e in new.evenements] == ["1848"]
    assert [e.date for e in t.personnes["I3"].evenements] == ["3 MAY 1846"]


def test_import_gedcom_add_mode(app_famille, fixtures):
    p = server.arbre_importer_gedcom(str(fixtures / "legacy551.ged"), "ajouter")
    assert p["import"]["personnes"] == 1
    server.arbre_appliquer(p["jeton"])
    t = app_famille.tree()
    imported = [x for x in t.personnes.values() if x.nom_principal.nom == "MARTINI"]
    assert imported and imported[0].id == "I10"
    assert imported[0].fams == ["F4"] and t.familles["F4"].epoux == "I10"


def test_new_coherence_alerts_reported(app_famille):
    p = server.arbre_proposer([{"op": "ajouter_evenement", "cible": "I4",
                                "evenement": {"type": "DEAT", "date": "1800",
                                              "citations": [{"source": "S1", "page": "x"}]}}], "t", "j")
    assert any(a["code"] == "deces_avant_naissance" for a in p["nouvelles_alertes_coherence"])


@pytest.mark.parametrize("fmt", ["gedcom7", "gedcom551", "gramps", "mermaid_asc", "mermaid_desc", "svg_asc",
                                 "svg_desc", "fiche"])
def test_exports(app_famille, fmt, tmp_path):
    out = server.arbre_exporter(fmt, str(tmp_path / f"x.{fmt}"), id="I1", generations=3)
    assert "erreur" not in out
    content = (tmp_path / f"x.{fmt}").read_text()
    assert content
    if fmt.startswith("gedcom"):
        assert "Lucas" not in content and "Vivant" in content  # vivant masqué
    if fmt == "gramps":
        assert "<people>" in content and 'cformat="French Republican"' in content
    if fmt == "mermaid_asc":
        assert "S2 --> S1" in content


def test_ascendance_sosa(app_famille):
    rows = server.arbre_ascendance("I3", 3)
    assert {r["sosa"]: r["id"] for r in rows} == {1: "I3", 2: "I1", 3: "I2", 4: "I6"}


def test_fiche_and_gaps(app_famille):
    fiche = server.arbre_fiche("I3")
    assert "contradictoire" in fiche and "Prochaines sources" in fiche
    assert "Vivant" in server.arbre_fiche("I9") or "vivante" in server.arbre_fiche("I9")
    lac = server.arbre_lacunes("I1")
    assert lac["plan"][0]["priorite"] <= 1
    assert any(x["fait"] == "DEAT" for x in lac["plan"])
    assert server.arbre_lacunes()["personnes_a_traiter"] > 0


# ---------------------------------------------------------------- marqueur d'exclusion (marquer_exclu)

def test_marquer_exclu_aller_retour(app_famille):
    p = server.arbre_proposer([{"op": "marquer_exclu", "personne": "I9", "exclu": True,
                                "motif": "demande de l'intéressé (fictif)"}], "Exclusion", "Ne veut pas être cherché.")
    assert "+1 _EXCLU Y" in p["diff"]
    assert any("exclu" in x and "demande de l'intéressé (fictif)" in x for x in p["resume"])
    assert "commit" in server.arbre_appliquer(p["jeton"])
    assert app_famille.tree().personnes["I9"].exclu is True
    texte = app_famille.store.text()
    assert "1 _EXCLU Y" in texte and "_EXCLU https://" in texte  # balise et déclaration SCHMA
    assert "demande de l'intéressé" not in texte  # le motif reste dans l'historique, pas dans l'arbre
    assert "demande de l'intéressé (fictif)" in server.arbre_historique(1)[0]["message"]
    assert server.arbre_personne("I9")["exclu"] is True
    # exclu=false retire la balise et sa déclaration
    p = server.arbre_proposer([{"op": "marquer_exclu", "personne": "I9", "exclu": False,
                                "motif": "accord donné (fictif)"}], "Levée", "Accord reçu.")
    assert "-1 _EXCLU Y" in p["diff"]
    server.arbre_appliquer(p["jeton"])
    assert "_EXCLU" not in app_famille.store.text()
    assert app_famille.tree().personnes["I9"].exclu is False
    assert "accord donné (fictif)" in server.arbre_historique(1)[0]["message"]


def test_marquer_exclu_exige_motif(app_famille):
    for op in ({"op": "marquer_exclu", "personne": "I9", "exclu": True},
               {"op": "marquer_exclu", "personne": "I9", "exclu": True, "motif": "  "},
               {"op": "marquer_exclu", "personne": "I9", "exclu": False}):
        assert "motif" in server.arbre_proposer([op], "t", "j")["erreur"]
    for op in ({"op": "marquer_exclu", "personne": "I9", "exclu": "Y", "motif": "m"},
               {"op": "marquer_exclu", "personne": "I9", "motif": "m"}):
        assert "true ou false" in server.arbre_proposer([op], "t", "j")["erreur"]
    assert "erreur" in server.arbre_proposer(
        [{"op": "marquer_exclu", "personne": "I99", "exclu": True, "motif": "m"}], "t", "j")


def _exclure(pid: str) -> None:
    p = server.arbre_proposer([{"op": "marquer_exclu", "personne": pid, "exclu": True, "motif": "demande (fictif)"}],
                              "Exclusion", "Test (fictif).")
    assert "commit" in server.arbre_appliquer(p["jeton"])


def test_marquer_exclu_sans_effet_refuse(app_famille):
    """Opération sans effet : refus net, dans les deux sens (marquer_vivant n'a pas de convention propre : en mode
    fichier, seul « La proposition ne modifie rien » l'arrête)."""
    assert "I9 n'est pas exclu(e)" in server.arbre_proposer(
        [{"op": "marquer_exclu", "personne": "I9", "exclu": False, "motif": "m"}], "t", "j")["erreur"]
    _exclure("I9")
    assert "I9 est déjà exclu(e)" in server.arbre_proposer(
        [{"op": "marquer_exclu", "personne": "I9", "exclu": True, "motif": "m"}], "t", "j")["erreur"]


def _perdues(p: dict) -> list[str]:
    return [x for x in p["avertissements"] if x.startswith("Exclusion perdue")]


def test_exclusion_perdue_signalee(app_famille, famille_text, tmp_path):
    """Une exclusion qui disparaît sans marquer_exclu est nommée (avertissement et résumé, donc historique)."""
    _exclure("I9")
    _exclure("I4")
    source = tmp_path / "sans-marqueur.ged"
    source.write_text(famille_text, encoding="utf-8")
    # import remplacer d'un fichier sans le marqueur : les deux exclusions sont perdues, chacune nommée
    p = server.arbre_importer_gedcom(str(source), "remplacer")
    assert "erreur" not in p, p
    assert len(_perdues(p)) == 2 and any("I9 Lucas" in x and "ne porte plus le marqueur" in x for x in _perdues(p))
    assert any("I4 Jean" in x for x in _perdues(p))
    # résumé (message de commit) : ligne courte, la consigne reste aux avertissements
    assert sorted(x for x in p["resume"] if x.startswith("Exclusion perdue")) == [
        "Exclusion perdue : I4 Jean MARTIN", "Exclusion perdue : I9 Lucas MARTIN"]
    assert "- Exclusion perdue : I9 Lucas MARTIN\n" in p["message_de_commit"]
    # import ajouter : exclusions conservées, rien à signaler
    p = server.arbre_importer_gedcom(str(source), "ajouter")
    assert "erreur" not in p, p
    assert _perdues(p) == []
    # import remplacer d'un fichier qui porte le marqueur (même uid) : conservé, rien à signaler
    modifie = app_famille.store.text().replace("2 DATE 1990", "2 DATE 1991")
    assert modifie != app_famille.store.text()
    source.write_text(modifie, encoding="utf-8")
    assert _perdues(server.arbre_importer_gedcom(str(source), "remplacer")) == []
    # levée assumée : aucun signal
    p = server.arbre_proposer([{"op": "marquer_exclu", "personne": "I4", "exclu": False, "motif": "accord (fictif)"}],
                              "Levée", "Test (fictif).")
    assert _perdues(p) == [] and not any("perdue" in x for x in p["resume"])
    # personne supprimée : exclusion perdue, « n'est plus dans l'arbre »
    p = server.arbre_proposer([{"op": "supprimer_personne", "id": "I9", "justification": "erreur de saisie"}],
                              "Suppression", "Test (fictif).")
    assert "erreur" not in p, p
    assert len(_perdues(p)) == 1 and "I9 Lucas" in _perdues(p)[0] and "n'est plus dans l'arbre" in _perdues(p)[0]
    server.arbre_appliquer(p["jeton"])
    assert "- Exclusion perdue : I9 Lucas MARTIN\n" in server.arbre_historique(1)[0]["message"]


def test_exclu_sans_declaration_si_absent(app_famille):
    """Un arbre sans personne exclue garde le même en-tête (aucune déclaration _EXCLU ajoutée)."""
    from genealogiste_mcp.gedcom.mapping import write_gedcom
    assert "_EXCLU" not in write_gedcom(app_famille.tree())


@pytest.mark.parametrize("version", [7, 5])
def test_exclu_gedcom_lecture_ecriture(famille_text, version):
    from genealogiste_mcp.gedcom.mapping import read_gedcom, write_gedcom
    t = read_gedcom(famille_text.replace("0 @I9@ INDI", "0 @I9@ INDI\n1 _EXCLU Y\n1 _EXCLU Y", 1))[0]
    assert t.personnes["I9"].exclu is True and t.personnes["I9"].extra == []
    assert not any(p.exclu for pid, p in t.personnes.items() if pid != "I9")
    texte = write_gedcom(t, version)
    assert texte.count("1 _EXCLU Y") == 1  # marqueur de présence : une seule balise réécrite
    assert read_gedcom(texte)[0].personnes["I9"].exclu is True
    # _EXCLU N écrit à la main vaut absence ; balise sans valeur : exclusion (lecture protectrice)
    t = read_gedcom(famille_text.replace("0 @I9@ INDI", "0 @I9@ INDI\n1 _EXCLU N", 1))[0]
    assert t.personnes["I9"].exclu is False
    t = read_gedcom(famille_text.replace("0 @I9@ INDI", "0 @I9@ INDI\n1 _EXCLU", 1))[0]
    assert t.personnes["I9"].exclu is True and "1 _EXCLU Y" in write_gedcom(t, version)


def test_exclu_conserve_par_fusion_et_scission(app_famille):
    ops = [{"op": "marquer_exclu", "personne": "I9", "exclu": True, "motif": "demande (fictif)"},
           {"op": "ajouter_personne", "ref": "x", "noms": [{"prenoms": "Lucas", "nom": "MARTIN"}], "sexe": "M"},
           {"op": "fusionner_personnes", "conserver": "$x", "absorber": "I9", "justification": "même personne (fictif)"}]
    p = server.arbre_proposer(ops, "Fusion", "Test (fictif).")
    assert "erreur" not in p, p
    assert any("exclu" in x and "I9" in x for x in p["resume"] if x.startswith("Fusion, conflit résolu"))
    assert _perdues(p) == []  # l'exclusion de la fiche absorbée vit dans la fiche gardée
    server.arbre_appliquer(p["jeton"])
    nid = p["references_creees"]["x"]
    assert app_famille.tree().personnes[nid].exclu is True
    p = server.arbre_proposer([{"op": "scinder_personne", "id": nid, "ref": "y", "justification": "deux personnes",
                                "noms": [{"prenoms": "Luc", "nom": "MARTIN"}]}], "Scission", "Test (fictif).")
    assert "erreur" not in p, p
    server.arbre_appliquer(p["jeton"])
    t = app_famille.tree()
    assert t.personnes[nid].exclu and t.personnes[p["references_creees"]["y"]].exclu


def test_exclu_fusion_quand_la_fiche_gardee_est_exclue(app_famille):
    _exclure("I9")
    p = server.arbre_proposer([
        {"op": "ajouter_personne", "ref": "x", "noms": [{"prenoms": "Lucas", "nom": "MARTIN"}], "sexe": "M"},
        {"op": "fusionner_personnes", "conserver": "I9", "absorber": "$x", "justification": "même personne (fictif)"}],
        "Fusion", "Test (fictif).")
    assert "erreur" not in p, p
    assert _perdues(p) == [] and not any("exclu" in x for x in p["resume"])  # rien à résoudre ni à signaler
    server.arbre_appliquer(p["jeton"])
    assert app_famille.tree().personnes["I9"].exclu is True


def test_exclusion_perdue_fusion_puis_suppression(app_famille):
    """La fiche gardée d'une fusion reprend l'exclusion de la fiche absorbée : supprimée dans la même proposition,
    l'exclusion est perdue et nommée."""
    _exclure("I9")
    p = server.arbre_proposer([
        {"op": "ajouter_personne", "ref": "x", "noms": [{"prenoms": "Lucas", "nom": "MARTIN"}], "sexe": "M"},
        {"op": "fusionner_personnes", "conserver": "$x", "absorber": "I9", "justification": "même personne (fictif)"},
        {"op": "supprimer_personne", "id": "$x", "justification": "erreur (fictif)"}], "Fusion", "Test (fictif).")
    assert "erreur" not in p, p
    assert len(_perdues(p)) == 1 and "I9 Lucas MARTIN" in _perdues(p)[0] and "n'est plus dans l'arbre" in _perdues(p)[0]
    # fusion puis levée assumée sur la fiche gardée : aucun signal
    p = server.arbre_proposer([
        {"op": "ajouter_personne", "ref": "x", "noms": [{"prenoms": "Lucas", "nom": "MARTIN"}], "sexe": "M"},
        {"op": "fusionner_personnes", "conserver": "$x", "absorber": "I9", "justification": "même personne (fictif)"},
        {"op": "marquer_exclu", "personne": "$x", "exclu": False, "motif": "accord (fictif)"}], "Fusion", "Test.")
    assert "erreur" not in p, p
    assert _perdues(p) == []


def test_annulation_qui_leve_une_exclusion_signalee(app_famille):
    """arbre_annuler_modification du commit qui a posé le marqueur : exclusion perdue, nommée ; l'annulation d'un
    autre commit, ou d'une pose déjà levée, ne signale rien."""
    _exclure("I9")
    pose = server.arbre_historique(1)[0]["commit"]
    p = server.arbre_proposer([{"op": "marquer_vivant", "id": "I7", "vivant": "N"}], "t", "j")
    server.arbre_appliquer(p["jeton"])
    autre = server.arbre_historique(1)[0]["commit"]
    assert server.arbre_annuler_modification(autre)["avertissements"] == []
    u = server.arbre_annuler_modification(pose)
    assert len(u["avertissements"]) == 1 and u["avertissements"][0].startswith("Exclusion perdue : I9 Lucas MARTIN, ")
    assert "après cette annulation" in u["avertissements"][0]
    r = server.arbre_appliquer(u["jeton"])
    assert "Exclusion perdue : I9 Lucas MARTIN" in r["resume"]
    assert app_famille.tree().personnes["I9"].exclu is False
    # mode fichier : le commit d'annulation est un git revert, son message ne reprend pas la ligne (docs/operations.md)
    assert "Exclusion perdue" not in server.arbre_historique(1)[0]["message"]
