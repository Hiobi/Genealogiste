"""Micro-banc reproductible du backend gramps (#447) : arbre synthétique de taille comparable à un arbre réel
(environ 2 100 personnes, 3 500 événements, 4 800 citations), faux Gramps Web (tests/gramps_fake.py, respx) et
journal gramps-transactions.jsonl synthétique (environ 86 Mo par défaut). Données fictives uniquement.

    uv --directory mcp run python scripts/banc_gramps.py [--personnes 2100] [--journal-mo 86] [--repetitions 3]

Mesure, en secondes (médiane des répétitions) : lecture du journal des transactions, rafraîchissement sans
changement, arbre_proposer, arbre_appliquer, propositions_reprendre. Les temps incluent le faux serveur (sérialisation
des réponses en Python) : comparer des exécutions sur la même machine.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / "tests"))

from gramps_fake import URL, FakeGrampsWeb  # noqa: E402

from genealogiste_mcp import server  # noqa: E402
from genealogiste_mcp.config import Config  # noqa: E402
from genealogiste_mcp.gedcom.mapping import read_gedcom  # noqa: E402
from genealogiste_mcp.gramps.mapping import tree_to_gramps  # noqa: E402

NOMS = ["MARTIN", "BERNARD", "DUBOIS", "THOMAS", "ROBERT", "RICHARD", "PETIT", "DURAND", "LEROY", "MOREAU",
        "SIMON", "LAURENT", "LEFEBVRE", "MICHEL", "GARCIA", "DAVID", "BERTRAND", "ROUX", "VINCENT", "FOURNIER"]
PRENOMS_M = ["Jean", "Pierre", "Louis", "Joseph", "François", "Jacques", "Henri", "Charles", "Paul", "Auguste"]
PRENOMS_F = ["Marie", "Jeanne", "Louise", "Catherine", "Anne", "Marguerite", "Françoise", "Rosalie", "Julie"]
LIEUX = ["Lille, Nord, France", "Douai, Nord, France", "Arras, Pas-de-Calais, France", "Lens, Pas-de-Calais, France",
         "Valenciennes, Nord, France", "Cambrai, Nord, France", "Béthune, Pas-de-Calais, France"]


def gedcom_synthetique(n: int, graine: int = 447) -> str:
    """GEDCOM 7 fictif : couples par générations, naissance sourcée, décès pour les plus anciens, 20 sources."""
    rnd = random.Random(graine)
    lignes = ["0 HEAD", "1 GEDC", "2 VERS 7.0", "1 LANG fr"]
    personnes, familles = [], []
    nfam = 0
    for i in range(1, n + 1):
        sexe = "M" if i % 2 else "F"
        prenom = rnd.choice(PRENOMS_M if sexe == "M" else PRENOMS_F)
        nom = rnd.choice(NOMS)
        annee = 1950 - (i * 180 // n) - rnd.randint(0, 20)
        personnes.append((i, sexe, prenom, nom, annee))
    for i in range(1, n - 2, 2):  # couple (i, i+1), enfants : i+2.. (chaîne dense, chaque enfant dans une famille)
        nfam += 1
        enfants = [j for j in (i + 2 * nfam % 7 + 2, i + 3) if j <= n]
        familles.append((nfam, i, i + 1, sorted(set(enfants))))
    famc: dict[int, int] = {}
    fams: dict[int, list[int]] = {}
    for f, mari, femme, enfants in familles:
        fams.setdefault(mari, []).append(f)
        fams.setdefault(femme, []).append(f)
        for e in enfants:
            famc.setdefault(e, f)
    for i, sexe, prenom, nom, annee in personnes:
        lignes += [f"0 @I{i}@ INDI", f"1 NAME {prenom} /{nom}/", f"2 GIVN {prenom}", f"2 SURN {nom}", f"1 SEX {sexe}",
                   "1 BIRT", f"2 DATE {rnd.randint(1, 28)} MAR {annee}", f"2 PLAC {rnd.choice(LIEUX)}",
                   f"2 SOUR @S{1 + i % 20}@", f"3 PAGE Naissances {annee}, acte n° {i % 300}", "3 QUAY 3",
                   "3 _TYPE originale", "3 _INFO primaire"]
        if i % 3 == 0:
            lignes += [f"2 SOUR @S{1 + (i + 7) % 20}@", f"3 PAGE Table décennale {annee}", "3 _TYPE derivee"]
        if annee < 1900:
            lignes += ["1 DEAT", f"2 DATE {annee + 60}", f"2 PLAC {rnd.choice(LIEUX)}",
                       f"2 SOUR @S{1 + (i + 3) % 20}@", f"3 PAGE Décès {annee + 60}, acte n° {i % 200}",
                       "3 _TYPE originale", "3 _INFO primaire"]
        if i % 4 == 0:
            lignes += ["1 OCCU mineur", f"2 DATE {annee + 25}"]
        if i in famc:
            lignes.append(f"1 FAMC @F{famc[i]}@")
        for f in fams.get(i, []):
            lignes.append(f"1 FAMS @F{f}@")
    for f, mari, femme, enfants in familles:
        lignes += [f"0 @F{f}@ FAM", f"1 HUSB @I{mari}@", f"1 WIFE @I{femme}@"]
        lignes += [f"1 CHIL @I{e}@" for e in enfants]
        lignes += ["1 MARR", f"2 DATE {personnes[mari - 1][4] + 24}", f"2 PLAC {rnd.choice(LIEUX)}",
                   f"2 SOUR @S{1 + f % 20}@", f"3 PAGE Mariages, acte n° {f % 150}", "3 _TYPE originale"]
    for s in range(1, 21):
        lignes += [f"0 @S{s}@ SOUR", f"1 TITL Registres fictifs de la commune {s}"]
    lignes.append("0 TRLR")
    return "\n".join(lignes) + "\n"


def journal_synthetique(chemin: Path, mo: float, graine: int = 447) -> int:
    """Journal des transactions fictif : intention/envoyee/terminee par transaction, objets volumineux."""
    rnd = random.Random(graine)
    cible = mo * 1024 * 1024
    n, taille = 0, 0
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with chemin.open("w", encoding="utf-8") as fh:  # écriture directe (ajouter_jsonl fait un fsync par ligne)
        while taille < cible:
            n += 1
            tid = f"{n:016x}"
            items = [{"type": "update", "_class": "Note", "handle": f"h{n}-{k}",
                      "old": {"_class": "Note", "handle": f"h{n}-{k}", "text": {"string": "x" * rnd.randint(500, 3000)}},
                      "new": {"_class": "Note", "handle": f"h{n}-{k}", "text": {"string": "y" * rnd.randint(500, 3000)}}}
                     for k in range(10)]
            date = "2026-12-01T00:00:00+00:00"
            for e in ({"id": tid, "type": "transaction", "message": f"Transaction fictive {n}",
                       "resume": [f"fictif {n}"], "etat": "intention", "items": items, "date": date},
                      {"id": tid, "etat": "envoyee", "items": items, "date": date},
                      {"id": tid, "etat": "terminee", "etapes": {"miroir_git": "ok"}, "date": date}):
                ligne = json.dumps(e, ensure_ascii=False) + "\n"
                fh.write(ligne)
                taille += len(ligne.encode("utf-8"))
    return n


def chrono(fn, *a, **kw):
    debut = time.perf_counter()
    r = fn(*a, **kw)
    return time.perf_counter() - debut, r


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--personnes", type=int, default=2100)
    p.add_argument("--journal-mo", type=float, default=86.0)
    p.add_argument("--repetitions", type=int, default=3)
    p.add_argument("--json", action="store_true", help="résultat en JSON")
    p.add_argument("--profil", action="store_true", help="profil cProfile d'un arbre_proposer supplémentaire")
    args = p.parse_args()
    tree = read_gedcom(gedcom_synthetique(args.personnes))[0]
    mesures: dict[str, list[float]] = {}
    with tempfile.TemporaryDirectory() as tmp, FakeGrampsWeb() as fake:
        for objs in tree_to_gramps(tree).objects.values():
            for o in objs.values():
                fake.put(o)
        cfg = Config(data_dir=Path(tmp) / "donnees", cache_path=Path(tmp) / "cache.sqlite", backend="gramps",
                     gramps_url=URL, gramps_user="sosa", gramps_password="secret",
                     gramps_prive_vivants="propose", notes_dir=None)
        a = server.App(cfg, sleeper=lambda s: None)
        server.set_app(a)
        b = a.backend
        n_tx = journal_synthetique(b.log_path, args.journal_mo)
        t0, _ = chrono(server.arbre_info)
        objets = b.db.count()
        for r in range(args.repetitions):
            mesures.setdefault("transactions_journal", []).append(chrono(b.transactions, 1_000_000)[0])
            mesures.setdefault("rafraichissement_sans_changement", []).append(chrono(b.snapshot, True)[0])
            i = 2 + 2 * r
            ops = [{"op": "modifier_personne", "id": f"I{i}", "noms": [{"prenoms": f"Prénom{r}", "nom": "BANC"}]}]
            t, prop = chrono(server.arbre_proposer, ops, f"Banc {r}", "Banc de mesure (#447).", None)
            if "jeton" not in prop:
                raise SystemExit(f"arbre_proposer : {prop}")
            mesures.setdefault("arbre_proposer", []).append(t)
            t, res = chrono(server.arbre_appliquer, prop["jeton"])
            if "erreur" in res:
                raise SystemExit(f"arbre_appliquer : {res}")
            mesures.setdefault("arbre_appliquer", []).append(t)
            dep = server.propositions_deposer(
                [{"op": "modifier_personne", "id": f"I{i + 1}", "noms": [{"prenoms": f"Autre{r}", "nom": "BANC"}]}],
                f"Banc file {r}", "Banc de mesure (#447).")
            if "id" not in dep:
                raise SystemExit(f"propositions_deposer : {dep}")
            pid = dep["id"]
            t, rep = chrono(server.propositions_reprendre, pid)
            if "erreur" in rep:
                raise SystemExit(f"propositions_reprendre : {rep}")
            mesures.setdefault("propositions_reprendre", []).append(t)
        if args.profil:
            import cProfile
            import pstats
            ops = [{"op": "modifier_personne", "id": "I1", "noms": [{"prenoms": "Profil", "nom": "BANC"}]}]
            prof = cProfile.Profile()
            prof.runcall(server.arbre_proposer, ops, "Profil", "Banc de mesure (#447).", None)
            pstats.Stats(prof, stream=sys.stderr).sort_stats("cumulative").print_stats(35)
        server.set_app(None)
    res = {"personnes": args.personnes, "objets_gramps": objets, "transactions_journal": n_tx,
           "journal_mo": args.journal_mo, "chargement_initial_s": round(t0, 2),
           "medianes_s": {k: round(statistics.median(v), 3) for k, v in mesures.items()}}
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(f"{args.personnes} personnes, {sum(objets.values())} objets Gramps {objets}")
        print(f"journal : {n_tx} transactions, {args.journal_mo} Mo ; chargement initial {t0:.2f} s")
        for k, v in res["medianes_s"].items():
            print(f"  {k:36s} {v:8.3f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
