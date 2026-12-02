# Utiliser Genealogiste dans Codex

Le moteur MCP et les six skills métier sont communs à Claude Code et Codex. Le paquet Codex ajoute
les parcours `genealogiste` et `genealogiste-verifier`. Les commandes slash et les agents Claude restent
propres à Claude ; leur syntaxe ne s’applique pas à Codex.
La [matrice de compatibilité](matrice-codex.md) détaille les équivalences documentées et les parcours encore à vérifier.

**Surface validée : Codex CLI 0.169.0 et 0.172.0, app-server local en stdio, backends fichier et Gramps Web épinglé, données fictives.**
L’app-server est une interface expérimentale. La recette contrôle le vrai moteur d’approbation et simule
les réponses du client ; elle ne constitue pas une validation visuelle du bouton dans Codex desktop.
Codex Cloud, ChatGPT Work et les autres versions ne sont pas couverts par cette recette.

## Installation locale

Prérequis : Codex CLI, Git, uv et Python 3.11 ou plus. Conserver un checkout durable du plugin : le serveur
MCP utilisera ce chemin. Les données doivent se trouver dans un autre répertoire privé.
L'exemple utilise la branche de développement, dont le contenu peut évoluer. Pour une installation publiée,
choisir le tag de version souhaité ; ses fonctionnalités correspondent à cette version.

```bash
git clone https://github.com/Hiobi/Genealogiste.git
cd Genealogiste
codex plugin marketplace add "$PWD" --json
codex plugin add genealogiste@genealogiste --json
python3 scripts/configurer_codex.py --data-dir "$HOME/genealogie" > /tmp/genealogiste.config.toml
```

Relire le profil produit, puis le placer dans le dossier de configuration Codex sous le nom
`genealogiste.config.toml`. Par défaut, ce dossier est `~/.codex` ; `CODEX_HOME` peut le remplacer.
Conserver un éventuel profil existant avant de le remplacer. Le générateur affiche du TOML et ne modifie
aucune configuration personnelle. Il refuse les données dans le checkout, y compris via un lien symbolique.

Le paquet installé seul fournit les skills, sans démarrer de MCP. **Charger le profil pour chaque session** :

```bash
# Depuis votre dossier de travail privé, distinct du plugin :
codex -p genealogiste
```

Le profil active le plugin, fixe `approvals_reviewer = "user"` et exige
`default_tools_approval_mode = "prompt"` sur le serveur `genealogiste`.
Tous les appels MCP demandent ainsi une confirmation, y compris les lectures. Le serveur est `required` :
une erreur de démarrage fait échouer l’ouverture du chat au lieu de continuer silencieusement sans lui.
Au premier lancement, uv peut installer Python et les dépendances verrouillées.

Ne pas ajouter le même serveur une seconde fois avec `codex mcp add` : sa politique par défaut pourrait
être différente. Conserver `prompt`, sans exemption d’outil ni revue automatique. Une politique ou une
surcharge locale qui remplace ce profil change les garanties décrites ici.

## Premiers pas et approbation

Demander « Utilise arbre_info de Genealogiste ». Approuver la demande native pour cette lecture.
Sur des données neuves, le résultat indique `backend: fichier` et `personnes: 0`.
Le premier accès crée aussi le dépôt Git local, le journal et les structures nécessaires.

