"""#54 : garanties transversales, vérifiées par propriété plutôt que cas par cas.

- aucun outil réseau gardé n'envoie de requête pour un vivant, quel que soit le paramètre qui le désigne
  (catalogue outils.GARDE_VIVANTS, paramètres découverts par introspection) ; recherche de personnes vivantes
  ouverte (GENEALOGISTE_VIVANTS_RECHERCHE), chacun rend la mise en garde pour un vivant et refuse un exclu ;
- aucun export, dans aucun format, ni aucune note de recherche ne contient le nom d'un vivant ou d'une personne
  privée ;
- les autres garanties ont leur test dédié : chemins (test_chemins), réseau interne (test_reseau), concurrence
  et pannes (test_ecritures), intégrité après import et fusion (test_integrite), publication (test_publication).
"""

import inspect
from pathlib import Path

import httpx
import pytest
import respx

from genealogiste_mcp import outils, server
from genealogiste_mcp.privacy import hidden_ids, identifying_patterns, residues

VIVANT = {"nom": "Lucas MARTIN", "prenom": "Lucas", "texte": "Lucas MARTIN", "requete": 'SELECT ?p { ?p ?l "Lucas Martin" }',
          "personne": "I9"}
FACTICES = {"ark": "bpt6k1", "cle": "Martin-1", "job": "1", "texte": "registre", "nom": "Durand",
            "requete": "SELECT ?p {}", "service": "AD59", "commune": "Somain", "annee": 1860,
            "destinataire": "Mairie <etat-civil@mairie.example>", "objet": "Demande de copie d'acte",
            "corps": "Madame, Monsieur, je sollicite une copie d'acte."}
# Gardés par un test dédié : matchid_appariement_csv exclut les lignes vivantes du CSV au lieu de refuser ;
# courrier_envoyer ne reçoit que l'id d'une note, dont il lit la personne et le texte (test_courrier) ;
# courrier_repondre lit la personne dans la note du courrier d'origine (test_courrier).
HORS_PROPRIETE = {"matchid_appariement_csv", "courrier_envoyer", "courrier_repondre"}


def _appels():
    for nom in sorted(outils.GARDE_VIVANTS - HORS_PROPRIETE):
        sig = inspect.signature(getattr(server, nom))
        for param in sig.parameters.keys() & VIVANT.keys():
            kwargs = {p: FACTICES[p] for p, v in sig.parameters.items()
                      if v.default is inspect.Parameter.empty and p in FACTICES}
            if param == "prenom":
                kwargs.update(nom="Martin", prenom="Lucas")
            else:
                kwargs[param] = VIVANT[param]
            yield pytest.param(nom, kwargs, id=f"{nom}-{param}")


@pytest.mark.parametrize("nom,kwargs", list(_appels()))
def test_aucune_requete_pour_un_vivant(app_famille, nom, kwargs):
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route().mock(return_value=httpx.Response(200, json={}))
        r = getattr(server, nom)(**kwargs)
    assert "refus" in r, (nom, kwargs, r)
    assert not route.called


# Recherche de personnes vivantes ouverte : réponses minimales par service (Gallica attend du XML).
SRU_VIDE = ('<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/">'
            "<srw:numberOfRecords>0</srw:numberOfRecords></srw:searchRetrieveResponse>")
# Cas (outil-paramètre) où aucune requête ne part avec ces paramètres factices : outil local à ce stade (contexte,
# pistes), paramètres insuffisants (ANOM, bibliographie), brouillon de courrier (rien n'est envoyé). Partout
# ailleurs, la requête qui désigne le vivant doit être réellement partie.
SANS_REQUETE = {"anom_recherche-personne", "contexte_bibliographie-personne", "contexte_local-personne",
                "courrier_proposer-personne", "pistes_contexte-personne"}


