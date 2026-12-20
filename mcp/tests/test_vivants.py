"""#34 : présomption de vie prudente (intervalles de dates, décès réfutés) ;
#35 : aucune donnée sur un vivant ne part vers un service externe, quel que soit l'outil ou l'argument."""

from datetime import date

import httpx
import pytest
import respx

from genealogiste_mcp import privacy, server, vivants_reglages
from genealogiste_mcp.models import Assertion, ChildLink, Event, Family, Name, Person, Tree
from genealogiste_mcp.privacy import external_guard, is_living

AUJOURDHUI = date(2026, 11, 5)


def _arbre(*evenements: Event, vivant: str = "") -> tuple[Tree, Person]:
    t = Tree()
    p = Person("I1", noms=[Name(prenoms="Lucas", nom="MARTIN")], evenements=list(evenements), vivant=vivant)
    t.personnes["I1"] = p
    return t, p


def _refute(e: Event) -> Event:
    e.statut_manuel = Assertion(statut="refute", justification="homonyme")
    return e


# ---------------------------------------------------------------- #34 intervalles

@pytest.mark.parametrize("naissance,vivant", [
    ("BEF 1970", True),             # borne haute 1969 : naissance récente possible
    ("AFT 1900", True),             # jusqu'à 2000
    ("BET 1900 AND 1930", True),    # borne haute 1930 : 96 ans
    ("BET 1880 AND 1920", False),   # borne haute 1920 : 106 ans
    ("ABT 1925", True),             # 1925 ± 2 : 1927
    ("ABT 1920", False),            # 1922 : 104 ans
    ("1927", True),
    ("1926", False),
    ("BEF 1900", False),
])
def test_intervalle_de_naissance(naissance, vivant):
    t, p = _arbre(Event("BIRT", date=naissance))
    assert is_living(t, p, AUJOURDHUI)["vivant"] is vivant


def test_deces_refute_ignore():
    t, p = _arbre(Event("BIRT", date="2000"), _refute(Event("DEAT", date="2001")))
    r = is_living(t, p, AUJOURDHUI)
    assert r["vivant"] is True
    assert any("réfuté" in c for c in r["contradictions"])


def test_deces_non_refute_suffit():
    t, p = _arbre(Event("BIRT", date="2000"), Event("DEAT", date="2001"))
    assert is_living(t, p, AUJOURDHUI)["vivant"] is False


def test_naissance_refutee_ignoree():
    t, p = _arbre(_refute(Event("BIRT", date="1800")), Event("OCCU", date="1990"))
    assert is_living(t, p, AUJOURDHUI)["vivant"] is True


def test_vivant_force_avec_deces_signale():
    t, p = _arbre(Event("DEAT", date="1950"), vivant="Y")
    r = is_living(t, p, AUJOURDHUI)
    assert r["vivant"] is True and r["contradictions"]


@pytest.mark.parametrize("mariage,vivant", [("1935", False), ("1945", True), ("BEF 1960", True)])
def test_borne_par_le_mariage(mariage, vivant):
    t, p = _arbre()
    p.fams = ["F1"]
    t.familles["F1"] = Family("F1", epoux="I1", evenements=[Event("MARR", date=mariage)])
    assert is_living(t, p, AUJOURDHUI)["vivant"] is vivant


def test_borne_par_un_parent_prudente():
    t, p = _arbre()
    pere = Person("I2", noms=[Name(prenoms="Jean", nom="MARTIN")], evenements=[Event("BIRT", date="1890")])
    t.personnes["I2"] = pere
    t.familles["F1"] = Family("F1", epoux="I2", enfants=[ChildLink("I1")])
    pere.fams, p.famc = ["F1"], ["F1"]
    # enfant né au plus tard en 1940 : présumé vivant
    assert is_living(t, p, AUJOURDHUI)["vivant"] is True


# ---------------------------------------------------------------- #35 politique (unité)

def test_garde_identifiant_inconnu(tree):
    assert "refus" in external_guard(tree, personne="I404")


def test_garde_nom_d_un_vivant(tree):
    assert external_guard(tree, nom="Martin", prenom="Lucas")["vivant"] == "I9"
    assert external_guard(tree, texte="Lucas MARTIN, cultivateur")["vivant"] == "I9"


def test_garde_laisse_passer(tree):
    assert external_guard(tree, nom="Martin") is None                      # nom seul
    assert external_guard(tree, nom="Martin", prenom="Pierre") is None     # défunts
    assert external_guard(tree, nom="Martin", prenom="Lucas", ne_vers="1820") is None  # homonyme ancien
    assert external_guard(tree, personne="I1", nom="Martin", prenom="Jean") is None


def test_garde_identifiant_defunt_mais_nom_d_un_vivant(tree):
    assert "refus" in external_guard(tree, personne="I1", nom="Martin", prenom="Lucas")


# ---------------------------------------------------------------- #35 outils (aucun appel réseau)

@pytest.fixture
def reseau():
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route().mock(return_value=httpx.Response(200, json={}))
        yield route


@pytest.mark.parametrize("appel", [
    lambda: server.matchid_recherche(nom="Martin", prenom="Lucas"),
    lambda: server.matchid_recherche(texte="Lucas Martin"),
    lambda: server.matchid_recherche(nom="Zzyzx", personne="I404"),
    lambda: server.matchid_recherche(nom="Martin", personne="I9"),
    lambda: server.wikitree_recherche(nom="Martin", prenom="Lucas"),
    lambda: server.gallica_recherche(texte="Lucas MARTIN"),
    lambda: server.gallica_recherche_document("bpt6k1", "Lucas Martin"),
    lambda: server.wikidata_personne(nom="Martin", prenom="Lucas"),
    lambda: server.wikidata_sparql('SELECT ?p WHERE { ?p rdfs:label "Lucas Martin"@fr }'),
    lambda: server.recherche_multi(nom="Martin", prenom="Lucas"),
])
def test_outils_refusent_sans_appel(app_famille, reseau, appel):
    r = appel()
    assert "refus" in r
    assert not reseau.called


def test_outil_homonyme_ancien_autorise(app_famille, reseau):
    reseau.mock(return_value=httpx.Response(200, json={"response": {"total": 0, "persons": []}}))
    r = server.matchid_recherche(nom="Martin", prenom="Lucas", ne_vers="1820")
    assert "refus" not in r and reseau.called


# ---------------------------------------------------------------- #35 appariement CSV ligne par ligne

COLONNES = {"lastName": "Nom", "firstName": "Prenom", "birthDate": "Naissance"}


def test_csv_lignes_vivantes_retirees(app_famille, reseau, tmp_path):
    f = tmp_path / "lot.csv"
    f.write_text("Nom;Prenom;Naissance\nMARTIN;Lucas;1990\nMARTIN;Jean;1820\n", encoding="utf-8")
    reseau.mock(return_value=httpx.Response(200, json={"id": "j1", "msg": "started"}))
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";")
    assert r["job"] == "j1" and r["lignes_exclues"] == [2]
    corps = reseau.calls[0].request.content
    assert b"Jean" in corps and b"Lucas" not in corps


def test_csv_tout_vivant_rien_envoye(app_famille, reseau, tmp_path):
    f = tmp_path / "lot.csv"
    f.write_text("Nom,Prenom,Naissance\nMARTIN,Lucas,1990\n", encoding="utf-8")
    r = server.matchid_appariement_csv(str(f), COLONNES)
    assert "refus" in r and r["lignes_exclues"] == [2]
    assert not reseau.called


