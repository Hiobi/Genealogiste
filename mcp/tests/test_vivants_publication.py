"""Publication sans vivant, réglages de recherche et de contact ouverts (GENEALOGISTE_VIVANTS_RECHERCHE=oui,
GENEALOGISTE_VIVANTS_CONTACT=oui) : exports publics de tous les formats, billets, notes générées. La garde des
recherches est levée par le réglage ; la projection de publication (`privacy.publication`) n'en dépend pas, et ces
tests le prouvent sur un arbre piégé, après une recherche réellement partie sur le vivant. Données fictives."""

from __future__ import annotations

import gzip
import json
import re
import tarfile
from pathlib import Path

import httpx
import pytest
import respx
from gramps_fake import URL, FakeGrampsWeb
from test_gramps_backend import seed

from genealogiste_mcp import server, vivants_reglages
from genealogiste_mcp.config import Config
from genealogiste_mcp.models import ChildLink, Citation, Event, Family, Media, Name, Person, Place, Source

VIVANT = "I9"      # Lucas MARTIN, né le 14 juillet 1990 à Tulle, exclu de toute recherche dans certains tests
VIVANTE = "I10"    # Chloé ROUSSEL, aucune date : présumée vivante par prudence
DEFUNT = "I8"      # Henri MARTIN (1950-2015), père de Lucas, publié
MATCHID_VIDE = {"response": {"total": 0, "persons": []}}

# Rien de ceci ne doit sortir : prénoms, patronyme propre, naissance (date et lieu), coordonnées, pièces.
INTERDITS = ["Lucas", "Chloé", "Chloe", "ROUSSEL", "14 JUL 1990", "1990-07-14", "14 juillet 1990", "Tulle",
             "rue des Acacias", "courriel.example", "05 55 00 00 00", "portrait-lucas",
             "Acte de naissance de Lucas"]
ANNEE_NAISSANCE = re.compile(r"(?<![0-9a-f-])1990(?![0-9a-f-])")  # hors identifiants et horodatages
MARQUEURS_EXCLU = ["_EXCLU", "Genealogiste-Exclu", "Sosa-Exclu", "exclu"]


def _pieger(tree, exclus: tuple[str, ...] = ()):
    """famille.ged, plus une branche descendante jusqu'à deux vivants : Pierre MARTIN (I3) > Henri (I8, décédé) et
    Chloé ROUSSEL (I10, vivante) > Lucas (I9, vivant). Le nom du vivant est aussi écrit chez un défunt."""
    tree.sources["S9"] = Source(id="S9", titre="Acte de naissance de Lucas MARTIN, Tulle")
    tree.medias["O9"] = Media(id="O9", fichier="portrait-lucas.jpg", format="image/jpeg", titre="Lucas à Tulle")
    lucas = tree.personnes[VIVANT]
    lucas.evenements = [
        Event("BIRT", date="14 JUL 1990", lieu=Place(nom="Tulle, Corrèze, France"),
              citations=[Citation(source="S9", page="acte n° 7", texte="Lucas MARTIN, né le 14 juillet 1990")]),
        Event("RESI", valeur="12 rue des Acacias, Tulle", note="lucas@courriel.example ; 05 55 00 00 00")]
    lucas.notes = ["Joint au 05 55 00 00 00, 12 rue des Acacias à Tulle (lucas@courriel.example)."]
    lucas.medias = ["O9"]
    lucas.famc = ["F9"]
    tree.personnes[VIVANTE] = Person(VIVANTE, noms=[Name(prenoms="Chloé", nom="ROUSSEL")], sexe="F", fams=["F9"])
    tree.personnes[DEFUNT] = Person(
        DEFUNT, noms=[Name(prenoms="Henri", nom="MARTIN")], sexe="M", famc=["F8"], fams=["F9"],
        evenements=[Event("BIRT", date="1950"),
                    Event("DEAT", date="3 MAR 2015", note="Déclaré par son fils Lucas MARTIN et par Chloé ROUSSEL.")])
    tree.familles["F8"] = Family("F8", epoux="I3", enfants=[ChildLink(DEFUNT)])
    tree.personnes["I3"].fams.append("F8")
    tree.familles["F9"] = Family("F9", epoux=DEFUNT, epouse=VIVANTE, enfants=[ChildLink(VIVANT)],
                                 evenements=[Event("MARR", date="1988", lieu=Place(nom="Brive, Corrèze, France"))])
    for pid in exclus:
        tree.personnes[pid].exclu = True
    return tree


