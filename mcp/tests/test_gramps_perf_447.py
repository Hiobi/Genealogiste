"""#447 : backend gramps sans copie complète de la base — rafraîchissement en copie sur écriture, lecture (arbre)
réutilisée tant que la base ne change pas, journal des transactions lu de façon incrémentale ; résultats identiques.
Faux Gramps Web (tests/gramps_fake.py), données fictives uniquement."""

from __future__ import annotations

import copy
import json
import re
import threading

import pytest
from gramps_fake import URL, FakeGrampsWeb

from genealogiste_mcp import server
from genealogiste_mcp.config import Config
from genealogiste_mcp.fichiers import lire_jsonl
from genealogiste_mcp.gramps import vivants as vv
from genealogiste_mcp.gramps.mapping import GrampsDb, apply_items, diff, gramps_to_tree, tree_to_gramps
from genealogiste_mcp.tree.proposals import prepare

CIT_DEATH = [{"op": "ajouter_citation", "cible": {"type": "evenement", "uid": "11111111-1111-4111-8111-111111111113"},
              "citation": {"source": "S1", "page": "Décès 1885, acte n° 3", "type_source": "originale",
                           "information": "primaire", "consultation": "image"}}]


@pytest.fixture
def fake():
    with FakeGrampsWeb() as f:
        yield f


@pytest.fixture
def gapp(tmp_path, fake, tree):
    for objs in tree_to_gramps(tree).objects.values():
        for o in objs.values():
            fake.put(o)
    cfg = Config(data_dir=tmp_path / "donnees", cache_path=tmp_path / "cache.sqlite", backend="gramps",
                 gramps_url=URL, gramps_user="sosa", gramps_password="secret", gramps_ttl=0,
                 gramps_prive_vivants="propose")
    a = server.App(cfg, sleeper=lambda s: None)
    server.set_app(a)
    yield a
    server.set_app(None)


def test_rafraichissement_sans_changement_sans_copie(gapp):
    b = gapp.backend
    db = b.snapshot(fresh=True)
    tree = b.load()
    assert b.snapshot(fresh=True) is db and b.last_refresh == {}  # même objet : ni copie ni relecture
    assert b.load(fresh=True) is tree  # arbre lu une seule fois tant que la base ne change pas
    assert b.etat(fresh=True)[1] is tree


def test_rafraichissement_copie_sur_ecriture(gapp, fake):
    b = gapp.backend
    db = b.snapshot(fresh=True)
    avant = copy.deepcopy(db.objects)
    tree = b.load()
    fake.ui_edit("Person", "I2", lambda o: o["primary_name"].update(first_name="Marie-Anne"))
    neuf = b.snapshot(fresh=True)
    assert neuf is not db and db.objects == avant  # l'ancienne base n'est jamais modifiée
    h2 = fake.find("Person", "I2")["handle"]
    assert neuf.get("Person", h2)["primary_name"]["first_name"] == "Marie-Anne"
    h1 = fake.find("Person", "I1")["handle"]
    assert neuf.get("Person", h1) is db.get("Person", h1)  # objets inchangés partagés
    assert b.load() is not tree and b.load().personnes["I2"].noms[0].prenoms == "Marie-Anne"


def test_apply_items_et_avec_prive_ne_modifient_pas_la_base(gapp, fake):
    db = gapp.backend.snapshot(fresh=True)
    avant = copy.deepcopy(db.objects)
    h = fake.find("Person", "I1")["handle"]
    nouveau = {**copy.deepcopy(db.get("Person", h)), "gramps_id": "I1"}
    nouveau["primary_name"]["first_name"] = "Autre"
    out = apply_items(db, [{"type": "update", "_class": "Person", "handle": h, "old": db.get("Person", h),
                            "new": nouveau}])
    prive = vv.avec_prive(db, [("Person", h)])
    assert db.objects == avant
    assert out.get("Person", h)["primary_name"]["first_name"] == "Autre" and out.get("Person", h) is not nouveau
    assert prive.get("Person", h)["private"] is True and db.get("Person", h).get("private") is not True
    assert prive.objects == {**avant, "Person": {**avant["Person"], h: {**avant["Person"][h], "private": True}}}