def test_csv_colonne_absente(app_famille, reseau, tmp_path):
    f = tmp_path / "lot.csv"
    f.write_text("Nom,Prenom\nMARTIN,Jean\n", encoding="utf-8")
    r = server.matchid_appariement_csv(str(f), COLONNES)
    assert "erreur" in r and not reseau.called


# ---------------------------------------------------------------- marqueur d'exclusion

def test_excluded_ids(app_famille):
    assert privacy.excluded_ids(app_famille.tree()) == set()
    p = server.arbre_proposer([{"op": "marquer_exclu", "personne": "I4", "exclu": True, "motif": "demande (fictif)"},
                               {"op": "marquer_exclu", "personne": "I9", "exclu": True, "motif": "demande (fictif)"}],
                              "Exclusion", "Test (fictif).")
    server.arbre_appliquer(p["jeton"])
    assert privacy.excluded_ids(app_famille.tree()) == {"I4", "I9"}  # défunt ou vivant : le marqueur seul compte


# ---------------------------------------------------------------- garde levée par réglage (recherche de vivants)

VIVANT_ID = "I9"  # Lucas MARTIN, né en 1990
REFUS_VIVANT_PAR_ID = ("I9 est présumé(e) vivant(e) (naissance au plus tard 1990 (BIRT 1990) ; seuil 100 ans) : aucune "
                       "donnée n'est envoyée à un service externe (RGPD). Marquer _VIVANT N si la personne est "
                       "décédée.")
REFUS_VIVANT_PAR_NOM = ("La recherche désigne une personne présumée vivante de l'arbre (I9) : aucune donnée n'est "
                        "envoyée à un service externe (RGPD). Pour un homonyme décédé, préciser ne_vers ou "
                        "l'identifiant de la personne recherchée (personne).")
MATCHID_VIDE = {"response": {"total": 0, "persons": []}}
SRU_VIDE = ('<srw:searchRetrieveResponse xmlns:srw="http://www.loc.gov/zing/srw/">'
            "<srw:numberOfRecords>0</srw:numberOfRecords></srw:searchRetrieveResponse>")


def _refus_exclu(pid: str) -> dict:
    return {"refus": f"{pid} est exclu(e) de toute recherche (marquer_exclu) : aucune donnée n'est envoyée.",
            "exclu": pid}


def _exclure(*ids: str) -> None:
    p = server.arbre_proposer([{"op": "marquer_exclu", "personne": i, "exclu": True, "motif": "demande (fictif)"}
                               for i in ids], "Exclusion", "Test (fictif).")
    server.arbre_appliquer(p["jeton"])


def test_ferme_refus_inchange(app_famille, reseau):
    """Réglage fermé (défaut) : refus identiques à l'octet près, aucune mise en garde, aucun appel."""
    assert server.matchid_recherche(personne=VIVANT_ID, nom="Martin") == {"refus": REFUS_VIVANT_PAR_ID}
    assert server.matchid_recherche(nom="Martin", prenom="Lucas") == {"refus": REFUS_VIVANT_PAR_NOM,
                                                                      "vivant": VIVANT_ID}
    assert not reseau.called
    assert server.journal_lister() == []


def test_ouvert_vivant_par_id_part(app_recherche_ouverte, reseau):
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    r = server.matchid_recherche(personne=VIVANT_ID, nom="MARTIN", prenom="Lucas", ne_vers="1990")
    assert "refus" not in r
    assert r["mise_en_garde"] == {"texte": vivants_reglages.MISE_EN_GARDE_RECHERCHE, "vivants": [VIVANT_ID]}
    envoye = reseau.calls[0].request.url.params
    assert envoye["birthDate"] == "1990"  # date de naissance envoyée, rien de retiré
    assert (envoye["lastName"], envoye["firstName"]) == ("MARTIN", "Lucas")


def test_ouvert_vivant_par_nom_seul_part(app_recherche_ouverte, reseau):
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    r = server.matchid_recherche(nom="Martin", prenom="Lucas")  # sans personne=
    assert "refus" not in r and reseau.called
    assert r["mise_en_garde"]["vivants"] == [VIVANT_ID]


def test_ouvert_id_inconnu_refuse(app_recherche_ouverte, reseau):
    r = server.matchid_recherche(nom="Zzyzx", personne="I404")
    assert r["refus"].startswith("Identifiant inconnu dans l'arbre : I404.")
    assert "mise_en_garde" not in r and not reseau.called


@pytest.mark.parametrize("exclu", ["I9", "I2"])  # exclu vivant, exclu décédé
def test_ouvert_exclu_par_id_refuse(app_recherche_ouverte, reseau, exclu):
    _exclure(exclu)
    r = server.matchid_recherche(personne=exclu, nom="Zzyzx")
    assert r == _refus_exclu(exclu)
    assert not reseau.called


def test_ouvert_exclu_par_nom_dans_texte_refuse(app_recherche_ouverte, reseau):
    _exclure("I2")
    r = server.wikidata_sparql(requete='SELECT ?p WHERE { ?p rdfs:label "Marie DUPONT"@fr }')
    assert r == _refus_exclu("I2")
    assert not reseau.called


def test_ferme_exclu_decede_refuse(app_famille, reseau):
    """Réglage fermé : un exclu décédé est refusé aussi, par identifiant comme par nom."""
    _exclure("I2")
    assert server.matchid_recherche(personne="I2", nom="Dupont", prenom="Marie") == _refus_exclu("I2")
    assert server.matchid_recherche(nom="Dupont", prenom="Marie") == _refus_exclu("I2")
    assert not reseau.called


def test_double_garde_une_seule_mise_en_garde(app_recherche_ouverte, reseau):
    """gallica_recherche garde le texte puis le lieu : le même vivant relevé deux fois n'apparaît qu'une fois."""
    reseau.mock(return_value=httpx.Response(200, text=SRU_VIDE))
    r = server.gallica_recherche(texte="Lucas Martin", lieu="Rochefort, chez Lucas Martin")
    assert "refus" not in r and "erreur" not in r and reseau.called
    assert r["mise_en_garde"]["vivants"] == [VIVANT_ID]


def test_pas_d_etat_residuel(app_recherche_ouverte, reseau):
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    assert "mise_en_garde" in server.matchid_recherche(personne=VIVANT_ID, nom="Martin", prenom="Lucas")
    assert privacy.AVERTISSEMENTS_VIVANTS.get() is None  # relevé rendu en fin d'appel
    r = server.matchid_recherche(personne="I1", nom="Martin", prenom="Jean")  # décédé
    assert "refus" not in r and "mise_en_garde" not in r
    avec, sans = server.journal_lister(source="matchid")
    assert avec["vivants"] == [VIVANT_ID] and "vivants" not in sans


def test_journal_marque_vivants(app_recherche_ouverte, reseau):
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    server.matchid_recherche(personne=VIVANT_ID, nom="MARTIN", prenom="Lucas", ne_vers="1990")
    (e,) = server.journal_lister()
    assert e["vivants"] == [VIVANT_ID] and e["personne"] == VIVANT_ID
    assert e["parametres"] == {"lastName": "MARTIN", "firstName": "Lucas", "birthDate": "1990", "size": 20,
                               "page": 1, "fuzzy": "true"}  # paramètres complets, tels qu'envoyés