def _recherche_partie() -> None:
    """Le réglage ouvert a servi : la recherche sur le vivant est partie, avec sa mise en garde et sa trace."""
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route().mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
        r = server.matchid_recherche(personne=VIVANT, nom="MARTIN", prenom="Lucas", ne_vers="1990")
        assert route.called
    assert r["mise_en_garde"] == {"texte": vivants_reglages.MISE_EN_GARDE_RECHERCHE, "vivants": [VIVANT]}
    assert server.journal_lister(source="matchid")[-1]["vivants"] == [VIVANT]


@pytest.fixture
def app_tout_ouvert(app_factory, tmp_path):
    """Recherche et contact de vivants ouverts, arbre piégé, vault de notes, recherche déjà partie sur le vivant."""
    a = app_factory(famille=True, vivants_recherche="oui", vivants_contact="oui", notes_dir=tmp_path / "vault")
    assert vivants_reglages.etat(a.config) == {
        "recherche": "oui", "contact": "oui", "recherche_effective": True,
        "mises_en_garde": [vivants_reglages.MISE_EN_GARDE_RECHERCHE, vivants_reglages.MISE_EN_GARDE_CONTACT]}
    a.store.write(_pieger(a.store.load()))
    a.store.commit("arbre piégé (fictif)")
    _recherche_partie()
    return a


def _contenu(fichier: str) -> str:
    """Texte du fichier exporté ; .gpkg : XML du paquet et noms de ses membres."""
    chemin = Path(fichier)
    if chemin.suffix != ".gpkg":
        return chemin.read_text(encoding="utf-8")
    with tarfile.open(chemin, "r:gz") as tar:
        membres = tar.getnames()
        xml = gzip.decompress(tar.extractfile("data.gramps").read()).decode("utf-8")
    return "\n".join([*membres, xml])


def _sans_vivant(texte: str, ou: str) -> None:
    for s in INTERDITS:
        assert s.lower() not in texte.lower(), (ou, s)
    assert not ANNEE_NAISSANCE.search(texte), (ou, "1990")


EXPORTS = [("gedcom7", ""), ("gedcom551", ""), ("geneweb", ""), ("gramps", ""), ("gpkg", ""),
           ("mermaid_desc", "I3"), ("svg_desc", "I3"), ("mermaid_asc", VIVANT), ("svg_asc", VIVANT),
           ("fiche", VIVANT), ("fiche", DEFUNT)]


@pytest.mark.parametrize("fmt,racine", EXPORTS)
def test_export_public_sans_vivant(app_tout_ouvert, fmt, racine):
    """Export public (masquer_vivants=True, défaut) : ni nom, ni prénom, ni naissance, ni coordonnée, ni pièce d'un
    vivant, dans le fichier comme dans la réponse de l'outil ; le défunt de la même branche reste publié."""
    r = server.arbre_exporter(format=fmt, id=racine)
    assert "erreur" not in r, r
    assert r["vivants_masques"] == 2 and "mise_en_garde" not in r  # aucun envoi : rien à signaler
    texte = _contenu(r["fichier"])
    _sans_vivant(texte, fmt)
    _sans_vivant(json.dumps({k: v for k, v in r.items() if k != "fichier"}, ensure_ascii=False, default=str), fmt)
    if racine != VIVANT:
        assert "Henri" in texte, fmt  # la branche est bien dans l'export : le test ne passe pas à vide
    if fmt not in ("mermaid_asc", "svg_asc", "fiche"):
        assert "Vivant" in texte, fmt


