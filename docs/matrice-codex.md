# Matrice de compatibilité Claude Code et Codex

État documentaire de départ du jalon « Compatibilité complète Codex », pour le paquet 0.33.0. Une procédure décrite dans un skill permet de guider une demande en français. Son exécution dans un client donné exige une recette distincte. Les constats ci-dessous proviennent d’une lecture du dépôt. Les seuls résultats d’exécution cités sont ceux déjà consignés dans le guide.

## Commandes

La première colonne renvoie à la procédure Claude et à ses arguments. La deuxième décrit la couverture écrite côté Codex. « Partiel » indique une brique identifiable dans un skill. « À porter » indique qu’aucun parcours explicite n’a été identifié. Les outils MCP restent communs. Les deux parcours transversaux sont [genealogiste](../skills/genealogiste/SKILL.md) et [genealogiste-verifier](../skills/genealogiste-verifier/SKILL.md).

| Commande Claude | Couverture documentaire Codex | Comportement à conserver ou à compléter |
|---|---|---|
| [acte](../commands/acte.md) | Explicite dans genealogiste | Trouver le registre, parcourir les vues, transcrire et citer la pièce. Harmoniser la couverture AD59 et Mnesys dans les deux procédures. |
| [ajoute](../commands/ajoute.md) | Partiel, édition | Contrôler doublons, dépôt et citation avant la proposition. Signaler un ajout sans source. |
| [ascendance](../commands/ascendance.md) | Explicite dans genealogiste, à tester | Produire tableau Sosa et Mermaid, indiquer les ancêtres manquants par génération et les prochaines sources. |
| [billet](../commands/billet.md) | À porter | Vérifier le backend Gramps Web, protéger les vivants et garder le billet privé par défaut. |
| [campagne](../commands/campagne.md) | À porter | Conserver les budgets, la file de propositions et le rapport daté. Qualifier séparément la possibilité d’exécution sans surveillance. |
| [cherche](../commands/cherche.md) | Partiel, recherche | Prendre en compte variantes et dates approximatives, classer les résultats et distinguer les homonymes. |
| [contexte](../commands/contexte.md) | Explicite dans genealogiste et methodologie-gps | Conserver filtres, rattachement, références et séparation entre faits individuels et pistes. |
| [descendance](../commands/descendance.md) | Explicite dans genealogiste, à tester | Produire liste indentée et Mermaid en conservant le masquage des vivants. |
| [diagnostic](../commands/diagnostic.md) | À porter | Respecter le mode local sans réseau, classer les contrôles par gravité et afficher les remèdes. |
| [enquete](../commands/enquete.md) | Partiel, enquête autonome | Restituer aussi le mode interactif, les périmètres personne/famille/étendu et la reprise sur budget. |
| [export](../commands/export.md) | Partiel, destination et masquage | Maintenir les formats, le choix du chemin, la protection des vivants et les aperçus adaptés. |
| [fiche](../commands/fiche.md) | Partiel, lecture de la personne | Lever les ambiguïtés de nom et afficher la filiation, la famille et les statuts de preuve. |
| [fusionne](../commands/fusionne.md) | Partiel, édition et vérification indépendante | Faire le recoupement préalable, citer la pièce reliant les mentions et distinguer fusion et scission. |
| [import](../commands/import.md) | Explicite dans genealogiste | Documenter les modes ajouter/remplacer, les formats GEDCOM et Gramps, les éléments non repris et les limites FamilySearch. |
| [journal](../commands/journal.md) | Explicite dans genealogiste, à tester | Filtrer par source, personne ou texte et restituer recherches négatives et historique des modifications. |
| [lacunes](../commands/lacunes.md) | Partiel, recherche | Traiter une personne ou tout l’arbre. Prioriser contradictions, faits manquants et faits faibles avec cote et communicabilité. |
| [modifie](../commands/modifie.md) | Partiel, édition | Identifier précisément l’élément et conserver la justification, la citation et la trace d’une réfutation. |
| [organise](../commands/organise.md) | Parcours métier dans organisation-pieces | Relier inventaire, doublons, triage par lot, prévisualisation et approbation des déplacements. |
| [preuve](../commands/preuve.md) | Partiel, methodologie-gps | Partir du rapport de preuve, examiner les recherches négatives et expliciter les limites de l’exhaustivité. |
| [recit](../commands/recit.md) | À porter | Vérifier si la personne est présumée vivante et produire un récit sourcé phrase par phrase avec contexte séparé. |
| [recoupe](../commands/recoupe.md) | Partiel, methodologie-gps et vérification | Comparer entourage, chronologie et pièces, puis rendre un verdict sur les deux identités. |
| [transcris](../commands/transcris.md) | Parcours métier dans paleographie | Relier les entrées image, PDF, ARK et visionneuse au traitement adapté et signaler les lectures incertaines. |
| [valide](../commands/valide.md) | Partiel, approbation sur diff | Lister la file, reprendre une proposition à la fois et présenter son diff frais avant chaque accord. |
| [verifie](../commands/verifie.md) | Explicite dans genealogiste-verifier | Ouvrir un contexte indépendant avec identifiant et fait seuls. Rendre un verdict, les contradictions et les prochaines pièces. |

La campagne Claude prévoit une exécution sans surveillance. Le profil Codex livré demande une confirmation native pour chaque appel, y compris les lectures. Le silence du chercheur au sujet des décisions métier laisse ces confirmations actives. Une campagne sans opérateur reste à qualifier. Le mode serveur `GENEALOGISTE_ECRITURE=interdite` ajoute une protection contre les écritures. [Campagne](campagne.md) · [Profil Codex](../scripts/configurer_codex.py)