def test_csv_matchid_ouvert(app_recherche_ouverte, reseau, tmp_path):
    _exclure("I3")  # Pierre MARTIN, décédé
    f = tmp_path / "lot.csv"
    f.write_text("Nom;Prenom;Naissance\nMARTIN;Lucas;1990\nMARTIN;Pierre;1846\nDUPONT;Marie;1824\n", encoding="utf-8")
    reseau.mock(return_value=httpx.Response(200, json={"id": "j1", "msg": "started"}))
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";")
    assert r["job"] == "j1" and r["lignes_exclues"] == [3]
    assert "marquer_exclu" in r["note"]
    assert r["mise_en_garde"]["vivants"] == [VIVANT_ID]
    corps = reseau.calls[0].request.content
    assert b"Lucas" in corps and b"Marie" in corps and b"Pierre" not in corps
    assert server.journal_lister(source="matchid")[-1]["vivants"] == [VIVANT_ID]


def test_csv_matchid_ferme_exclu_retire(app_famille, reseau, tmp_path):
    """Réglage fermé : la ligne d'un vivant reste retirée, celle d'un exclu décédé l'est aussi."""
    _exclure("I3")
    f = tmp_path / "lot.csv"
    f.write_text("Nom;Prenom;Naissance\nMARTIN;Lucas;1990\nMARTIN;Pierre;1846\nDUPONT;Marie;1824\n", encoding="utf-8")
    reseau.mock(return_value=httpx.Response(200, json={"id": "j1", "msg": "started"}))
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";")
    assert r["lignes_exclues"] == [2, 3] and "mise_en_garde" not in r
    corps = reseau.calls[0].request.content
    assert b"Marie" in corps and b"Lucas" not in corps and b"Pierre" not in corps


@pytest.mark.parametrize("reglage", ["non", "oui"])
def test_courrier_service_sujet_vivant(app_factory, tmp_path, reglage):
    """Courrier à un service au sujet d'un vivant : refusé réglage fermé, accepté avec mise en garde sinon. Le
    service est une fiche du répertoire (contact de vivants fermé : une adresse libre serait refusée, test_courrier)."""
    a = app_factory(famille=True, vivants_recherche=reglage, notes_dir=tmp_path / "vault")
    _fiche_mairie()
    r = server.courrier_proposer(personne=VIVANT_ID, destinataire="Mairie <etat-civil@mairie.example>",
                                 objet="Demande de copie d'acte",
                                 corps="Madame, Monsieur, je sollicite l'acte de naissance de Lucas MARTIN.")
    if reglage == "non":
        assert r == {"refus": REFUS_VIVANT_PAR_ID}
        assert not (a.config.notes_dir / "courriers").exists()
    else:
        assert "refus" not in r and "erreur" not in r and r["id"]
        assert r["mise_en_garde"] == {"texte": vivants_reglages.MISE_EN_GARDE_RECHERCHE, "vivants": [VIVANT_ID]}


def test_ouvert_sans_surveillance_reste_ferme(app_factory, reseau):
    """`oui` avec écriture interdite n'ouvre rien (vivants_reglages.recherche_ouverte) : refus du réglage fermé,
    complété de la phrase qui nomme `oui+autonome`."""
    app_factory(famille=True, vivants_recherche="oui", ecriture="interdite")
    assert server.matchid_recherche(personne=VIVANT_ID, nom="Martin") == {
        "refus": f"{REFUS_VIVANT_PAR_ID} {SANS_EFFET_ECRITURE_INTERDITE}"}
    assert not reseau.called


# ---------------------------------------------------------------- mode sans surveillance (écriture interdite)

SANS_EFFET_ECRITURE_INTERDITE = ("Recherche de vivants sans effet avec GENEALOGISTE_ECRITURE=interdite ; "
                                 "GENEALOGISTE_VIVANTS_RECHERCHE=oui+autonome pour l'autoriser sans surveillance.")


@pytest.fixture
def app_recherche_ouverte_ecriture_interdite(app_factory):
    return app_factory(famille=True, vivants_recherche="oui", ecriture="interdite")


@pytest.fixture
def app_autonome_ecriture_interdite(app_factory):
    return app_factory(famille=True, vivants_recherche="oui+autonome", ecriture="interdite")


def test_ecriture_interdite_referme_la_recherche(app_recherche_ouverte_ecriture_interdite, reseau):
    """`oui` sans surveillance : refus par identifiant comme par nom, complété ; rien ne part, rien au journal."""
    r = server.matchid_recherche(personne=VIVANT_ID, nom="MARTIN", prenom="Lucas")
    assert r == {"refus": f"{REFUS_VIVANT_PAR_ID} {SANS_EFFET_ECRITURE_INTERDITE}"}
    assert "oui+autonome" in r["refus"]
    assert server.matchid_recherche(nom="Martin", prenom="Lucas") == {
        "refus": f"{REFUS_VIVANT_PAR_NOM} {SANS_EFFET_ECRITURE_INTERDITE}", "vivant": VIVANT_ID}
    assert not reseau.called
    assert server.journal_lister() == []


def test_ecriture_interdite_ne_complete_que_le_refus_d_un_vivant(app_factory, reseau):
    """Identifiant inconnu, personne exclue : refus inchangés, la phrase n'y a pas sa place."""
    a = app_factory(famille=True, vivants_recherche="oui", ecriture="interdite")
    inconnu = server.matchid_recherche(personne="I404", nom="Zzyzx")
    assert "Identifiant inconnu" in inconnu["refus"] and "oui+autonome" not in inconnu["refus"]
    t = a.store.load()  # arbre_appliquer est refusé en écriture interdite : exclusion posée dans le dépôt
    t.personnes[VIVANT_ID].exclu = True
    a.store.write(t)
    a.store.commit("exclusion (fixture)")
    assert server.matchid_recherche(personne=VIVANT_ID, nom="Martin") == _refus_exclu(VIVANT_ID)
    assert server.matchid_recherche(nom="Martin", prenom="Lucas") == _refus_exclu(VIVANT_ID)
    assert not reseau.called


def test_non_avec_ecriture_interdite_refus_inchange(app_factory, reseau):
    """Réglage `non` avec écriture interdite : refus du réglage fermé, à l'octet près."""
    app_factory(famille=True, vivants_recherche="non", ecriture="interdite")
    assert server.matchid_recherche(personne=VIVANT_ID, nom="Martin") == {"refus": REFUS_VIVANT_PAR_ID}
    assert not reseau.called


def test_oui_autonome_reste_ouvert(app_autonome_ecriture_interdite, reseau):
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    r = server.matchid_recherche(personne=VIVANT_ID, nom="MARTIN", prenom="Lucas")
    assert "refus" not in r and reseau.called
    assert r["mise_en_garde"]["vivants"] == [VIVANT_ID]


def test_ouvert_par_le_protocole_mcp(app_recherche_ouverte, reseau):
    """Appel par le protocole (fonction exécutée dans un fil de travail) : le relevé posé par l'enveloppe est
    celui que voient la garde et le journal ; rien ne reste pour l'appel suivant."""
    import asyncio
    import json

    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))

    async def scenario():
        vivant = await server.mcp.call_tool("matchid_recherche", {"nom": "Martin", "prenom": "Lucas"})
        defunt = await server.mcp.call_tool("matchid_recherche", {"nom": "Martin", "prenom": "Jean",
                                                                 "personne": "I1"})
        return [json.loads(r.content[0].text) for r in (vivant, defunt)]

    vivant, defunt = asyncio.run(scenario())
    assert vivant["mise_en_garde"]["vivants"] == [VIVANT_ID] and "mise_en_garde" not in defunt
    avec, sans = server.journal_lister(source="matchid")
    assert avec["vivants"] == [VIVANT_ID] and "vivants" not in sans