Le sélecteur de skills expose notamment `genealogiste:genealogiste` et
`genealogiste:genealogiste-verifier`, en plus des six skills métier. Les choisir dans le sélecteur Codex
ou les invoquer par leur nom affiché. Exemple : demander au skill Genealogiste d’importer un GEDCOM fictif,
puis de présenter la fiche et les lacunes d’une personne. Le [tutoriel](../wiki/Demarrage.md) fournit le
fichier de démonstration ; les commandes Claude qui y figurent sont à remplacer par ces demandes.
La commande Claude `/genealogiste:contexte` n'existe pas dans Codex : demander au skill Genealogiste le contexte
historique d'une personne ou d'un lieu ; il appelle les mêmes outils (`contexte_local`, `pistes_contexte`), chacun
avec son approbation native ([contexte historique](contexte-historique.md#parcours-dusage)).

Pour une édition :

1. Approuver l’appel de proposition/import ; il persiste un jeton et peut tracer une entrée au journal.
2. Relire le bilan, le diff complet et les alertes présentés par le skill.
3. Refuser l’appel `arbre_appliquer` si le diff ne convient pas : l’outil n’est pas exécuté.
   Le jeton reste disponible côté moteur ; le parcours demande de l’abandonner.
4. Pour reprendre, demander une nouvelle proposition et relire son nouveau diff avant l’approbation native.
5. L’application réussit une seule fois. Un jeton expiré ou un arbre modifié impose une nouvelle proposition.

La demande native identifie l’outil et ses arguments (le jeton pour `arbre_appliquer`) ; le diff est présenté
séparément dans le chat. Un jeton ne prouve pas l’accord d’un humain. Une phrase dans un skill ne donne
aucun droit de modification.

Pour une conclusion importante ou une fusion, lancer une **nouvelle conversation** avec le skill de
vérification, l’identifiant et le fait à examiner, sans transmettre les conclusions du chercheur.
Le vérificateur reprend les pièces, cherche les contradictions et rend son rapport ; les modifications
reviennent au parcours d’édition. Une relecture dans le même contexte ne constitue pas une vérification indépendante.

## Effets des outils

La première intégration conserve `prompt` pour tout le catalogue : aucune classe ne permet de contourner
l’approbation. Les classes de permission de `outils.py` (lecture, collecte, proposition, écriture, et les
outils en deux temps de `CONDITIONS`) ne servent qu’à générer les hooks **Claude** (`hooks/hooks.json`) ; le
profil Codex ne les lit pas, et une classe autorisée côté Claude (collecte comprise) n’est jamais une permission Codex.

| Famille | Effets à prendre en compte |
|---|---|
| Analyses locales, fiches, recherche dans l’arbre | Lecture métier ; l’initialisation peut créer les données privées |
| Sources externes, ARK et images | Réseau, cache et journal ; les gardes des vivants restent actives |
| Propositions, import et annulations | Fichiers de jetons ; l’import écrit aussi au journal avant l’application |
| `arbre_appliquer`, bascule Gramps, classement des pièces | Arbre/fichiers/transac­tions ; certaines opérations rafraîchissent les notes |
| `arbre_exporter`, `rapport_enregistrer`, `media_enregistrer` | Écritures directes, sans proposition ; exports masqués par défaut |
| `notes_generer`, `notes_ajouter`, **`notes_lire`** | Écritures de notes ; `notes_lire` génère une fiche absente |
| `piece_archiver` | Téléchargement, image et note locale |
| `matchid_appariement_statut(sortie=…)` | Requête et écriture conditionnelle d’un fichier |
| Journal, cache, synchronisations Gramps | Écritures auxiliaires ; même autorisées par les hooks Claude, elles demandent confirmation |
| Identifiants | Accès aux services configurés ; l’ancien exporteur FamilySearch demeure désactivé |

Le profil configure le backend fichier par défaut. Pour Gramps Web, utiliser la [configuration du backend](gramps-web.md)
dans le dossier privé. La recette ci-dessous exerce cette configuration sur un serveur Gramps Web jetable.

## Garanties et limites du client

Le manifeste portable `plugin.json` déclare explicitement `hooks: []`, et `mcp.json` ne contient aucun
serveur. Cela empêche la découverte automatique de `hooks/hooks.json` et de la connexion Claude pour Codex.
La connexion Codex est définie séparément par le profil. Claude continue d’utiliser `.claude-plugin/`
(serveur MCP déclaré dans `.claude-plugin/plugin.json`), ses commandes et ses confirmations.

Le serveur MCP est un processus de confiance : ses fichiers ne sont pas confinés par le sandbox des
commandes shell Codex. Les protections du moteur (confinement, vivants, jetons, exports) restent nécessaires.
La politique native protège les appels d’outils **du tour Codex**. Le RPC de diagnostic
`mcpServer/tool/call` appelle directement un outil sans cette approbation ; la recette ne l’utilise pas.
Un autre client MCP doit définir sa propre politique. Les hooks Claude utilisant
`permissionDecision: "ask"` ne doivent pas servir d’approbation Codex : cette décision y est non prise en
charge et peut laisser continuer l’appel.

## Responsabilités communes et propres aux clients

Le serveur MCP et son catalogue `mcp/src/genealogiste_mcp/outils.py` portent les opérations et les effets
communs. Les procédures métier sont dans `skills/`, `commands/` et `agents/` : les parcours Codex peuvent
les utiliser sans recopier le moteur. Les points d'entrée et les modalités d'orchestration restent propres
à chaque client : les agents Claude ne constituent pas automatiquement des sous-agents Codex.

Le catalogue produit les hooks Claude ; il ne configure pas les permissions Codex. Le profil Codex conserve
un réviseur humain et l'approbation de chaque outil, y compris les lectures et écritures auxiliaires. Les
diffs, les jetons et les gardes du serveur restent nécessaires dans les deux distributions.

## Vérification reproductible

```bash
make test
make lint
make test-codex
```

`make test-codex` requiert uv et Codex CLI dans la plage `>= 0.166.0, < 0.170.0`, ou la version exacte
`0.172.0` (constantes de `scripts/verifier_codex.py`) ; toute autre version est refusée avant
le moindre appel. L’app-server étant expérimental, toute extension exige une exécution réelle consignée
ci-dessous. Il crée un `CODEX_HOME`, un cache, un arbre,
des notes et des médias temporaires, installe le paquet local puis les supprime à la fin. Aucun compte ni
clé API n’est requis. Un fournisseur HTTP local déterministe émet les appels imposés par la recette :
aucun modèle distant ne choisit les outils.

La recette vérifie la découverte des skills du paquet et l’absence de serveur implicite, puis passe les appels
par de vrais tours Codex : lecture, diff, refus de l’application sans mutation, nouveau diff accepté,
application unique, expiration, conflit, garde des vivants, export masqué, refus puis accord sur notes et
médias. Les réponses d’approbation sont **simulées par le client de test**.
Elle compare aussi le catalogue MCP découvert dans le fil au catalogue partagé et vérifie que les procédures
et rôles référencés par le skill installé existent dans le paquet. Elle ne prouve pas l'exécution de chaque parcours.

### Couverture en CI

- **Codex CLI.** La recette native tourne sous Ubuntu x64 sur chaque PR vers `main`, après chaque push sur
  `main` et sur déclenchement manuel. Elle épingle Codex CLI à `0.169.0` et `0.172.0`, vérifie l’empreinte SHA-256 du
  paquet OpenAI et installe les dépendances Python de `mcp/uv.lock`. Le journal du workflow affiche la
  version et le résultat JSON de `make test-codex`. Tout échec fait échouer le contrôle. [Recette Codex](https://github.com/Hiobi/Genealogiste/actions/workflows/codex.yml)
- **Distribution, profil et catalogue.** La suite pytest tourne sous Python 3.11 et 3.13, dont
  `test_codex.py`, `test_version.py` et `test_outils.py`. La CI valide aussi les manifestes Claude avec
  `claude plugin validate`. [CI](https://github.com/Hiobi/Genealogiste/actions/workflows/ci.yml)
- **Gramps Web et Gramps Desktop.** La CI exécute les matrices définies dans `compatibilite-gramps.json`,
  avec des instances Web jetables et des bibliothèques Desktop sans interface. La recette Codex utilise le
  backend fichier pour chaque version CLI de la matrice et un serveur Gramps Web jetable pour la CLI 0.172.0.
  Les vérifications dans l’interface Codex Desktop restent manuelles. [Intégration Gramps](https://github.com/Hiobi/Genealogiste/actions/workflows/gramps.yml)

Le contrôle Codex utilise des données fictives et un fournisseur HTTP local, sans compte ni secret GitHub
à configurer. Les versions CLI autres que celles épinglées et les autres plateformes se vérifient localement
avec `make test-codex` lorsque l’app-server est disponible.

Pour mettre à jour la version en CI, autoriser temporairement la version candidate dans un checkout local,
rejouer `make test-codex` avec cette version et vérifier
le résultat `OK` et les demandes d’approbation attendues. Relever l’empreinte du paquet Linux x64 dans la
publication officielle OpenAI. [Publications de Codex CLI](https://github.com/openai/codex/releases)

Mettre à jour ensemble la version et son empreinte dans `.github/workflows/codex.yml`, puis vérifier
le journal du workflow sur la PR. Si la plage locale évolue, mettre à jour les bornes du vérificateur, ses
cas de test et cette page d’après les versions effectivement vérifiées.

### Exécution consignée

18 novembre 2026, Linux, `codex-cli 0.169.0`, uv, aucun compte ni clé API (#224) :

```text
$ make test-codex
python3 scripts/verifier_codex.py
WARNING: proceeding, even though we could not create PATH aliases: Refusing to create helper binaries
under temporary dir "/tmp" (codex_home: …/genealogiste-codex-…/codex)
{ "codex": "codex-cli 0.169.0", "skills": [7 skills], "approbations_natives": [20], "resultat": "OK" }
```

Code de sortie 0, environ 6 s (cache uv déjà rempli). Les sept skills sont découverts sans serveur
implicite ; les 20 demandes d’approbation natives (16 acceptées, 4 refusées : `arbre_appliquer`,
`archives_registres`, `notes_ajouter`, `media_enregistrer`) suivent le scénario décrit plus haut, et
toutes les assertions passent. L’avertissement provient de Codex, qui refuse de créer ses binaires
auxiliaires dans un `CODEX_HOME` sous `/tmp` ; il est sans effet sur la recette. La configuration
personnelle `~/.codex` n’est pas modifiée (le `CODEX_HOME` est temporaire).

23 novembre 2026, même machine, `codex-cli 0.169.0` (#325, après l'ajout du parcours « Contexte historique » au
skill `genealogiste`) : `make test-codex` rend le même résultat (sept skills, 20 approbations natives,
`"resultat": "OK"`, code de sortie 0).

1er décembre 2026, Linux, `codex-cli 0.169.0` : recette étendue réussie sur données fictives avec huit skills,
110 outils découverts et 20 approbations simulées. Les liens vers les procédures et rôles sont présents dans
le paquet installé ; leur présence ne valide pas l'exécution individuelle de tous les parcours.

Le 1er décembre 2026, sous Linux avec Codex CLI 0.172.0 et uv 0.13.6 (#409),
`make test-codex` a découvert les huit skills et vérifié l’absence de serveur implicite.
Le fournisseur sur la boucle locale et le backend fichier ont traité les données fictives.
Le client de test a répondu à 20 demandes natives, dont quatre refus pour
`arbre_appliquer`, `archives_registres`, `notes_ajouter` et `media_enregistrer`.
Toutes les assertions ont réussi (`"resultat": "OK"`, code de sortie 0).
Les versions 0.170 et 0.171 restent à tester et ne sont pas admises par la recette.

Le 2 décembre 2026, sous Linux avec Codex CLI 0.166.0, 0.169.0 et 0.172.0 (#407), `make test-codex` a vérifié
l’isolation de deux conversations éphémères avec le backend fichier. La première transmet au
fournisseur local une conclusion fictive contenant un marqueur. La seconde sélectionne le skill
installé `genealogiste-verifier` et fournit uniquement l’identifiant et le fait à contrôler.
Le fournisseur reçoit le fait et le corps du skill au premier tour. Toutes les requêtes de ce tour
sont exemptes du marqueur, et toute référence à une réponse antérieure désigne une réponse du second fil.
Les deux lectures de la fiche ont reçu chacune une approbation simulée. L’arbre GEDCOM est resté
identique octet pour octet. Chaque exécution a renvoyé `"isolation_verificateur": "OK"` et
`"resultat": "OK"` avec huit skills, 110 outils MCP et 22 décisions d’approbation simulées.
Le fournisseur local impose les appels. La conduite de l’enquête et la qualité du verdict d’un modèle
restent à évaluer.

## Mise à jour

Mettre à jour le checkout vers une version publiée, puis réinstaller le plugin avec `codex plugin remove`
et `codex plugin add genealogiste@genealogiste`. Le profil conserve le chemin du checkout. Si ce chemin
change, régénérer le profil. Les données restent hors du checkout ; sauvegarder leur dossier normalement.

## Références

Documentation OpenAI consultée le 8 novembre 2026 :

- [Paquet et découverte des hooks](https://developers.openai.com/plugins/build/plugins)
- [Politique native des outils MCP](https://learn.chatgpt.com/docs/extend/mcp)
- [Protocole app-server](https://learn.chatgpt.com/docs/app-server)
- [Limites des hooks PreToolUse](https://learn.chatgpt.com/docs/hooks)

### Parcours sur Gramps Web (#411)

Lancer `make test-codex-gramps` avec Docker Compose, uv et une version de Codex CLI acceptée par
`make test-codex`. La cible reprend le profil public et le fournisseur local de la recette fichier.
Elle crée un projet Compose à nom aléatoire avec l’image de rôle `epinglee` de
`compatibilite-gramps.json`, un port dynamique sur la boucle locale, un compte Editor temporaire et un
répertoire de données privé. Elle détruit le projet et ses volumes en fin de parcours, y compris sur échec.

Exécution du 1er décembre 2026 sous Linux avec Codex CLI 0.169.0, Docker Engine 29.8.0,
Gramps Web 26.11.0 et API 3.25.1 (version relue sur le serveur). Les 12 demandes d’approbation du
véritable app-server ont reçu 11 accords et un refus du client de test. L’état des objets relu par une
seconde connexion à l’API confirme que le refus laisse l’arbre vide, puis que l’import accepté ajoute les
huit personnes de la fixture. Deux propositions modifient ensuite la même personne. Après application
de la seconde, la première est refusée pour conflit et l’état du serveur reste identique.
Le client vérifie aussi la présentation du diff dans le chat, le blocage de la recherche externe d’une
personne vivante et l’absence du mot de passe éphémère dans les résultats MCP renvoyés au scénario par ces douze appels. Cette exécution couvre
l’image épinglée et des réponses d’approbation automatisées. La matrice du moteur se lance séparément
avec `make test-gramps-matrice`.

La même recette a réussi le 1er décembre 2026 avec Codex CLI 0.172.0 et cette image Gramps Web ;
les approbations restent simulées par le client de test.
