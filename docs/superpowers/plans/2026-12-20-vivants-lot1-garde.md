# Recherche de vivants, lot 1 (réglages, garde, exclusion) : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** deux réglages coupés par défaut ouvrent la recherche (puis, au lot 3, le contact) de personnes vivantes, avec mise en garde, trace au journal, marqueur d'exclusion par personne, et preuve par tests que la publication reste sans vivant.

**Architecture:** `privacy.external_guard` reste la politique unique ; elle reçoit l'état du réglage et un rappel `avertir`. `server._garde` lit la configuration, range les avertissements dans une variable de contexte ; l'enveloppe des outils les ajoute à la réponse et `Journal.add` les note. `privacy.publication` n'est pas modifié.

**Tech Stack:** Python, `uv --directory mcp`, pytest (`respx`, fixtures `app` / `app_famille`), ruff.

**Spec:** `docs/superpowers/specs/2026-12-20-descendants-vivants-design.md` (sections 1, 2, 6, 7, 8 et « Précisions après relecture » 1, 2, 4, 5, 6).

## Global Constraints

- Défaut fermé : sans variable, comportement actuel à l'identique ; `tests/test_vivants.py` et `tests/test_garanties.py` passent sans modification.
- Valeur inconnue d'un réglage : `ValueError` au chargement de la configuration, message au format de `notes_vivants_mode`.
- `GENEALOGISTE_VIVANTS_RECHERCHE` : `non` | `oui` | `oui+autonome`. `GENEALOGISTE_VIVANTS_CONTACT` : `non` | `oui`.
- `CONTACT=oui` avec `RECHERCHE=non` : erreur de configuration.
- Identifiant inconnu de l'arbre : toujours refusé. Personne exclue : toujours refusée.
- Réglage ouvert : la requête part avec tous ses paramètres, aucun champ retiré.
- Aucune modification de `privacy.publication`, `mask_tree`, `hidden_ids`, `arbre_exporter`, `billets.py`.
- `hooks/hooks.json` : jamais à la main (`make hooks`). Aucun outil nouveau dans ce lot.
- Documentation et commits en français, Conventional Commits. Branche `feature/vivants-recherche-garde`.
- Avant chaque commit : `make test` et `make lint` depuis la racine.

## Review Focus