def test_garde_hors_appel_d_outil_ne_releve_rien(app_recherche_ouverte):
    """_garde appelée hors de l'enveloppe d'un outil (variable non posée) : pas de refus, pas d'erreur."""
    assert server._garde(personne=VIVANT_ID) is None
    assert server.AVERTISSEMENTS_VIVANTS is privacy.AVERTISSEMENTS_VIVANTS
    assert privacy.AVERTISSEMENTS_VIVANTS.get() is None


# ---------------------------------------------------------------- garde levée : politique (unité, fonction pure)

def _ouvert(tree, **kw):
    vus: list[dict] = []
    return external_guard(tree, recherche=True, avertir=vus.append, **kw), vus


def test_garde_ouverte_avertit_sans_refuser(tree):
    assert _ouvert(tree, personne="I9") == (None, [{"vivant": "I9"}])
    assert _ouvert(tree, texte="Lucas MARTIN, cultivateur") == (None, [{"vivant": "I9"}])
    assert _ouvert(tree, personne="I1", nom="Martin", prenom="Lucas") == (None, [{"vivant": "I9"}])
    assert _ouvert(tree, personne="I1", nom="Martin", prenom="Jean") == (None, [])  # défunt : rien à signaler
    assert external_guard(tree, personne="I9", recherche=True) is None  # avertir facultatif


def test_garde_exclu_jamais_dispense_par_la_cible(tree):
    """I1 et I4 s'appellent Jean MARTIN : la requête sur I1 (décédé, non exclu) qui porte ce nom désigne aussi
    l'exclu I4 ; refusée, réglage ouvert ou fermé, sauf naissance demandée incompatible avec celle de l'exclu."""
    tree.personnes["I4"].exclu = True
    for recherche in (False, True):
        r = external_guard(tree, personne="I1", nom="Martin", prenom="Jean", recherche=recherche)
        assert r == _refus_exclu("I4")
        assert external_guard(tree, personne="I1", nom="Martin", prenom="Jean", ne_vers="1790",
                              recherche=recherche) is None


def test_garde_exclu_vivant_refuse_sans_avertir(tree):
    tree.personnes["I9"].exclu = True
    assert _ouvert(tree, personne="I9") == (_refus_exclu("I9"), [])
    assert _ouvert(tree, nom="Martin", prenom="Lucas") == (_refus_exclu("I9"), [])


# ---------------------------------------------------------------- relecture de la tâche 4 (tour 1)

TIERS_ID = "I20"  # Paul DURAND, vivant, ajouté par _avec_tiers_vivant
DEST = "Mairie <etat-civil@mairie.example>"


def _fiche_mairie() -> None:
    """Inscrit la mairie de DEST au répertoire : son adresse devient le contact vérifié d'une fiche de service."""
    r = server.repertoire_enregistrer("Mairie", contact="État civil", adresse="etat-civil@mairie.example",
                                      source="https://mairie.example/contact")
    assert r["cree"] is True, r


def _tiers(tree: Tree) -> Tree:
    tree.personnes[TIERS_ID] = Person(TIERS_ID, noms=[Name(prenoms="Paul", nom="DURAND")],
                                      evenements=[Event("BIRT", date="1985")])
    return tree


def _avec_tiers_vivant(a) -> None:
    a.store.write(_tiers(a.store.load()))
    a.store.commit("tiers vivant (fictif)")


def test_ouvert_tiers_vivant_a_cote_d_une_cible_vivante(app_recherche_ouverte, reseau):
    """Le nom de la cible ne dispense que d'elle-même : le tiers vivant nommé à côté est relevé aussi."""
    _avec_tiers_vivant(app_recherche_ouverte)
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    r = server.matchid_recherche(personne=VIVANT_ID, texte="Lucas Martin et Paul Durand")
    assert r["mise_en_garde"]["vivants"] == [VIVANT_ID, TIERS_ID]
    assert server.journal_lister(source="matchid")[-1]["vivants"] == [VIVANT_ID, TIERS_ID]


def test_ouvert_tiers_vivant_a_cote_d_une_cible_decedee(app_recherche_ouverte, reseau):
    _avec_tiers_vivant(app_recherche_ouverte)
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    r = server.matchid_recherche(personne="I1", texte="Jean Martin et Paul Durand")
    assert r["mise_en_garde"]["vivants"] == [TIERS_ID]
    assert server.journal_lister(source="matchid")[-1]["vivants"] == [TIERS_ID]


def test_ouvert_courrier_tiers_vivant_dans_le_corps(app_factory, tmp_path):
    a = app_factory(famille=True, vivants_recherche="oui", notes_dir=tmp_path / "vault")
    _avec_tiers_vivant(a)
    _fiche_mairie()  # contact de vivants fermé : le destinataire doit être une fiche du répertoire
    r = server.courrier_proposer(personne="I1", destinataire=DEST, objet="Acte de décès de Jean MARTIN",
                                 corps="Madame, Monsieur, je sollicite l'acte de décès de Jean MARTIN, à la "
                                       "demande de Paul DURAND.")
    assert "refus" not in r and r["id"]
    assert r["mise_en_garde"]["vivants"] == [TIERS_ID]


def test_garde_ouverte_tiers_meme_patronyme(tree):
    """Cible décédée Jean MARTIN, tiers vivant Lucas MARTIN nommé à côté : même patronyme, signalé quand même."""
    assert _ouvert(tree, personne="I1", texte="Jean Martin, père de Lucas Martin") == (None, [{"vivant": "I9"}])
    assert _ouvert(_tiers(tree), personne="I9", texte="Lucas Martin et Paul Durand") == (
        None, [{"vivant": "I9"}, {"vivant": TIERS_ID}])  # la cible vivante n'est signalée qu'une fois


def test_garde_fermee_trou_connu_tiers_vivant_a_cote_de_la_cible_decedee(tree):
    """Fige un TROU CONNU du réglage fermé, pas une garantie voulue : la cible décédée désignée par `personne=`
    dispense de tout contrôle dès que son nom figure dans la requête, et le tiers vivant nommé à côté d'elle part
    sans refus. Gardé tel quel pour la seule contrainte « réglage fermé identique à l'existant » ; point ouvert,
    consigné dans docs/securite.md (« Limites connues de la garde (réglage fermé) »). Réglage ouvert : le tiers est
    signalé (test_garde_ouverte_tiers_meme_patronyme)."""
    assert external_guard(_tiers(tree), personne="I1", texte="Jean Martin et Paul Durand") is None


# ---------------------------------------------------------------- ne_vers et texte libre (relecture, tâche 6)

def test_garde_ne_vers_ne_dispense_pas_d_un_exclu_nomme_dans_le_texte(tree):
    """`ne_vers` décrit la personne des champs nom / prenom : il ne dispense pas d'un exclu nommé dans le texte
    libre, réglage ouvert ou fermé, avec ou sans cible."""
    _tiers(tree).personnes[TIERS_ID].exclu = True
    for recherche in (False, True):
        for cible in ("I1", ""):
            vus: list[dict] = []
            r = external_guard(tree, personne=cible, ne_vers="1820", texte="Jean Martin et Paul Durand",
                               recherche=recherche, avertir=vus.append)
            assert (r, vus) == (_refus_exclu(TIERS_ID), [])
        # nom et prénom répartis entre un champ et le texte : la correspondance s'appuie sur le texte, pas de dispense
        assert external_guard(tree, nom="Durand", ne_vers="1820", texte="Paul",
                              recherche=recherche) == _refus_exclu(TIERS_ID)
        # homonyme ancien demandé par les champs seuls : dispense conservée
        assert external_guard(tree, nom="Durand", prenom="Paul", ne_vers="1820", recherche=recherche) is None
        # … mais plus si le texte nomme aussi l'exclu
        assert external_guard(tree, nom="Durand", prenom="Paul", ne_vers="1820", texte="Paul Durand, notaire",
                              recherche=recherche) == _refus_exclu(TIERS_ID)