def test_lecture_reutilisee_identique(gapp, tree):
    """tree_to_gramps et diff avec la lecture déjà calculée donnent exactement le même résultat qu'en la recalculant."""
    b = gapp.backend
    db, lu, info = b.etat(fresh=True)
    ctx_tree = copy.deepcopy(lu)
    ctx_tree.personnes["I2"].noms[0].prenoms = "Marie-Anne"
    a = tree_to_gramps(ctx_tree, base=db)
    r = tree_to_gramps(ctx_tree, base=db, lecture=(lu, info))
    assert a.objects == r.objects
    assert diff(db, a) == diff(db, r, info=info) and diff(db, a)
    assert gramps_to_tree(db)[1].represented == info.represented


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


def _sans_uuid(o):
    """UID tirés au hasard à chaque calcul (uuid4 des objets nouveaux du modèle) remplacés par un repère fixe."""
    if isinstance(o, dict):
        return {k: _sans_uuid(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_sans_uuid(x) for x in o]
    return "<uuid4>" if isinstance(o, str) and UUID.match(o) else o


def test_proposition_identique_et_journal_incremental(gapp, fake):
    b = gapp.backend
    ops = [{"op": "modifier_personne", "id": "I2", "noms": [{"prenoms": "Marie-Anne", "nom": "DUPONT"}]}]
    p = server.arbre_proposer(ops, "Prénom", "Acte lu.", None)
    assert "jeton" in p
    items = b.tokens.peek(p["jeton"])["items"]
    # même proposition calculée sans rien réutiliser : base copiée en profondeur, lecture recalculée partout
    db = GrampsDb(copy.deepcopy(b.db.objects))
    lu = gramps_to_tree(db, b.taches)[0]
    ctx = prepare(lu, ops, "Prénom", "Acte lu.", None, b.exiger_source, b.media, b.name, b.taches, b.registre)[0]
    new = tree_to_gramps(ctx.tree, base=db, strict=b.strict, generated=b.notes_auto != "false", forme=b.forme,
                         liens=b.notes_liens, taches=b.taches)
    new, _ = b._proteger_dans(db, lu, ctx, new)
    assert _sans_uuid(json.loads(json.dumps(diff(db, new)))) == _sans_uuid(items) and items
    assert "transaction" in server.arbre_appliquer(p["jeton"])
    b.transactions(1)  # journal créé par l'écriture : première lecture complète
    complet = b._lecteur_log.relectures_completes
    q = server.arbre_proposer([{**ops[0], "noms": [{"prenoms": "Marie", "nom": "DUPONT"}]}], "Prénom", "Acte lu.", None)
    assert "transaction" in server.arbre_appliquer(q["jeton"])
    merged: dict[str, dict] = {}
    for e in lire_jsonl(b.log_path)[0]:
        merged.setdefault(e.get("id", ""), {}).update(e)
    assert b.transactions(1_000_000) == list(merged.values()) and len(merged) == 2
    assert b._lecteur_log.relectures_completes == complet  # lignes de la seconde écriture lues en ajout seul
    assert b._lecteur_log.lectures_incrementales >= 1


def test_lectures_concurrentes_coherentes(gapp, fake):
    """Lectures parallèles pendant des rafraîchissements : l'arbre servi est toujours celui de la base publiée."""
    b = gapp.backend
    b.snapshot(fresh=True)
    erreurs: list[str] = []
    stop = threading.Event()

    def lire():
        while not stop.is_set():
            db, tree, _ = b.etat(fresh=False)
            if gramps_to_tree(db)[0].personnes.keys() != tree.personnes.keys():
                erreurs.append("arbre et base incohérents")

    fils = [threading.Thread(target=lire) for _ in range(3)]
    for f in fils:
        f.start()
    try:
        for i in range(5):
            fake.ui_edit("Person", "I2", lambda o, i=i: o["primary_name"].update(first_name=f"Prénom{i}"))
            assert b.load(fresh=True).personnes["I2"].noms[0].prenoms == f"Prénom{i}"
    finally:
        stop.set()
        for f in fils:
            f.join()
    assert not erreurs


def test_copie_rapide_equivaut_a_deepcopy(gapp):
    from genealogiste_mcp.gramps.mapping import _copie

    db = gapp.backend.snapshot(fresh=True)
    for objets in db.objects.values():
        for o in objets.values():
            c = _copie(o)
            assert c == copy.deepcopy(o) and c is not o
    o = {"a": [{"b": (1, [2])}], "c": {"d": None}}
    c = _copie(o)
    c["a"][0]["b"][1].append(3)
    c["c"]["d"] = 1
    assert o == {"a": [{"b": (1, [2])}], "c": {"d": None}}  # aucune partie partagée, tuples compris