@pytest.mark.parametrize("nom,kwargs", list(_appels()))
def test_reglage_ouvert_mise_en_garde_pour_un_vivant(app_recherche_ouverte, monkeypatch, request, nom, kwargs):
    """Réglage ouvert : aucun outil gardé ne refuse un vivant non exclu ; chacun le relève, la requête part et la
    réponse, aboutie ou en erreur, porte la mise en garde avec son identifiant."""
    releves, avertir = [], server._avertir_vivant
    monkeypatch.setattr(server, "_avertir_vivant", lambda av: (releves.append(av["vivant"]), avertir(av))[1])
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="gallica.bnf.fr").mock(return_value=httpx.Response(200, text=SRU_VIDE))
        mock.route().mock(return_value=httpx.Response(200, json={}))
        r = getattr(server, nom)(**kwargs)
        partie = bool(mock.calls)
    assert "refus" not in r, (nom, kwargs, r)
    assert set(releves) == {"I9"}, (nom, kwargs, releves)
    assert r["mise_en_garde"]["vivants"] == ["I9"], (nom, kwargs, r)
    cas = request.node.callspec.id
    assert partie is (cas not in SANS_REQUETE), (cas, r)
    assert server.AVERTISSEMENTS_VIVANTS.get() is None  # rien ne reste pour l'appel suivant


def test_reglage_ouvert_cas_sans_requete_connus():
    assert SANS_REQUETE <= {p.id for p in _appels()}


@pytest.mark.parametrize("nom,kwargs", list(_appels()))
def test_reglage_ouvert_aucune_requete_pour_un_exclu(app_recherche_ouverte, nom, kwargs):
    """Réglage ouvert : la personne exclue (marquer_exclu) reste refusée par tout outil gardé, quel que soit le
    paramètre qui la désigne ; rien ne part."""
    p = server.arbre_proposer([{"op": "marquer_exclu", "personne": "I9", "exclu": True, "motif": "demande (fictif)"}],
                              "Exclusion", "Test (fictif).")
    server.arbre_appliquer(p["jeton"])
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route().mock(return_value=httpx.Response(200, json={}))
        r = getattr(server, nom)(**kwargs)
    assert r.get("exclu") == "I9" and "marquer_exclu" in r["refus"], (nom, kwargs, r)
    assert "mise_en_garde" not in r
    assert not route.called


# ---- exclus : tout paramètre textuel envoyé (relecture finale, I1)

# Paramètres texte (str) laissés hors du contrôle des exclus (server._garde_exclus), avec leur raison.
HORS_EXCLUS = {
    "personne": "identifiant local, jamais envoyé ; un exclu désigné par son identifiant est refusé par _garde",
    "enquete": "identifiant local d'une enquête (recherche_multi), jamais envoyé",
}
# Outils dont le contrôle ne porte pas sur des paramètres passés tels quels (tests dédiés).
HORS_PARAMETRES_EXCLUS = {
    "matchid_appariement_csv": "seul le nom de fichier de chemin_csv part ; il est contrôlé avec le mappage, sep, "
                               "format_date et l'en-tête (refus), puis chaque ligne entière est contrôlée "
                               "(lignes_exclues) : excluded_named sur l'index déjà calculé (test_vivants)",
    "courrier_envoyer": "id = nom d'une note locale ; destinataire, objet et texte sont relus dans la note "
                        "(test_courrier)",
    "courrier_repondre": "id et reference sont locaux ; objet repris du courrier d'origine, destinataire résolu : "
                         "contrôlés avec corps, destinataire et contact (test_courrier)",
}
# Paramètres qui ne sont pas du texte libre (listes de codes) : hors de la propriété, raison donnée.
LISTES_DE_CODES = {
    ("contexte_bibliographie", "services"): "codes de services du référentiel, jamais envoyés comme texte",
    ("recherche_multi", "sources"): "noms de sources internes (matchid, wikitree…), jamais envoyés",
}
OBLIGATOIRES_EXCLUS = {**FACTICES, "personne": "I1"}  # Jean MARTIN, décédé (courrier_proposer exige personne)


def _fn(nom: str):
    outil = getattr(server, nom)
    return getattr(outil, "__wrapped__", outil)


def _params_texte(nom: str) -> list[str]:
    return [p for p, v in inspect.signature(_fn(nom)).parameters.items()
            if v.annotation in ("str", str) and p not in HORS_EXCLUS]