def test_garde_ouverte_ne_vers_ne_dispense_pas_d_un_vivant_nomme_dans_le_texte(tree):
    """Réglage ouvert : le tiers vivant nommé dans le texte est signalé même si `ne_vers` est incompatible avec sa
    naissance ; l'homonyme ancien demandé par nom / prenom seuls ne l'est pas."""
    _tiers(tree)
    assert _ouvert(tree, personne="I1", ne_vers="1820", texte="Jean Martin et Paul Durand") == (
        None, [{"vivant": TIERS_ID}])
    assert _ouvert(tree, ne_vers="1820", texte="Paul Durand") == (None, [{"vivant": TIERS_ID}])
    assert _ouvert(tree, nom="Durand", ne_vers="1820", texte="Paul") == (None, [{"vivant": TIERS_ID}])
    assert _ouvert(tree, nom="Durand", prenom="Paul", ne_vers="1820") == (None, [])
    assert _ouvert(tree, nom="Durand", prenom="Paul", ne_vers="1985") == (None, [{"vivant": TIERS_ID}])


def test_garde_fermee_trou_connu_ne_vers_dispense_d_un_vivant_nomme_dans_le_texte(tree):
    """Fige un second TROU CONNU du réglage fermé, pas une garantie voulue : avec `ne_vers`, un vivant nommé dans le
    texte libre dont la naissance est incompatible avec cette date n'est pas refusé. Comportement d'origine, gardé
    pour la contrainte « réglage fermé identique à l'existant » ; point ouvert consigné dans docs/securite.md."""
    assert external_guard(_tiers(tree), ne_vers="1820", texte="Paul Durand") is None
    assert external_guard(tree, ne_vers="1985", texte="Paul Durand")["vivant"] == TIERS_ID


def test_ouvert_ne_vers_tiers_dans_le_texte_par_l_outil(app_recherche_ouverte, reseau):
    """Par l'outil : tiers vivant signalé (mise en garde, journal) malgré `ne_vers` ; tiers exclu refusé, rien
    n'est envoyé."""
    _avec_tiers_vivant(app_recherche_ouverte)
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    r = server.matchid_recherche(personne="I1", ne_vers="1820", texte="Jean Martin et Paul Durand")
    assert r["mise_en_garde"]["vivants"] == [TIERS_ID]
    assert server.journal_lister(source="matchid")[-1]["vivants"] == [TIERS_ID]
    envois = reseau.call_count
    _exclure(TIERS_ID)
    assert server.matchid_recherche(personne="I1", ne_vers="1820",
                                    texte="Jean Martin et Paul Durand") == _refus_exclu(TIERS_ID)
    assert reseau.call_count == envois


def test_ferme_ne_vers_exclu_dans_le_texte_refuse_par_l_outil(app_famille, reseau):
    _avec_tiers_vivant(app_famille)
    _exclure(TIERS_ID)
    assert server.matchid_recherche(personne="I1", ne_vers="1820",
                                    texte="Jean Martin et Paul Durand") == _refus_exclu(TIERS_ID)
    assert not reseau.called


def test_garde_exclu_refuse_avant_tout_signalement(tree):
    """Cible vivante, texte qui nomme un exclu : refus sans qu'avertir ait été appelé."""
    tree.personnes["I2"].exclu = True
    assert _ouvert(tree, personne="I9", texte="Lucas Martin et Marie Dupont") == (_refus_exclu("I2"), [])


def test_garde_index_exclus_fourni(tree):
    tree.personnes["I2"].exclu = True
    index = privacy.excluded_index(tree)
    assert [x["id"] for x in index] == ["I2"]
    assert external_guard(tree, nom="Dupont", prenom="Marie", index_exclus=index) == _refus_exclu("I2")
    assert external_guard(tree, nom="Dupont", prenom="Marie", index_exclus=[]) is None  # l'index fourni fait foi


def test_ouvert_erreur_apres_envoi_porte_la_mise_en_garde(app_recherche_ouverte, reseau):
    """La requête est partie puis le service a échoué : erreur ET mise en garde (décision de relecture)."""
    reseau.mock(return_value=httpx.Response(500, text="boom"))
    r = server.matchid_recherche(personne=VIVANT_ID, nom="Martin", prenom="Lucas")
    assert "erreur" in r and reseau.called
    assert r["mise_en_garde"]["vivants"] == [VIVANT_ID]
    assert server.journal_lister(statut="erreur")[-1]["vivants"] == [VIVANT_ID]


@pytest.mark.parametrize("reglage", ["non", "oui"])
def test_courrier_exclu_nomme_dans_le_corps_refuse(app_factory, tmp_path, reglage):
    a = app_factory(famille=True, vivants_recherche=reglage, notes_dir=tmp_path / "vault")
    _exclure("I2")
    r = server.courrier_proposer(personne="I1", destinataire=DEST, objet="Acte de décès de Jean MARTIN",
                                 corps="Madame, Monsieur, je sollicite l'acte de décès de Jean MARTIN, époux de "
                                       "Marie DUPONT.")
    assert r == _refus_exclu("I2")
    assert not (a.config.notes_dir / "courriers").exists()


@pytest.mark.parametrize("reglage,qui", [
    ("oui", "personnes exclues de toute recherche (marquer_exclu)"),
    ("non", "personnes exclues de toute recherche (marquer_exclu) ou présumées vivantes de l'arbre")])
def test_csv_tout_exclu_refus_exact(app_factory, reseau, tmp_path, reglage, qui):
    app_factory(famille=True, vivants_recherche=reglage)
    _exclure("I3")
    f = tmp_path / "lot.csv"
    f.write_text("Nom,Prenom,Naissance\nMARTIN,Pierre,1846\n", encoding="utf-8")
    r = server.matchid_appariement_csv(str(f), COLONNES)
    assert r == {"refus": f"Aucune ligne envoyable : toutes désignent des {qui} ou sont vides.",
                 "lignes_exclues": [2]}
    assert not reseau.called


def test_csv_tout_vivant_refus_inchange(app_famille, reseau, tmp_path):
    f = tmp_path / "lot.csv"
    f.write_text("Nom,Prenom,Naissance\nMARTIN,Lucas,1990\n", encoding="utf-8")
    assert server.matchid_appariement_csv(str(f), COLONNES)["refus"] == (
        "Aucune ligne envoyable : toutes désignent des personnes présumées vivantes ou sont vides.")


# ---- exclus : tout ce que l'appariement CSV envoie (résiduel de la relecture finale)
# Le nom du fichier, le mappage des colonnes, l'en-tête et chaque ligne entière (toutes colonnes) quittent la
# machine : une personne exclue n'y figure jamais, quel que soit le réglage.

ENTETE4 = "Nom;Prenom;Naissance;Note\n"
LIGNE_SAINE = "DUPONT;Marie;1824;\n"