1. Réglage ouvert puis refermé dans la même session de tests : aucun état résiduel (variable de contexte vidée à chaque appel d'outil).
2. Outil qui appelle `_garde` deux fois (`gallica_recherche`, `presse_recherche`, `contexte_local`) : une seule mise en garde par vivant dans la réponse, pas de doublon.
3. Personne exclue reconnue par son nom seul, sans identifiant, dans un texte libre (`wikidata_sparql`, corps d'un courrier) : refus.
4. `matchid_appariement_csv`, réglage ouvert : lignes de vivants envoyées, lignes d'exclus retirées et comptées dans `lignes_exclues`.
5. `GENEALOGISTE_ECRITURE=interdite` avec `RECHERCHE=oui` : refus comme si le réglage était fermé, et le message nomme `oui+autonome`.

Chaque ligne a son test dans la tâche 4 ou 5.

---

### Task 1: Réglages et validation

**Files:**
- Modify: `mcp/src/genealogiste_mcp/config.py` (près de `notes_vivants_mode`, dataclass `Config`, `load`)
- Modify: `.env.example`, `README.md` (table des variables)
- Test: `mcp/tests/test_erreurs_configuration.py`

**Interfaces:**
- Produces: `config.vivants_recherche_mode(value: str | None) -> str` (`"non"`, `"oui"`, `"oui+autonome"`) ; `config.vivants_contact_mode(value: str | None, recherche: str) -> str` (`"non"`, `"oui"`) ; champs `Config.vivants_recherche: str = "non"`, `Config.vivants_contact: str = "non"`.

- [ ] **Step 1: tests qui échouent**

```python
import pytest
from genealogiste_mcp import config

def test_vivants_recherche_defaut_ferme():
    assert config.vivants_recherche_mode(None) == "non"
    assert config.vivants_recherche_mode("") == "non"

@pytest.mark.parametrize("v", ["oui", "OUI", " oui+autonome "])
def test_vivants_recherche_valeurs(v):
    assert config.vivants_recherche_mode(v) == v.strip().lower()

@pytest.mark.parametrize("v", ["1", "true", "yes", "ouvert"])
def test_vivants_recherche_valeur_inconnue(v):
    with pytest.raises(ValueError, match="GENEALOGISTE_VIVANTS_RECHERCHE"):
        config.vivants_recherche_mode(v)

def test_vivants_contact_exige_recherche():
    with pytest.raises(ValueError, match="GENEALOGISTE_VIVANTS_CONTACT=oui exige"):
        config.vivants_contact_mode("oui", "non")
    assert config.vivants_contact_mode("oui", "oui") == "oui"
    assert config.vivants_contact_mode(None, "oui") == "non"
```

- [ ] **Step 2:** `uv --directory mcp run pytest tests/test_erreurs_configuration.py -q -k vivants` → FAIL (`AttributeError`).
- [ ] **Step 3:** écrire les deux fonctions, les deux champs, leur lecture dans `load` (variables `GENEALOGISTE_VIVANTS_RECHERCHE`, `GENEALOGISTE_VIVANTS_CONTACT`). `1` / `true` ne sont pas acceptés : un réglage qui lève une protection ne s'ouvre pas par une valeur approximative.
- [ ] **Step 4:** même commande → PASS ; `make test` → vert.
- [ ] **Step 5:** `.env.example` et `README.md` : deux lignes, défaut `non`, renvoi à `docs/securite.md`.
- [ ] **Step 6:** commit `feat(vivants): réglages GENEALOGISTE_VIVANTS_RECHERCHE et _CONTACT`.

### Task 2: Marqueur d'exclusion

**Files:**
- Modify: `mcp/src/genealogiste_mcp/models.py` (`Person`), `marqueurs.py`, `gedcom/` (lecture et écriture), `gramps/` (attribut), `tree/ops.py`, `coherence.py`
- Modify: `docs/operations.md`, `docs/gedcom-extensions.md`
- Test: `mcp/tests/test_tree_ops.py`, `mcp/tests/test_vivants.py`, `mcp/tests/test_gramps_vivants.py`

**Interfaces:**
- Produces: `Person.exclu: bool = False` ; balise GEDCOM `_EXCLU Y` ; attribut Gramps privé `Genealogiste-Exclu` ; opération `{"op": "marquer_exclu", "personne": "<id>", "exclu": true|false, "motif": "<texte>"}` ; `privacy.excluded_ids(tree: Tree) -> set[str]`.

Suivre en tout le parcours de `Person.vivant` / `_VIVANT` / `marquer_vivant` (mêmes fichiers, mêmes tests voisins). `motif` obligatoire, conservé dans l'historique du commit, pas dans l'arbre.

- [ ] **Step 1: tests qui échouent**

```python
def test_marquer_exclu_aller_retour(app_famille):
    # proposer puis appliquer marquer_exclu sur une personne, recharger l'arbre
    assert arbre.personnes[pid].exclu is True
    assert "_EXCLU Y" in gedcom_ecrit
    # exclu=false retire la balise
    assert "_EXCLU" not in gedcom_ecrit_apres_retrait

def test_marquer_exclu_exige_motif(app_famille):
    assert "motif" in resultat["erreur"]

def test_excluded_ids(app_famille):
    assert privacy.excluded_ids(arbre) == {pid}
```

Plus, dans `test_gramps_vivants.py` : l'attribut `Genealogiste-Exclu` est écrit `private: true` et relu en `Person.exclu`.

- [ ] **Step 2:** lancer ces tests → FAIL.
- [ ] **Step 3:** implémenter champ, lecture, écriture, opération, `excluded_ids`.
- [ ] **Step 4:** tests → PASS ; `make test` → vert.
- [ ] **Step 5:** `docs/operations.md` (entrée `marquer_exclu`), `docs/gedcom-extensions.md` (`_EXCLU`).
- [ ] **Step 6:** commit `feat(vivants): marqueur d'exclusion marquer_exclu`.

### Task 3: Texte de mise en garde et état des réglages

**Files:**
- Create: `mcp/src/genealogiste_mcp/vivants_reglages.py`
- Modify: `mcp/src/genealogiste_mcp/diagnostic.py`, commande `make check` (module qu'elle appelle)
- Test: `mcp/tests/test_diagnostic.py`

**Interfaces:**
- Consumes: `Config.vivants_recherche`, `Config.vivants_contact`, `Config.ecriture`.
- Produces: `vivants_reglages.MISE_EN_GARDE_RECHERCHE: str`, `MISE_EN_GARDE_CONTACT: str` ; `vivants_reglages.recherche_ouverte(config) -> bool` (vrai si `oui`, ou `oui+autonome` ; faux si `non` ; faux si `oui` et `config.ecriture == "interdite"`) ; `vivants_reglages.etat(config) -> dict` (`{"recherche": str, "contact": str, "recherche_effective": bool, "mises_en_garde": list[str]}`).

Texte de `MISE_EN_GARDE_RECHERCHE`, à reprendre tel quel (le mainteneur le relit dans la demande de fusion) :

> Recherche de personnes vivantes ouverte (GENEALOGISTE_VIVANTS_RECHERCHE). Les nom, prénoms, date et lieu de naissance de personnes vivantes partent vers des services tiers et sont inscrits au journal de recherche, qui peut être poussé vers un dépôt distant. Deux cadres prévus : usage personnel sur un arbre privé, ou usage professionnel dans le cadre d'un mandat ; dans le second le RGPD s'applique en entier et le professionnel en répond. Rien de ce qui concerne un vivant ne doit être publié : exports publics et billets restent masqués. Une personne peut être exclue de toute recherche (marquer_exclu).

- [ ] **Step 1: tests qui échouent**

```python
def test_etat_ferme_par_defaut(app):
    e = vivants_reglages.etat(app.config)
    assert e == {"recherche": "non", "contact": "non", "recherche_effective": False, "mises_en_garde": []}

def test_recherche_sans_effet_en_ecriture_interdite(config_factory):
    assert vivants_reglages.recherche_ouverte(config_factory(vivants_recherche="oui", ecriture="interdite")) is False
    assert vivants_reglages.recherche_ouverte(config_factory(vivants_recherche="oui+autonome", ecriture="interdite")) is True

def test_diagnostic_montre_reglages(app_recherche_ouverte):
    c = controle(diagnostic(...), "vivants_reglages")
    assert c["etat"] == "attention"
    assert vivants_reglages.MISE_EN_GARDE_RECHERCHE in c["detail"]
```

`config_factory` et `app_recherche_ouverte` : fixtures à ajouter dans `tests/conftest.py` (copie de `app` avec `dataclasses.replace` sur la configuration).

- [ ] **Step 2:** tests → FAIL.
- [ ] **Step 3:** écrire le module ; ajouter le contrôle `vivants_reglages` à `diagnostic` (`ok` fermé, `attention` ouvert ; `attention` aussi si un dépôt distant est configuré et la recherche ouverte) ; l'afficher dans `make check`.
- [ ] **Step 4:** tests → PASS.
- [ ] **Step 5:** commit `feat(vivants): mise en garde et état des réglages au diagnostic`.

### Task 4: Garde ouverte, avertissements, journal

**Files:**
- Modify: `mcp/src/genealogiste_mcp/privacy.py` (`external_guard`), `server.py` (`_garde`, enveloppe des outils, filtre du CSV matchID), `serveur_mcp.py` si l'enveloppe y vit, `journal.py` (`Journal.add`)
- Test: `mcp/tests/test_vivants.py`, `mcp/tests/test_garanties.py`

**Interfaces:**
- Consumes: `vivants_reglages.recherche_ouverte`, `privacy.excluded_ids`, fixtures de la tâche 3.
- Produces:
  - `privacy.external_guard(tree, personne="", nom="", prenom="", ne_vers="", texte="", today=None, index=None, recherche: bool = False, avertir: Callable[[dict], None] | None = None) -> dict | None`
  - `server.AVERTISSEMENTS_VIVANTS: ContextVar[list[dict] | None]`
  - clé de réponse `mise_en_garde: {"texte": MISE_EN_GARDE_RECHERCHE, "vivants": [<id>, …]}` ; clé de journal `vivants: [<id>, …]`.

Règles de `external_guard` avec `recherche=True`, dans cet ordre :
1. identifiant inconnu → refus actuel, inchangé ;
2. identifiant d'une personne exclue → `{"refus": "<id> est exclu(e) de toute recherche (marquer_exclu) : aucune donnée n'est envoyée.", "exclu": "<id>"}` ;
3. noms ou texte qui désignent une personne exclue (même règle `_names_match` + `_compatible` que pour un vivant, appliquée aux exclus vivants ou non) → même refus ;
4. identifiant ou noms d'un vivant non exclu → `avertir({"vivant": "<id>"})`, pas de refus ;
5. sinon `None`.

Avec `recherche=False` : code actuel, plus les règles 2 et 3 (un exclu décédé est refusé aussi).

`server._garde` : passe `recherche=vivants_reglages.recherche_ouverte(app().config)` et un `avertir` qui ajoute à `AVERTISSEMENTS_VIVANTS` sans doublon d'identifiant. L'enveloppe des outils remet la variable à `[]` avant l'appel et, si elle n'est pas vide et que le résultat est un `dict` sans `refus` ni `erreur`, ajoute `mise_en_garde`. `Journal.add` : si la variable n'est pas vide, ajoute `vivants` à l'entrée ; `parametres` inchangés.

- [ ] **Step 1: tests qui échouent** (`tests/test_vivants.py`)

```python
def test_ferme_refus_inchange(app_famille):            # vivant par id : "refus" présent, aucun appel respx
def test_ouvert_vivant_par_id_part(app_recherche_ouverte, respx_mock):
    r = server.matchid_recherche(personne=VIVANT_ID, nom="DUPONT", prenom="Marie", ne_vers="1975")
    assert "refus" not in r
    assert r["mise_en_garde"]["vivants"] == [VIVANT_ID]
    assert route.calls[0].request.url.params["birthDate"]  # date de naissance envoyée, rien de retiré
def test_ouvert_vivant_par_nom_seul_part(...):          # sans personne= : part, mise_en_garde présente
def test_ouvert_id_inconnu_refuse(...):                 # "Identifiant inconnu" ; aucun appel
def test_ouvert_exclu_par_id_refuse(...):               # "exclu" == id ; aucun appel
def test_ouvert_exclu_par_nom_dans_texte_refuse(...):   # wikidata_sparql(requete="… Marie DUPONT …") ; aucun appel
def test_ferme_exclu_decede_refuse(...):                # réglage fermé, exclu décédé : refus
def test_double_garde_une_seule_mise_en_garde(...):     # gallica_recherche(texte=…, lieu=…) : vivants sans doublon
def test_pas_d_etat_residuel(...):                      # appel vivant puis appel sur un décédé : pas de mise_en_garde au second
def test_journal_marque_vivants(...):                   # journal_lister : entrée avec vivants == [id], parametres complets
def test_csv_matchid_ouvert(...):                       # ligne vivant envoyée ; ligne exclu dans lignes_exclues
def test_courrier_service_sujet_vivant(...):            # courrier_proposer(personne=VIVANT_ID, …) : fermé refus, ouvert accepté + mise_en_garde
```

- [ ] **Step 2:** `uv --directory mcp run pytest tests/test_vivants.py -q` → nouveaux tests FAIL, anciens PASS.
- [ ] **Step 3:** implémenter `external_guard`, puis `_garde`, l'enveloppe, `Journal.add`, le filtre CSV.
- [ ] **Step 4:** `tests/test_garanties.py` : étendre le test qui parcourt `GARDE_VIVANTS` pour vérifier, réglage ouvert, que chaque outil rend `mise_en_garde` pour un vivant et refuse un exclu.
- [ ] **Step 5:** `make test` et `make test-aleatoire` → verts (l'ordre aléatoire attrape l'état résiduel).
- [ ] **Step 6:** commit `feat(vivants): garde levée par réglage, mise en garde et trace au journal`.

### Task 5: Mode autonome

**Files:**
- Modify: `agents/chercheur.md` (section `MODE AUTONOME`), `commands/campagne.md`, `commands/enquete.md`, `commands/acte.md`
- Test: `mcp/tests/test_vivants.py`

**Interfaces:**
- Consumes: `vivants_reglages.recherche_ouverte` (règle `ecriture == "interdite"` déjà dans la tâche 3).

- [ ] **Step 1: tests qui échouent**

```python
def test_ecriture_interdite_referme_la_recherche(app_recherche_ouverte_ecriture_interdite, respx_mock):
    r = server.matchid_recherche(personne=VIVANT_ID, nom="DUPONT", prenom="Marie")
    assert "oui+autonome" in r["refus"]
    assert not respx_mock.calls

def test_oui_autonome_reste_ouvert(app_autonome_ecriture_interdite, respx_mock):
    assert "refus" not in server.matchid_recherche(personne=VIVANT_ID, nom="DUPONT", prenom="Marie")
```

- [ ] **Step 2:** tests → FAIL (le message ne nomme pas `oui+autonome`).
- [ ] **Step 3:** dans `_garde`, quand le refus d'un vivant vient de `ecriture=interdite` avec `vivants_recherche == "oui"`, compléter le refus : « Recherche de vivants sans effet avec GENEALOGISTE_ECRITURE=interdite ; GENEALOGISTE_VIVANTS_RECHERCHE=oui+autonome pour l'autoriser sans surveillance. »
- [ ] **Step 4:** consignes : en `MODE AUTONOME`, l'agent ne cherche aucun vivant sauf si `diagnostic` montre `oui+autonome` ; il n'envoie jamais de courrier.
- [ ] **Step 5:** tests → PASS ; commit `feat(vivants): recherche de vivants fermée en mode sans surveillance`.

### Task 6: Publication prouvée, documentation

**Files:**
- Create: `mcp/tests/test_vivants_publication.py`
- Modify: `docs/securite.md` (section « Personnes vivantes »), `skills/droit-communicabilite/SKILL.md` (section « Rechercher un vivant »), `commands/descendance.md` (ligne 3 conditionnelle au réglage), `mcp/src/genealogiste_mcp/diagnostic_vivants.py`
- Test: `mcp/tests/test_vivants_publication.py`, `mcp/tests/test_gramps_role_diagnostic.py`

**Interfaces:**
- Consumes: fixture avec `vivants_recherche="oui"`, `vivants_contact="oui"`.

- [ ] **Step 1: tests** (doivent passer sans changer le code de publication ; un échec révèle une fuite à corriger avant de continuer)

```python
@pytest.mark.parametrize("fmt", ["gedcom7", "gedcom551", "gramps", "geneweb", "svg_desc", "mermaid", "fiche"])
def test_export_public_sans_vivant(app_tout_ouvert, fmt, tmp_path):
    # arbre_exporter(fmt, masquer_vivants=True) : ni nom, ni prénom, ni date de naissance du vivant dans le fichier
def test_export_public_sans_marqueur_exclu(app_tout_ouvert, tmp_path):   # ni _EXCLU ni Genealogiste-Exclu
def test_billet_refuse_vivant(app_tout_ouvert):                          # même refus que réglage fermé
def test_notes_masquer_respecte(app_tout_ouvert):                        # GENEALOGISTE_NOTES_VIVANTS=masquer : fiche masquée
```

Noms de formats : reprendre ceux de `arbre_exporter` dans `server.py`.

- [ ] **Step 2:** lancer → PASS attendu ; tout FAIL est une fuite : la corriger dans la projection concernée, avec son test.
- [ ] **Step 3:** `diagnostic(vivants=true)` en mode gramps : contrôle `attention` quand la recherche est ouverte et que des vivants ne sont pas privés sur une instance à comptes Invité ; test dans `test_gramps_role_diagnostic.py`.
- [ ] **Step 4:** documentation : `docs/securite.md` décrit les deux réglages, l'exclusion, la règle sans surveillance, et que la publication ne change pas.
- [ ] **Step 5:** `make test && make lint && make hooks && git diff --exit-code hooks/hooks.json && make validate` → verts, `hooks.json` inchangé.
- [ ] **Step 6:** commit `test(vivants): publication sans vivant réglages ouverts ; docs`.

---

## Hors de ce plan

Lots 2 (sources contemporaines, `/descendants`), 3 (répertoire des particuliers, courrier, lettre papier ; `GENEALOGISTE_VIVANTS_CONTACT` n'a aucun effet avant lui hors validation) et 4 (dossier successoral) : un plan chacun, après fusion du lot 1. Numéro de version : à la fusion (`make version`).