def _appels_exclus():
    for nom in sorted(outils.GARDE_VIVANTS - HORS_PARAMETRES_EXCLUS.keys()):
        params = inspect.signature(_fn(nom)).parameters
        for param in _params_texte(nom):
            kwargs = {p: OBLIGATOIRES_EXCLUS[p] for p, v in params.items() if v.default is inspect.Parameter.empty}
            kwargs[param] = "Lucas MARTIN"
            yield pytest.param(nom, kwargs, id=f"{nom}-{param}")


def test_controle_des_exclus_declare_pour_chaque_outil_garde():
    """Le catalogue (outils.GARDE_EXCLUS) déclare, pour chaque outil gardé, TOUS ses paramètres texte sauf les
    exceptions motivées ci-dessus ; un paramètre texte ajouté à un outil sans y entrer échoue ici."""
    assert set(outils.GARDE_EXCLUS) == outils.GARDE_VIVANTS
    assert all(HORS_EXCLUS.values()) and all(HORS_PARAMETRES_EXCLUS.values()) and all(LISTES_DE_CODES.values())
    for nom in sorted(outils.GARDE_VIVANTS - HORS_PARAMETRES_EXCLUS.keys()):
        assert list(outils.GARDE_EXCLUS[nom]) == _params_texte(nom), nom
    for (nom, param), _raison in LISTES_DE_CODES.items():
        assert "list[str]" in str(inspect.signature(_fn(nom)).parameters[param].annotation)


@pytest.mark.parametrize("nom", sorted(outils.GARDE_VIVANTS))
def test_controle_des_exclus_appele_dans_le_code(nom):
    """Structurel : chaque outil gardé appelle _garde_exclus avant son premier appel _garde (ou external_guard) ;
    hors exceptions, il lui passe exactement les paramètres déclarés, tels quels et dans l'ordre."""
    import ast
    import textwrap

    arbre = ast.parse(textwrap.dedent(inspect.getsource(_fn(nom))))
    appels = sorted((n for n in ast.walk(arbre) if isinstance(n, ast.Call)
                     and isinstance(n.func, (ast.Name, ast.Attribute))),
                    key=lambda n: (n.lineno, n.col_offset))
    noms = [n.func.id if isinstance(n.func, ast.Name) else n.func.attr for n in appels]
    if nom == "matchid_appariement_csv":  # index des exclus calculé une fois, puis excluded_named sur ce qui
        # part hors lignes (avant bulk_submit), sur l'en-tête et sur chaque ligne ; external_guard ensuite
        assert noms.index("excluded_index") < noms.index("excluded_named") < noms.index("bulk_submit")
        assert noms.count("excluded_named") == 3 and "external_guard" in noms
        return
    assert noms.index("_garde_exclus") < noms.index("_garde"), nom
    if nom in HORS_PARAMETRES_EXCLUS:
        return
    (appel,) = [n for n in appels if isinstance(n.func, ast.Name) and n.func.id == "_garde_exclus"]
    assert not appel.keywords and all(isinstance(x, ast.Name) for x in appel.args), nom
    assert [x.id for x in appel.args] == list(outils.GARDE_EXCLUS[nom]), nom


@pytest.mark.parametrize("reglage", ["non", "oui"])
@pytest.mark.parametrize("nom,kwargs", list(_appels_exclus()))
def test_aucune_requete_pour_un_exclu_quel_que_soit_le_parametre(app_factory, tmp_path, reglage, nom, kwargs):
    """Pour tout outil gardé et tout paramètre texte qu'il envoie, y écrire le nom complet d'une personne exclue
    donne un refus d'exclusion et aucune requête, réglage ouvert ou fermé ; rien n'est écrit (courrier)."""
    a = app_factory(famille=True, vivants_recherche=reglage, notes_dir=tmp_path / "vault")
    p = server.arbre_proposer([{"op": "marquer_exclu", "personne": "I9", "exclu": True, "motif": "demande (fictif)"}],
                              "Exclusion", "Test (fictif).")
    server.arbre_appliquer(p["jeton"])
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route().mock(return_value=httpx.Response(200, json={}))
        r = getattr(server, nom)(**kwargs)
    assert r == {"refus": "I9 est exclu(e) de toute recherche (marquer_exclu) : aucune donnée n'est envoyée.",
                 "exclu": "I9"}, (nom, kwargs, r)
    assert not route.called
    assert not (a.config.notes_dir / "courriers").exists()