def _lot(tmp_path, contenu: str, nom: str = "lot.csv"):
    f = tmp_path / nom
    f.write_text(contenu, encoding="utf-8")
    return f


@pytest.mark.parametrize("reglage", ["non", "oui"])
def test_csv_exclu_dans_le_nom_du_fichier_refuse(app_factory, reseau, tmp_path, reglage):
    app_factory(famille=True, vivants_recherche=reglage)
    _exclure("I3")  # Pierre MARTIN, décédé
    f = _lot(tmp_path, ENTETE4 + LIGNE_SAINE, nom="pierre-martin.csv")
    assert server.matchid_appariement_csv(str(f), COLONNES, sep=";") == _refus_exclu("I3")
    assert not reseau.called


@pytest.mark.parametrize("colonnes,entete", [
    ({**COLONNES, "birthCity": "Pierre MARTIN"}, "Nom;Prenom;Naissance;Pierre MARTIN\n"),  # valeur du mappage
    ({**COLONNES, "Pierre MARTIN": "Note"}, ENTETE4),                                        # clé du mappage
    ({**COLONNES, "birthCity": "Pierre", "deathCity": "MARTIN"}, "Nom;Prenom;Naissance;Pierre;MARTIN\n"),
    (COLONNES, "Nom;Prenom;Naissance;Pierre MARTIN\n"),              # en-tête d'une colonne hors mappage
    (COLONNES, "Nom;Prenom;Naissance;Pierre;MARTIN\n"),              # réparti entre deux en-têtes
], ids=["valeur", "cle", "valeurs-reparties", "entete", "entete-reparti"])
def test_csv_exclu_dans_le_mappage_ou_l_entete_refuse(app_famille, reseau, tmp_path, colonnes, entete):
    _exclure("I3")
    f = _lot(tmp_path, entete + "DUPONT;Marie;1824;;\n")
    assert server.matchid_appariement_csv(str(f), colonnes, sep=";") == _refus_exclu("I3")
    assert not reseau.called


def test_csv_exclu_dans_un_parametre_textuel_refuse(app_famille, reseau, tmp_path):
    _exclure("I3")
    f = _lot(tmp_path, ENTETE4 + LIGNE_SAINE)
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";", format_date="Pierre MARTIN")
    assert r == _refus_exclu("I3") and not reseau.called
    # réparti entre le nom du fichier et un paramètre : la réunion de ce qui part est contrôlée
    g = _lot(tmp_path, ENTETE4 + LIGNE_SAINE, nom="martin.csv")
    r = server.matchid_appariement_csv(str(g), COLONNES, sep=";", format_date="Pierre")
    assert r == _refus_exclu("I3") and not reseau.called


@pytest.mark.parametrize("reglage", ["non", "oui"])
def test_csv_exclu_dans_une_autre_colonne_ligne_retiree(app_factory, reseau, tmp_path, reglage):
    """La ligne entière est contrôlée, toutes colonnes confondues : colonne hors mappage, nom et prénom répartis
    entre deux colonnes, colonne en trop (au-delà de l'en-tête)."""
    app_factory(famille=True, vivants_recherche=reglage)
    _exclure("I3")
    f = _lot(tmp_path, ENTETE4
             + "DUPONT;Marie;1824;fille de Pierre MARTIN\n"   # 2 : colonne hors mappage
             + "MARTIN;Jean;1820;frère de Pierre\n"           # 3 : nom dans une colonne, prénom dans une autre
             + "DUPONT;Marie;1824;;voir Pierre MARTIN\n"      # 4 : colonne en trop
             + "DUPONT;Marie;1824;épouse de Jean\n")          # 5 : saine
    reseau.mock(return_value=httpx.Response(200, json={"id": "j1", "msg": "started"}))
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";")
    assert r["job"] == "j1" and r["lignes_exclues"] == [2, 3, 4]
    assert "marquer_exclu" in r["note"]
    corps = reseau.calls[0].request.content
    assert b"Pierre" not in corps and "épouse de Jean".encode() in corps


def test_csv_exclu_dans_une_autre_colonne_tout_retire(app_famille, reseau, tmp_path):
    _exclure("I3")
    f = _lot(tmp_path, ENTETE4 + "DUPONT;Marie;1824;fille de Pierre MARTIN\n")
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";")
    assert r == {"refus": "Aucune ligne envoyable : toutes désignent des personnes exclues de toute recherche "
                          "(marquer_exclu) ou présumées vivantes de l'arbre ou sont vides.", "lignes_exclues": [2]}
    assert not reseau.called


def test_csv_sans_exclu_rien_ne_change(app_famille, reseau, tmp_path, monkeypatch):
    """Aucun marqueur d'exclusion : mêmes fichier, mappage et lignes, tout part ; le contrôle des exclus reçoit
    chaque fois l'index vide déjà calculé (retour immédiat de privacy.excluded_named : ni arbre relu, ni texte
    découpé)."""
    vrai, index_recus = privacy.excluded_named, []

    def espion(tree, *textes, index_exclus=None):
        index_recus.append(index_exclus)
        return vrai(tree, *textes, index_exclus=index_exclus)

    monkeypatch.setattr(privacy, "excluded_named", espion)
    f = _lot(tmp_path, "Nom;Prenom;Naissance;Pierre MARTIN\n"
             + "DUPONT;Marie;1824;fille de Pierre MARTIN\nMARTIN;Jean;1820;frère de Pierre\n",
             nom="pierre-martin.csv")
    reseau.mock(return_value=httpx.Response(200, json={"id": "j1", "msg": "started"}))
    r = server.matchid_appariement_csv(str(f), {**COLONNES, "birthCity": "Pierre MARTIN"}, sep=";",
                                       format_date="Pierre MARTIN")
    assert r == {"job": "j1", "statut": "started", "suite": "Appeler matchid_appariement_statut(job)."}
    requete = reseau.calls[0].request.content
    assert b'filename="pierre-martin.csv"' in requete and requete.count(b"Pierre MARTIN") >= 3
    assert index_recus and all(i == [] for i in index_recus)


# ---- repli d'encodage (relecture des résiduels, I1) : un fichier UTF-8 portant un octet Latin-1 isolé est relu
# en cp1252 d'un bloc ; le nom accentué d'un exclu y devient « HÃ©lÃ¨ne », mais repart en UTF-8 valide.

ACCENT_ID = "I21"  # Hélène LEFÈVRE, décédée, ajoutée par _avec_exclue_accentuee


def _avec_exclue_accentuee(a, exclue: bool = True) -> None:
    tree = a.store.load()
    tree.personnes[ACCENT_ID] = Person(ACCENT_ID, noms=[Name(prenoms="Hélène", nom="LEFÈVRE")],
                                       evenements=[Event("BIRT", date="1801"), Event("DEAT", date="1870")])
    a.store.write(tree)
    a.store.commit("personne au nom accentué (fictif)")
    if exclue:
        _exclure(ACCENT_ID)


def _lot_octets(tmp_path, contenu: bytes, nom: str = "lot.csv"):
    f = tmp_path / nom
    f.write_bytes(contenu)
    return f


LATIN1_ISOLE = b"DUPONT;Marie;1824;caf" + b"\xe9\n"  # un seul octet hors UTF-8 : tout le fichier bascule
NOMME_ACCENT = "DURAND;Paul;1820;fille de Hélène LEFÈVRE\n".encode()