@pytest.mark.parametrize("fmt", ["gedcom7", "gramps"])
def test_export_prive_contient_le_vivant(app_tout_ouvert, fmt):
    """Contre-épreuve : l'export complet (masquer_vivants=False), qui reste sur le poste, porte bien les données
    piégées ; leur absence de l'export public vient donc de la projection."""
    r = server.arbre_exporter(format=fmt, masquer_vivants=False)
    texte = _contenu(r["fichier"])
    for s in ("Lucas", "ROUSSEL", "rue des Acacias", "Tulle"):
        assert s in texte, (fmt, s)
    assert ANNEE_NAISSANCE.search(texte)


@pytest.mark.parametrize("fmt", ["gedcom7", "gedcom551", "geneweb", "gramps", "gpkg"])
def test_export_public_sans_marqueur_exclu(app_factory, tmp_path, fmt):
    """Vivant exclu (I9) et défunte exclue (I2, publiée) : ni _EXCLU ni Genealogiste-Exclu dans un export public,
    réglages ouverts ; le vivant exclu reste masqué comme les autres."""
    a = app_factory(famille=True, vivants_recherche="oui", vivants_contact="oui")
    a.store.write(_pieger(a.store.load(), exclus=(VIVANT, "I2")))
    a.store.commit("arbre piégé, exclus (fictif)")
    r = server.arbre_exporter(format=fmt)
    assert "erreur" not in r, r
    texte = _contenu(r["fichier"])
    for marque in MARQUEURS_EXCLU:
        assert marque.lower() not in texte.lower(), (fmt, marque)
    _sans_vivant(texte, fmt)
    assert "DUPONT" in texte  # la défunte exclue est publiée, sans son marqueur
    if fmt in ("gedcom7", "gramps"):  # contre-épreuve : le marqueur est bien dans l'arbre de travail
        complet = _contenu(server.arbre_exporter(format=fmt, masquer_vivants=False)["fichier"])
        assert complet.count("_EXCLU Y" if fmt == "gedcom7" else "Genealogiste-Exclu") == 2


def test_recherche_d_un_exclu_refusee_export_inchange(app_factory):
    """Réglages ouverts : l'exclu reste refusé par la garde, et son exclusion ne change rien à l'export public."""
    a = app_factory(famille=True, vivants_recherche="oui", vivants_contact="oui")
    a.store.write(_pieger(a.store.load(), exclus=(VIVANT,)))
    a.store.commit("arbre piégé, exclu (fictif)")
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route().mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
        r = server.matchid_recherche(personne=VIVANT, nom="MARTIN", prenom="Lucas")
        assert "exclu" in r["refus"] and r["exclu"] == VIVANT and not route.called
    _sans_vivant(_contenu(server.arbre_exporter(format="gedcom7")["fichier"]), "gedcom7")


# ---------------------------------------------------------------- billets (mode gramps, faux Gramps Web)

def _billet(texte: str, **kw) -> dict:
    return {"op": "ajouter_billet", "ref": "b", "titre": "Les Martin de Rochefort", "auteur": "Équipe fictive",
            "texte": texte, **kw}


def _billets(tmp_path, tree, **reglages) -> dict:
    """Mêmes propositions de billets sur un faux Gramps Web neuf, avec les réglages donnés."""
    with FakeGrampsWeb() as fake:
        seed(fake, tree)
        cfg = Config(data_dir=tmp_path / "donnees", cache_path=tmp_path / "cache.sqlite", backend="gramps",
                     gramps_url=URL, gramps_user="sosa", gramps_password="secret", gramps_ttl=0, **reglages)
        server.set_app(server.App(cfg, sleeper=lambda s: None))
        try:
            public = server.arbre_proposer([_billet("Lucas MARTIN, mon cousin.", prive=False)], "Billet", "Essai.")
            lien = server.arbre_proposer([_billet("Voir la fiche I9.", prive=False)], "Billet", "Essai.")
            prive = server.arbre_proposer([_billet("Lucas MARTIN, mon cousin.")], "Billet", "Essai.")
            defunt = server.arbre_proposer([_billet("Jean MARTIN, tonnelier à Rochefort.", prive=False)], "Billet",
                                           "Essai.")
            return {"public": public, "lien": lien, "prive": prive["avertissements"],
                    "defunt": "erreur" not in defunt, "ecritures": len(fake.transactions)}
        finally:
            server.set_app(None)


