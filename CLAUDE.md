# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projet

Genealogiste, plugin Claude Code « genealogiste » (marketplace `genealogiste`) : commandes slash, skills, agents et hooks à la
racine, plus un serveur MCP Python (MCPServer) dans `mcp/`. Documentation et messages de commit en français (Conventional Commits : `feat(pieces): …`).
Outils MCP et opérations métier : français sans accents, snake_case (`arbre_proposer`, `notes_generer`).
Conserver les conventions établies des modules internes (`TreeStore.load`, `Person`, `is_living`) ;
aucune traduction générale. Un renommage public doit prévoir la compatibilité et mettre à jour
commandes, hooks, catalogue, documentation et tests.

## Commandes

Toutes passent par `uv --directory mcp` (lancer depuis la racine) :

```bash
make install        # uv sync
make test           # pytest, APIs mockées, aucun accès réseau
make test-aleatoire # même suite en ordre aléatoire (SEED=N pour rejouer)
make lint           # ruff check src tests   (make format pour --fix)
make test-gramps    # intégration sur Gramps Web jetable (Docker, docker-compose.test.yml ; GRAMPSWEB_IMAGE=…)
make test-gramps-matrice  # test-gramps sur chaque image de compatibilite-gramps.json
make test-gramps-desktop  # export Gramps XML relu par Gramps Desktop 5.2/6.0/6.1 (venvs isolés hors uv.lock)
make check          # configuration effective + état de l'arbre
make run / run-http # serveur MCP stdio / HTTP :8765
make validate       # claude plugin validate .
make hooks          # régénère hooks/hooks.json depuis outils.py
make version V=x.y.z  # publication : voir plus bas

# un seul test
uv --directory mcp run pytest tests/test_tree_ops.py::test_nom -q
```

Le marqueur `gramps_live` n'est exécuté que via `make test-gramps`.

## Architecture

- `mcp/src/genealogiste_mcp/server.py` : tous les outils MCP (`@mcp.tool()`), câblés sur un singleton `App`
  (`app()` / `set_app()`) qui assemble config, cache SQLite, `HttpClient` (limites de débit par hôte,
  `NetworkPolicy`), `TreeStore`, `Journal`, `Proposals`/`TokenStore`, `Notes` et le backend.
- **Deux backends d'arbre** selon `GENEALOGISTE_BACKEND` : `fichier` (défaut — `tree/store.py` +
  `tree/proposals.py`, `arbre.ged` GEDCOM 7 dans un dépôt Git séparé du plugin, un commit par modification)
  ou `gramps` (`gramps/backend.py`, Gramps Web comme référence, miroir Git optionnel). `App.tree()` charge
  depuis le backend actif ; le modèle commun est dans `models.py`.
- **Deux backends de notes** selon `GENEALOGISTE_NOTES_BACKEND` : `local` (défaut, `notes.py`, coffre de
  `GENEALOGISTE_NOTES_DIR`) ou `simple_sync` (`notes_distantes.py` : session sur un espace privé
  `<données>/coffre-simple-sync/<empreinte>/`, intentions durables, publication des seuls Markdown modifiés ;
  `simple_sync.py` : client MCP borné et qualification du `diagnostic`). Les réglages `GENEALOGISTE_SIMPLE_SYNC_*`
  ne sont lus que par `simple_sync.py`, jamais ajoutés à `Config`. Les outils `courrier_*`, `repertoire_*`,
  `contexte_verifier` et `marqueurs_migrer_*` passent par `mcp.execution` (`_execution_coffre`) pour s'exécuter
  dans la session distante. Ni suppression, ni renommage, ni rejeu automatique côté distant ;
  `notes_synchronisation` (état, verifier, abandonner) résout les intentions en attente.
- **Écritures en deux temps** : `arbre_proposer(operations)` applique les ops (`tree/ops.py`, sur copie) et
  renvoie diff + nouvelles alertes de cohérence + jeton ; `arbre_appliquer(jeton)` (usage unique, 1 h, refusé
  si l'arbre a changé) commit. Catalogue des ops : `docs/operations.md`. Règle `EXIGER_SOURCE` : pas
  d'événement/filiation sans citation sauf `non_source` + `motif`.
- **Sources externes** (`sources/`) : chaque module reçoit un `SourceContext` (http + journal + config) et
  renvoie une enveloppe (`sources/base.py` : `envelope`, `error_envelope`, `rank`) ; toute requête est tracée
  au journal, y compris négative.
- **Preuve** : `evidence.py` / `statuts.py` calculent le statut (confirmé/probable/hypothèse/contradictoire/
  réfuté) en regroupant les citations par source originale indépendante. `matching.py` + `normalize/`
  (noms, dates républicaines/juliennes, lieux COG) pour le recoupement d'homonymes.
- **Vivants** (`privacy.py`) : tout outil réseau recevant un nom ou un id de personne doit appeler
  `_garde(...)` (→ `privacy.external_guard`) avant l'appel externe.

## Invariants vérifiés par les tests

- `outils.py` est le catalogue unique des outils : effet et **classe de permission** (lecture, collecte,
  proposition, écriture ; `CONDITIONS` pour les outils en deux temps), d'où découle la décision du hook
  (allow, sauf écriture : ask). Ajouter un outil = l'enregistrer dans `server.py`, le déclarer et le classer
  dans `outils.OUTILS` d'après ce que fait son code, régénérer `hooks/hooks.json` (`make hooks`, jamais à la
  main), et, s'il envoie des paramètres de personne, l'inscrire dans `GARDE_VIVANTS` et appeler `_garde`
  (`tests/test_outils.py`, `tests/test_garanties.py` ; classes décrites dans `docs/securite.md`).