def test_csv_repli_cp1252_ligne_utf8_nommant_un_exclu_retiree(app_famille, reseau, tmp_path):
    _avec_exclue_accentuee(app_famille)
    f = _lot_octets(tmp_path, ENTETE4.encode() + NOMME_ACCENT + LATIN1_ISOLE)
    reseau.mock(return_value=httpx.Response(200, json={"id": "j1", "msg": "started"}))
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";")
    assert r["job"] == "j1" and r["lignes_exclues"] == [2] and "marquer_exclu" in r["note"]
    corps = reseau.calls[0].request.content
    assert "Hélène".encode() not in corps and "LEFÈVRE".encode() not in corps
    assert b"caf\xe9" in corps  # la ligne saine part, octets d'origine


def test_csv_repli_cp1252_entete_utf8_nommant_un_exclu_refuse(app_famille, reseau, tmp_path):
    _avec_exclue_accentuee(app_famille)
    f = _lot_octets(tmp_path, "Nom;Prenom;Naissance;Hélène LEFÈVRE\n".encode() + LATIN1_ISOLE)
    assert server.matchid_appariement_csv(str(f), COLONNES, sep=";") == _refus_exclu(ACCENT_ID)
    assert not reseau.called


def test_csv_vrai_cp1252_toujours_filtre(app_famille, reseau, tmp_path):
    """Un vrai fichier cp1252 passe toujours : la ligne qui nomme l'exclue est retirée, les autres partent."""
    _avec_exclue_accentuee(app_famille)
    f = _lot_octets(tmp_path, (ENTETE4 + "DURAND;Paul;1820;fille de Hélène LEFÈVRE\n"
                               + "DUPONT;Marie;1824;née à Orchies, café\n").encode("cp1252"))
    reseau.mock(return_value=httpx.Response(200, json={"id": "j1", "msg": "started"}))
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";")
    assert r["job"] == "j1" and r["lignes_exclues"] == [2]
    corps = reseau.calls[0].request.content
    assert "née à Orchies, café".encode("cp1252") in corps and "LEFÈVRE".encode("cp1252") not in corps


def test_csv_repli_cp1252_sans_exclu_rien_ne_change(app_famille, reseau, tmp_path):
    _avec_exclue_accentuee(app_famille, exclue=False)
    contenu = ENTETE4.encode() + NOMME_ACCENT + LATIN1_ISOLE
    reseau.mock(return_value=httpx.Response(200, json={"id": "j1", "msg": "started"}))
    r = server.matchid_appariement_csv(str(_lot_octets(tmp_path, contenu)), COLONNES, sep=";")
    assert r == {"job": "j1", "statut": "started", "suite": "Appeler matchid_appariement_statut(job)."}
    assert contenu in reseau.calls[0].request.content  # octets d'origine, tels quels


def test_csv_entete_sur_deux_lignes_tout_retire_rien_envoye(app_famille, reseau, tmp_path):
    """Un en-tête dont une cellule tient sur deux lignes ne part pas seul quand toutes les lignes sont retirées."""
    f = _lot(tmp_path, 'Nom;Prenom;Naissance;"Note\nlibre"\nMARTIN;Lucas;1990;\n')
    r = server.matchid_appariement_csv(str(f), COLONNES, sep=";")
    assert r == {"refus": "Aucune ligne envoyable : toutes désignent des personnes présumées vivantes ou sont "
                          "vides.", "lignes_exclues": [2]}
    assert not reseau.called


def test_ouvert_puis_ferme_meme_application(app_recherche_ouverte, reseau):
    """Réglage refermé sur la même application, dans le même processus : le second appel est refusé, rien ne part,
    aucune mise en garde ne survit au premier."""
    reseau.mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
    assert "mise_en_garde" in server.matchid_recherche(personne=VIVANT_ID, nom="Martin", prenom="Lucas")
    envois = reseau.call_count
    app_recherche_ouverte.config.vivants_recherche = "non"
    assert server.matchid_recherche(personne=VIVANT_ID, nom="Martin", prenom="Lucas") == {"refus": REFUS_VIVANT_PAR_ID}
    assert server.matchid_recherche(nom="Martin", prenom="Lucas", ne_vers="1990")["vivant"] == VIVANT_ID
    assert reseau.call_count == envois


def test_mise_en_garde_sur_une_copie(app_recherche_ouverte, monkeypatch):
    """La réponse de l'outil n'est pas modifiée en place : la mise en garde est posée sur une copie."""
    from genealogiste_mcp.sources import matchid
    rendu = {"source": "matchid", "resultats": []}
    monkeypatch.setattr(matchid, "search", lambda *a, **kw: rendu)
    r = server.matchid_recherche(personne=VIVANT_ID)
    assert r["mise_en_garde"]["vivants"] == [VIVANT_ID] and r is not rendu and "mise_en_garde" not in rendu


# ---------------------------------------------------------------- exclus : tous les paramètres textuels (relecture finale, I1)

# Paramètres que la garde ne reçoit pas (lieu, titre, lieu de naissance) et nom réparti entre deux champs gardés
# séparément : relevés à la relecture finale, la requête partait avec I9 exclu.
EXCLU_HORS_GARDE = [
    ("contexte_bibliographie", {"sujet": "mines", "lieu": "Lucas MARTIN"}),
    ("gallica_recherche", {"texte": "mine", "titre": "Lucas MARTIN"}),
    ("wikitree_recherche", {"nom": "DUPONT", "prenom": "Marie", "lieu": "Lucas MARTIN"}),
    ("matchid_recherche", {"nom": "DUPONT", "lieu_naissance": "Lucas MARTIN"}),
    ("matchid_recherche", {"nom": "DUPONT", "lieu_deces": "chez Lucas Martin"}),
    ("gallica_recherche", {"texte": "MARTIN", "lieu": "Lucas"}),  # nom et prénom répartis entre deux champs
    ("wikidata_personne", {"nom": "MARTIN", "lieu": "Lucas"}),
    ("matchid_recherche", {"nom": "MARTIN", "prenom": "Lucas", "ne_vers": "1850"}),  # ne_vers ne dispense pas ici
]
IDS_HORS_GARDE = [f"{nom}-{'-'.join(kw)}" for nom, kw in EXCLU_HORS_GARDE]


@pytest.mark.parametrize("reglage", ["non", "oui"])
@pytest.mark.parametrize("nom,kwargs", EXCLU_HORS_GARDE, ids=IDS_HORS_GARDE)
def test_exclu_nomme_dans_un_parametre_hors_garde_refuse(app_factory, reseau, reglage, nom, kwargs):
    """Personne exclue nommée dans un paramètre textuel que `_garde` ne reçoit pas, ou dont le nom est réparti
    entre deux champs : refus d'exclusion, aucune requête, réglage ouvert ou fermé (`server._garde_exclus`)."""
    app_factory(famille=True, vivants_recherche=reglage)
    _exclure(VIVANT_ID)
    assert getattr(server, nom)(**kwargs) == _refus_exclu(VIVANT_ID)
    assert not reseau.called
    assert server.journal_lister() == []


def test_exclu_decede_nomme_dans_un_lieu_refuse(app_famille, reseau):
    _exclure("I2")  # Marie DUPONT, décédée
    assert server.wikitree_recherche(nom="Martin", prenom="Jean", lieu="chez Marie Dupont") == _refus_exclu("I2")
    assert not reseau.called