def test_billet_refuse_vivant(tmp_path, tree):
    """Billet public qui nomme ou désigne un vivant : même refus, mot pour mot, réglages ouverts ou fermés ; le
    billet privé garde son avertissement ; rien n'est écrit."""
    ferme = _billets(tmp_path / "ferme", tree)
    ouvert = _billets(tmp_path / "ouvert", tree, vivants_recherche="oui", vivants_contact="oui")
    assert ouvert == ferme
    assert "erreur" in ouvert["public"] and "I9" in ouvert["public"]["erreur"]
    assert "présumé(e) vivant" in ouvert["public"]["erreur"]
    assert "erreur" in ouvert["lien"] and "I9" in ouvert["lien"]["erreur"]
    assert any("I9" in w for w in ouvert["prive"])
    assert ouvert["defunt"] and ouvert["ecritures"] == 0
    assert "mise_en_garde" not in ouvert["public"] and "mise_en_garde" not in ouvert["lien"]


# ---------------------------------------------------------------- notes générées

def _vault(a) -> dict[str, str]:
    racine = a.config.notes_dir
    return {str(p.relative_to(racine)): p.read_text(encoding="utf-8") for p in racine.rglob("*.md")}


def test_notes_masquer_respecte(app_tout_ouvert):
    """GENEALOGISTE_NOTES_VIVANTS=masquer (défaut) : fiches des vivants masquées, réglages ouverts et recherche
    partie ; ni ces fiches, ni celles des proches, des familles et des patronymes, ni l'index des personnes ne
    portent nom, naissance, coordonnée ou trace de la recherche. Hors de ce contrat (docs/notes.md), inchangé : la
    fiche d'une source garde son titre, même s'il nomme un vivant (coffre : espace privé, jamais publié)."""
    a = app_tout_ouvert
    assert a.config.notes_vivants == "masquer"
    r = server.notes_generer()
    assert "erreur" not in r, r
    notes = _vault(a)
    for pid in (VIVANT, VIVANTE):
        fiche = notes[f"personnes/{pid} - personne vivante.md"]
        assert "vivant: true" in fiche and "fiche masquée" in fiche and "| Naissance |" not in fiche
    assert [n for n in notes if n.startswith(f"personnes/{DEFUNT} - ")] and len(notes) > 5
    assert any(n.startswith("patronymes/MARTIN") for n in notes) and not any("ROUSSEL" in n for n in notes)
    for nom, texte in notes.items():
        if nom.startswith(("personnes/", "familles/", "patronymes/")):
            _sans_vivant(nom + "\n" + texte, nom)
    _sans_vivant("\n".join(x for x in notes["index.md"].splitlines() if not x.startswith("- [[S")), "index.md")
    lue = server.notes_lire(VIVANT)
    _sans_vivant(json.dumps(lue, ensure_ascii=False), "notes_lire")
    assert "erreur" in server.notes_ajouter(VIVANT, "piste", "piste")


def test_notes_complet_reste_un_choix_distinct(app_factory, tmp_path):
    """Les réglages de recherche n'ouvrent pas les notes : `complet` vient du seul GENEALOGISTE_NOTES_VIVANTS."""
    a = app_factory(famille=True, vivants_recherche="oui", vivants_contact="oui", notes_vivants="complet",
                    notes_dir=tmp_path / "vault")
    a.store.write(_pieger(a.store.load()))
    a.store.commit("arbre piégé (fictif)")
    server.notes_generer()
    assert any("Lucas" in nom for nom in _vault(a))