- Les hooks matchent `mcp__.*genealogiste.*__…` pour couvrir le plugin stdio et le serveur HTTP Docker.
- Tests : fixtures `app` / `app_famille` (`tests/conftest.py`) créent une `App` isolée en tmp ; DNS simulé
  (aucune résolution réelle) ; HTTP mocké avec `respx` ; faux Gramps Web dans `tests/gramps_fake.py` ;
  GEDCOM de test dans `tests/fixtures/`.

## Publication

Claude Code ne propose une mise à jour que si la version change. `make version V=x.y.z` met à jour
`plugin.json`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `mcp/pyproject.toml` et `uv.lock` ensemble ;
`test_version.py` échoue si elles divergent.

## Docs de référence

`docs/` : `operations.md` (ops d'édition), `gedcom-extensions.md` (classification des citations),
`securite.md` (confinement fichiers, politique réseau, vivants, `MCP_TOKEN`), `gramps-web.md` (et matrice de versions), `gramps.md`, `pieces.md`,
`notes.md` (dont le coffre distant SimpleSync : accords, conflits, `notes_synchronisation`), `adr/0003-coffre-simple-sync.md` (décision révisée, garanties distinctes du local), `etude-simple-sync.md` et `releves-simple-sync-local.md` (contrat MCP relevé sur serveur officiel jetable), `geneweb.md`, `enquetes.md` (état de recherche reprenable), `contexte-historique.md` (contexte
historique sourcé : parcours d'usage, six outils, services, rédaction et contrôle), `presse-ancienne.md` (Gallica : API, page imprimée, notice et repli OAI-PMH de `gallica_notice` sur `oai.bnf.fr`, relevé d'accessibilité, `make capture-gallica` pour remplacer les réponses « forme documentée » des tests par des réponses réelles ; RetroNews : `presse_importer`, import manuel sans requête), `courrier.md` (`courrier_proposer` / `courrier_envoyer` : note Courrier, envoi SMTP ; `courrier_releve` / `courrier_reponse_enregistrer` : relève IMAP en lecture seule des réponses rattachées à un courrier envoyé, `courrier/releve.py`, contenu reçu traité comme donnée non fiable ; `courrier_non_rattaches` / `courrier_rattacher` : messages sans lien avec un courrier, en-têtes seuls puis rattachement manuel d'un message après accord, lien mémorisé dans la note (`rattaches`) ; `courrier_repondre` : brouillon d'une réponse ou d'une relance dans le fil, jamais un envoi ; `courrier_synchroniser` / `courrier_boite` : copie locale de la boîte dédiée (`GENEALOGISTE_SMTP_BOITE_DEDIEE=oui`, `courrier/boite.py`, une note inerte par message dans `<notes>/courriers/boite/`, listes en en-têtes seulement, texte d'un seul message après accord, indicateurs d'hameçonnage, aucune requête vers une adresse trouvée dans un message) ; `repertoire_*` : répertoire des services contactés, fiches Markdown de `<notes>/repertoire/`, `courrier/repertoire.py`, écritures additives seulement, contact appris d'une réponse « à vérifier » et jamais destinataire tant que l'utilisateur ne l'a pas validé, coordonnées officielles par `sources/annuaire.py` ; les identifiants `GENEALOGISTE_SMTP_*` ne sont lus que par `courrier/smtp.py`, jamais ajoutés à `Config` ni renvoyés, hors adresse d'envoi montrée par `expediteur` ; `sans_personne=true` : courrier institutionnel sans personne de l'arbre, garde stricte et destinataire institutionnel du répertoire ; `GENEALOGISTE_SIGNATAIRE` : seule dispense, la signature de l'utilisateur présent dans son arbre), `veille-ad59.md` (`make veille-ad59` :
dérive des formulaires AD59, forum des ajouts, classeur millésimé ; étape réseau explicite, aucun outil MCP). Variables d'environnement : `README.md` et `.env.example`.

## Distribution Codex

`plugin.json` et `mcp.json` fournissent les skills sans hooks ni serveur implicite ; le profil généré par
`scripts/configurer_codex.py` active le MCP avec approbation native de chaque outil. Pour toucher au
conditionnement ou aux permissions Codex, lire `docs/adaptation-codex.md` et exécuter `make test-codex`
avec Codex CLI 0.166 à 0.169 (plage contrôlée par `scripts/verifier_codex.py`, dernière exécution
0.169.0). Conserver la distribution et les hooks Claude.