def test_excluded_named(tree):
    """Contrôle pur : réunion des textes, aucune dispense, sans effet sans exclu."""
    assert privacy.excluded_named(tree, "Lucas MARTIN", "Marie DUPONT") is None  # aucun exclu dans l'arbre
    tree.personnes["I9"].exclu = True
    assert privacy.excluded_named(tree, "MARTIN", "", "Rochefort, chez Lucas") == _refus_exclu("I9")
    assert privacy.excluded_named(tree, "Lucas MARTIN") == _refus_exclu("I9")
    assert privacy.excluded_named(tree, "MARTIN", "Jean") is None  # nom seul, autre prénom
    assert privacy.excluded_named(tree, "Lucas", "Dupont") is None
    assert privacy.excluded_named(tree, "Lucas MARTIN", index_exclus=[]) is None  # l'index fourni fait foi
    assert privacy.excluded_named(tree, None, 3, "Lucas MARTIN") == _refus_exclu("I9")  # valeurs non textuelles ignorées


APPELS_SANS_EXCLU = [
    ("matchid_recherche", {"nom": "DUPONT", "lieu_naissance": "Lucas MARTIN"}),
    ("matchid_recherche", {"nom": "Martin", "prenom": "Lucas"}),
    ("matchid_recherche", {"personne": "I1", "nom": "Martin", "prenom": "Jean", "ne_vers": "1820"}),
    ("matchid_recherche", {"personne": "I404", "nom": "Zzyzx"}),
    ("gallica_recherche", {"texte": "mine", "titre": "Lucas MARTIN", "lieu": "Somain"}),
    ("gallica_recherche", {"texte": "MARTIN", "lieu": "Lucas"}),
    ("wikitree_recherche", {"nom": "DUPONT", "prenom": "Marie", "lieu": "Lucas MARTIN"}),
    ("wikidata_sparql", {"requete": 'SELECT ?p WHERE { ?p rdfs:label "Marie Dupont"@fr }'}),
    ("contexte_bibliographie", {"sujet": "mines", "lieu": "Lucas MARTIN"}),
]


@pytest.mark.parametrize("reglage", ["non", "oui"])
def test_sans_exclu_le_controle_des_exclus_ne_change_rien(app_factory, monkeypatch, reglage):
    """Aucune personne exclue dans l'arbre : `_garde_exclus` ne refuse rien et ne change ni les refus, ni les
    réponses, ni les requêtes envoyées (comparaison avec le contrôle neutralisé)."""
    a = app_factory(famille=True, vivants_recherche=reglage)

    def releve() -> list:
        vus = []
        a.cache.purge()  # deux relevés comparables : aucune réponse servie par le cache
        for nom, kwargs in APPELS_SANS_EXCLU:
            with respx.mock(assert_all_called=False) as mock:
                mock.route(host="gallica.bnf.fr").mock(return_value=httpx.Response(200, text=SRU_VIDE))
                mock.route().mock(return_value=httpx.Response(200, json=MATCHID_VIDE))
                r = getattr(server, nom)(**kwargs)
                envois = [(c.request.method, str(c.request.url), c.request.content) for c in mock.calls]
            vus.append((nom, sans_journal(r), envois))
        return vus

    def sans_journal(x):  # identifiants d'entrées du journal : propres à chaque appel
        if isinstance(x, dict):
            return {k: sans_journal(v) for k, v in x.items() if k != "journal"}
        return [sans_journal(v) for v in x] if isinstance(x, list) else x

    assert server._garde_exclus("Lucas MARTIN", "Marie DUPONT", "Jean", "Martin") is None
    avec = releve()
    monkeypatch.setattr(server, "_garde_exclus", lambda *textes: None)
    assert releve() == avec
    assert any(envois for _, _, envois in avec)  # des requêtes sont réellement parties


@pytest.mark.parametrize("reglage", ["non", "oui"])
def test_garde_limite_connue_vivant_nomme_hors_des_champs_gardes(app_factory, reseau, reglage):
    """Fige une LIMITE CONNUE, pas une garantie voulue (docs/securite.md, « Limites connues de la garde », point
    4) : un vivant NON exclu nommé dans un paramètre que `_garde` ne reçoit pas (`lieu`, `titre`,
    `lieu_naissance`, `lieu_deces`…), ou dont nom et prénom sont répartis entre deux champs gardés séparément,
    n'est ni refusé réglage fermé ni signalé réglage ouvert. Seul le contrôle des exclus porte sur tous les
    paramètres ; étendre la garde des vivants changerait le réglage fermé : point laissé au mainteneur."""
    cas = [("matchid_recherche", {"nom": "DUPONT", "lieu_naissance": "Lucas MARTIN"}),
           ("matchid_recherche", {"nom": "DUPONT", "lieu_deces": "Lucas MARTIN"}),
           ("wikitree_recherche", {"nom": "DUPONT", "prenom": "Marie", "lieu": "Lucas MARTIN"}),
           ("gallica_recherche", {"texte": "mine", "titre": "Lucas MARTIN"}),
           ("gallica_recherche", {"texte": "MARTIN", "lieu": "Lucas"})]
    app_factory(famille=True, vivants_recherche=reglage)
    for nom, kwargs in cas:
        envois = reseau.call_count
        r = getattr(server, nom)(**kwargs)
        assert "refus" not in r and "mise_en_garde" not in r, (reglage, nom, r)
        assert reseau.call_count > envois, (reglage, nom)


# ---------------------------------------------------------------- `oui` sans surveillance : chemins restants (L58)

def test_ecriture_interdite_refus_complete_avant_le_budget(app_recherche_ouverte, reseau, monkeypatch):
    """`oui` en écriture interdite, appel lié à une enquête : le refus du vivant vient du pré-contrôle
    (_garde_avant_budget), complété de la phrase qui nomme `oui+autonome` ; le budget n'est pas consulté."""
    eid = server.enquete_ouvrir("Sans surveillance (fictif)")["id"]
    app_recherche_ouverte.config.ecriture = "interdite"
    avant = server.enquete_etat(eid)
    monkeypatch.setattr(server, "_budget_avant", lambda *a, **kw: pytest.fail("budget consulté avant la garde"))
    assert server.matchid_recherche(nom="Martin", prenom="Lucas", enquete=eid) == {
        "refus": f"{REFUS_VIVANT_PAR_NOM} {SANS_EFFET_ECRITURE_INTERDITE}", "vivant": VIVANT_ID}
    assert server.matchid_recherche(personne=VIVANT_ID, nom="Martin", enquete=eid) == {
        "refus": f"{REFUS_VIVANT_PAR_ID} {SANS_EFFET_ECRITURE_INTERDITE}"}
    assert not reseau.called
    apres = server.enquete_etat(eid)
    assert (apres["requetes"], apres["reste_a_faire"], apres["consomme"]) == (
        avant["requetes"], avant["reste_a_faire"], avant["consomme"])


def test_ecriture_interdite_courrier_sujet_vivant_refuse(app_factory, tmp_path):
    """`oui` en écriture interdite : le brouillon d'un courrier au sujet d'un vivant est refusé comme réglage
    fermé (refus complété), rien n'est écrit."""
    a = app_factory(famille=True, vivants_recherche="oui", ecriture="interdite", notes_dir=tmp_path / "vault")
    r = server.courrier_proposer(personne=VIVANT_ID, destinataire=DEST, objet="Demande de copie d'acte",
                                 corps="Madame, Monsieur, je sollicite l'acte de naissance de Lucas MARTIN.")
    assert r == {"refus": f"{REFUS_VIVANT_PAR_ID} {SANS_EFFET_ECRITURE_INTERDITE}"}
    assert not (a.config.notes_dir / "courriers").exists()