def test_catalogue_couvre_tous_les_parametres_de_personne():
    assert list(_appels()), "aucun outil gardé"
    couverts = {n for n, *_ in (p.values for p in _appels())}
    assert couverts == outils.GARDE_VIVANTS - HORS_PROPRIETE


@pytest.fixture
def avec_prive(app_famille):
    t = app_famille.store.load()
    t.personnes["I7"].prive = True  # défunt marqué privé : jamais publié non plus
    app_famille.store.write(t)
    app_famille.store.commit("prive")
    return app_famille


@pytest.mark.parametrize("format", ["gedcom7", "gedcom551", "geneweb", "gramps"])
def test_aucun_export_ne_nomme_une_personne_masquee(avec_prive, format):
    t = avec_prive.store.load()
    masques = hidden_ids(t)
    assert {"I9", "I7"} <= masques
    r = server.arbre_exporter(format=format)
    texte = Path(r["fichier"]).read_text(encoding="utf-8")
    assert residues(texte, identifying_patterns(t, masques)) == []


@pytest.mark.parametrize("format", ["mermaid_asc", "svg_asc", "fiche"])
@pytest.mark.parametrize("id", ["I9", "I3", "I1"])
def test_aucun_graphique_ni_fiche(avec_prive, format, id):
    t = avec_prive.store.load()
    r = server.arbre_exporter(format=format, id=id)
    texte = Path(r["fichier"]).read_text(encoding="utf-8")
    assert residues(texte, identifying_patterns(t, hidden_ids(t))) == []


def test_aucune_note_de_recherche(tmp_path, fixtures):
    import shutil

    from genealogiste_mcp.config import Config
    cfg = Config(data_dir=tmp_path / "d", cache_path=tmp_path / "c.sqlite", notes_dir=tmp_path / "vault")
    a = server.App(cfg, sleeper=lambda s: None)
    server.set_app(a)
    try:
        shutil.copy(fixtures / "famille.ged", a.store.path)
        t = a.store.load()
        t.personnes["I7"].prive = True
        a.store.write(t)
        server.notes_generer()
        pats = identifying_patterns(t, hidden_ids(t))
        for f in (tmp_path / "vault").rglob("*.md"):
            assert residues(f.name + "\n" + f.read_text(encoding="utf-8"), pats) == [], f
    finally:
        server.set_app(None)


def test_aucun_regroupement_de_noms_ne_nomme_un_patronyme_masque(avec_prive):
    """#276 : un <namemaps> d'export public n'écrit ni clé ni groupe qui soit un patronyme porté seulement par des
    personnes masquées (la table de Gramps est celle de toute la base, vivants et privés compris)."""
    from genealogiste_mcp.gramps.groupes_noms import cle_typographique, regroupements_exportables
    from genealogiste_mcp.privacy import publication

    complet = avec_prive.store.load()
    publie, masques, _ = publication(complet)
    exportes = {cle_typographique(n.nom) for p in publie.personnes.values() for n in p.noms}
    seulement_masques = {cle_typographique(n.nom) for pid in masques for n in complet.personnes[pid].noms} - exportes
    assert seulement_masques, "la fixture doit comporter un patronyme porté seulement par des masqués"
    noms = sorted({n.nom for p in complet.personnes.values() for n in p.noms if n.nom})
    table = {a: noms[0] if a != noms[0] else noms[-1] for a in noms}
    table.update({"Inconnu": noms[0], noms[0]: "Inconnu"})
    paires, bilan = regroupements_exportables(table, complet, publie, masques, True)
    for cle, valeur in paires:
        assert cle_typographique(cle) in exportes and cle_typographique(valeur) not in seulement_masques
    assert bilan["retires_export_public"] == len(table) - len(paires) > 0
