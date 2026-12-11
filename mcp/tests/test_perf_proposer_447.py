"""#447 : calculs d'arbre_proposer réutilisés ou accélérés — résultats identiques à un calcul complet.

Statuts de preuve et contrôles de cohérence par personne réutilisés du calcul précédent quand leurs entrées sont
inchangées ; copie de l'arbre par pickle ; parcours des citations sans générateurs imbriqués. Fixture famille.ged."""

from __future__ import annotations

import copy
from dataclasses import fields, is_dataclass

import pytest

from genealogiste_mcp import coherence
from genealogiste_mcp.gramps import mapping
from genealogiste_mcp.models import Citation
from genealogiste_mcp.tree.integrite import iter_citations
from genealogiste_mcp.tree.ops import copie_arbre


def _iter_citations_reference(obj):
    """Parcours d'origine (générateurs récursifs), référence de l'ordre attendu."""
    if isinstance(obj, Citation):
        yield obj
    if isinstance(obj, list):
        for x in obj:
            yield from _iter_citations_reference(x)
    elif is_dataclass(obj) and not isinstance(obj, type):
        for f in fields(obj):
            if f.name != "extra":
                yield from _iter_citations_reference(getattr(obj, f.name))


def test_iter_citations_meme_parcours(tree):
    owners = [*tree.personnes.values(), *tree.familles.values(), *tree.medias.values(), *tree.sources.values()]
    assert any(list(iter_citations(o)) for o in owners)
    for o in owners:
        assert [id(c) for c in iter_citations(o)] == [id(c) for c in _iter_citations_reference(o)]
    assert list(iter_citations("texte")) == [] and list(iter_citations(None)) == []


def test_copie_arbre_independante(tree):
    c = copie_arbre(tree)
    assert c == tree and c is not tree
    c.personnes["I1"].noms[0].prenoms = "Autre"
    c.personnes["I1"].evenements[0].citations.clear()
    assert tree.personnes["I1"].noms[0].prenoms == "Jean" and c != tree


def _mutations():
    def date_pere(t):  # le père naît après l'enfant : alerte chez l'enfant (I3), entrée « proche » de I3
        next(e for e in t.personnes["I1"].evenements if e.type == "BIRT").date = "1850"

    def source(t):  # S1 devient une copie de S2 : sources indépendantes, donc statuts, des citations de S1
        t.sources["S1"].original = "S2"

    def filiation(t):  # citation ajoutée au lien de filiation d'un enfant de F1 (statut de la filiation)
        t.familles["F1"].enfants[0].citations.append(Citation(source="S3", page="Acte de naissance",
                                                              type_source="originale", information="primaire"))

    def citation(t):
        t.personnes["I2"].evenements[0].citations.append(Citation(source="S1", page="Nouvelle", type_source="originale",
                                                                  information="primaire"))

    return [date_pere, source, filiation, citation]


@pytest.mark.parametrize("muter", _mutations(), ids=lambda f: f.__name__)
def test_preuves_et_coherence_reutilisees_identiques(tree, muter):
    mapping._FAITS.clear()
    coherence._CONTROLES.clear()
    avant_preuves, avant_alertes = mapping.proof_data(tree), coherence.check_tree(tree)
    apres = copy.deepcopy(tree)
    muter(apres)
    memo_preuves, memo_alertes = mapping.proof_data(apres), coherence.check_tree(apres)  # mémos de ``tree``
    mapping._FAITS.clear()
    coherence._CONTROLES.clear()
    assert memo_preuves == mapping.proof_data(apres)
    assert memo_alertes == coherence.check_tree(apres)
    assert (memo_preuves, memo_alertes) != (avant_preuves, avant_alertes)  # la mutation change bien le résultat


def test_alertes_rendues_en_copies(tree):
    coherence._CONTROLES.clear()
    a = coherence.check_tree(tree)
    assert a
    for i in a:
        i["message"] = "modifié"
    assert all(i["message"] != "modifié" for i in coherence.check_tree(tree))