## Rôles

| Agent Claude | Correspondance Codex documentée | Point à vérifier dans une recette |
|---|---|---|
| [chercheur](../agents/chercheur.md) | genealogiste s’appuie sur les skills de sources et de méthode pour la recherche et l’enquête | Vérifier budgets, interruption et classement des pièces sur plusieurs sources. |
| [redacteur](../agents/redacteur.md) | Les règles de méthode et de contexte apportent des éléments de rédaction. Le paquet ne fournit aucun rôle Codex dédié. | Vérifier le refus pour un vivant, la citation de chaque phrase factuelle et la séparation récit/contexte. |
| [trieur](../agents/trieur.md) | organisation-pieces et paleographie décrivent classement et lecture des pièces. | Vérifier les lots, la confiance et l’absence de déplacement pendant l’identification. |
| [verificateur](../agents/verificateur.md) | genealogiste-verifier prescrit une nouvelle conversation et limite l’entrée à l’identifiant et au fait. | Vérifier l’isolation effective vis-à-vis des conclusions du chercheur et la production d’un rapport sans mutation. |

Les quatre définitions sous `agents/` ciblent Claude. Le dépôt étudié ne livre pas de définitions de sous-agents Codex. Le parcours de vérification repose sur l’ouverture explicite d’une conversation indépendante.

## Skills distribués

| Skill | Usage dans le paquet |
|---|---|
| [droit-communicabilite](../skills/droit-communicabilite/SKILL.md) | Communicabilité, personnes vivantes et conditions des sources. |
| [methodologie-gps](../skills/methodologie-gps/SKILL.md) | Classification des pièces, preuve, homonymes et contexte historique. |
| [organisation-pieces](../skills/organisation-pieces/SKILL.md) | Inventaire, convention de nommage et classement des fonds. |
| [paleographie](../skills/paleographie/SKILL.md) | Transcription, incertitudes de lecture et latin des registres. |
| [seconde-guerre-mondiale](../skills/seconde-guerre-mondiale/SKILL.md) | Recherche par profil et restitution des faits de 1939–1945. |
| [sources-francaises](../skills/sources-francaises/SKILL.md) | Choix des sources françaises et stratégies de recherche. |
| [genealogiste](../skills/genealogiste/SKILL.md) | Parcours transversal d’entrée pour Codex, recherche et édition. |
| [genealogiste-verifier](../skills/genealogiste-verifier/SKILL.md) | Parcours de vérification indépendante pour Codex. |

Les huit fiches résident sous `skills/`. La recette compare les noms découverts à cette arborescence. Le résultat historique portant sur sept skills précède cet inventaire. [Recette de découverte](../scripts/verifier_codex.py) · [Exécutions consignées](adaptation-codex.md#exécution-consignée)

## Hooks, permissions, outils MCP et tests

| Surface | Claude Code | Codex et preuve disponible |
|---|---|---|
| Chargement MCP | Le manifeste déclare le serveur stdio. | Le paquet seul déclare zéro serveur. Le profil charge le même point d’entrée uv verrouillé, exige le serveur et configure le dossier privé. [Manifeste Claude](../.claude-plugin/plugin.json) · [MCP portable](../mcp.json) · [Profil](../scripts/configurer_codex.py) |
| Catalogue | 110 outils classés par effet maximal, dont 40 lectures, 32 collectes, 18 propositions et 20 écritures. | Même moteur. Quatre outils ont une branche de permission conditionnelle selon les arguments. Le catalogue et ses tests constituent la preuve statique. [Catalogue](../mcp/src/genealogiste_mcp/outils.py) · [Tests du catalogue](../mcp/tests/test_outils.py) |
| Hooks | Le hook généré autorise lecture, collecte et proposition, et demande confirmation pour l’écriture selon la branche applicable. | Le manifeste portable désactive explicitement les hooks. Le profil demande confirmation de chaque outil au réviseur humain. [Hooks Claude](../hooks/hooks.json) · [Manifeste portable](../plugin.json) · [Tests du profil](../mcp/tests/test_codex.py) |
| Mutation de l’arbre | Le parcours présente le diff et demande l’accord avant application. | Le skill présente le diff avant l’appel natif portant le jeton. La recette couvre refus, nouveau diff, accord, usage unique, expiration et conflit. [Parcours](../skills/genealogiste/SKILL.md) · [Recette](../scripts/verifier_codex.py) |
| Client CLI et Desktop Codex | La matrice décrit les procédures Claude d’après leurs fichiers. | Recette app-server stdio sur données fictives et backend fichier, versions CLI admises 0.166 à 0.169. Dernière version consignée 0.169.0, vingt réponses d’approbation simulées. Les interactions graphiques Desktop et les 24 parcours restent à valider. [Résultats et limites](adaptation-codex.md) |
| Gramps et CI | La CI dédiée couvre Gramps Web et les bibliothèques Gramps Desktop. | Le parcours natif Codex avec Gramps Web et l’exécution de la recette Codex par la CI ordinaire restent à établir. [CI Gramps](../.github/workflows/gramps.yml) · [CI ordinaire](../.github/workflows/ci.yml) |

Pour le suivi du jalon, consigner le client, sa version, le backend, les données synthétiques, l’action, l’approbation observée et le résultat de chaque nouvelle recette. Une découverte de skill ou la présence d’un outil suffit à vérifier sa distribution. La couverture d’un parcours demande aussi l’observation des décisions et des sorties attendues.
