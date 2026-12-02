# Matrice de compatibilité Claude Code et Codex

État documentaire de départ du jalon « Compatibilité complète Codex », pour le paquet 0.33.0. Une procédure décrite dans un skill permet de guider une demande en français. Son exécution dans un client donné exige une recette distincte. Les constats ci-dessous proviennent d’une lecture du dépôt. Les seuls résultats d’exécution cités sont ceux déjà consignés dans le guide.

## Commandes

La première colonne renvoie à la procédure Claude et à ses arguments. La deuxième décrit la couverture écrite côté Codex. « Partiel » indique une brique identifiable dans un skill. « À porter » indique qu’aucun parcours explicite n’a été identifié. Les outils MCP restent communs. Les deux parcours transversaux sont [genealogiste](../skills/genealogiste/SKILL.md) et [genealogiste-verifier](../skills/genealogiste-verifier/SKILL.md).

| Commande Claude | Couverture documentaire Codex | Comportement à conserver ou à compléter |
|---|---|---|
| [acte](../commands/acte.md) | Explicite dans genealogiste, à tester | Trouver le registre AD59 ou Mnesys référencé, parcourir les vues, transcrire et citer la pièce. Vérifier ce parcours dans Codex. |
| [ajoute](../commands/ajoute.md) | Explicite dans genealogiste, à tester | Contrôler doublons, dépôt et citation avant la proposition. Signaler un ajout sans source. |
| [ascendance](../commands/ascendance.md) | Explicite dans genealogiste, à tester | Produire tableau Sosa et Mermaid, indiquer les ancêtres manquants par génération et les prochaines sources. |
| [billet](../commands/billet.md) | Explicite dans genealogiste, à tester | Vérifier le backend Gramps Web, protéger les vivants et garder le billet privé par défaut. |
| [campagne](../commands/campagne.md) | À porter | Conserver les budgets, la file de propositions et le rapport daté. Qualifier séparément la possibilité d’exécution sans surveillance. |
| [cherche](../commands/cherche.md) | Explicite dans genealogiste, à tester | Prendre en compte variantes et dates approximatives, classer les résultats et distinguer les homonymes. |
| [contexte](../commands/contexte.md) | Explicite dans genealogiste, à tester | Conserver filtres, rattachement, références et séparation entre faits individuels et pistes. |
| [descendance](../commands/descendance.md) | Explicite dans genealogiste, à tester | Produire liste indentée et Mermaid en conservant le masquage des vivants. |
| [diagnostic](../commands/diagnostic.md) | Explicite dans genealogiste, à tester | Respecter le mode local sans réseau, classer les contrôles par gravité et afficher les remèdes. |
| [enquete](../commands/enquete.md) | Explicite dans genealogiste, à tester | Restituer aussi le mode interactif, les périmètres personne/famille/étendu et la reprise sur budget. |
| [export](../commands/export.md) | Explicite dans genealogiste, à tester | Maintenir les formats, le choix du chemin, la protection des vivants et les aperçus adaptés. |
| [fiche](../commands/fiche.md) | Explicite dans genealogiste, à tester | Lever les ambiguïtés de nom et afficher la filiation, la famille et les statuts de preuve. |
| [fusionne](../commands/fusionne.md) | Explicite dans genealogiste, à tester | Faire le recoupement préalable, citer la pièce reliant les mentions et distinguer fusion et scission. |
| [import](../commands/import.md) | Explicite dans genealogiste, à tester | Documenter les modes ajouter/remplacer, les formats GEDCOM et Gramps, les éléments non repris et les limites FamilySearch. |
| [journal](../commands/journal.md) | Explicite dans genealogiste, à tester | Filtrer par source, personne ou texte et restituer recherches négatives et historique des modifications. |
| [lacunes](../commands/lacunes.md) | Explicite dans genealogiste, à tester | Traiter une personne ou tout l’arbre. Prioriser contradictions, faits manquants et faits faibles avec cote et communicabilité. |
| [modifie](../commands/modifie.md) | Explicite dans genealogiste, à tester | Identifier précisément l’élément et conserver la justification, la citation et la trace d’une réfutation. |
| [organise](../commands/organise.md) | Explicite dans genealogiste, à tester | Relier inventaire, doublons, triage par lot, prévisualisation et approbation des déplacements. |
| [preuve](../commands/preuve.md) | Explicite dans genealogiste, à tester | Partir du rapport de preuve, examiner les recherches négatives et expliciter les limites de l’exhaustivité. |
| [recit](../commands/recit.md) | Explicite dans genealogiste, à tester | Vérifier si la personne est présumée vivante et produire un récit sourcé phrase par phrase avec contexte séparé. |
| [recoupe](../commands/recoupe.md) | Explicite dans genealogiste, à tester | Comparer entourage, chronologie et pièces, puis rendre un verdict sur les deux identités. |
| [transcris](../commands/transcris.md) | Explicite dans genealogiste, à tester | Relier les entrées image, PDF, ARK et visionneuse au traitement adapté et signaler les lectures incertaines. |
| [valide](../commands/valide.md) | Explicite dans genealogiste, à tester | Lister la file, reprendre une proposition à la fois et présenter son diff frais avant chaque accord. |
| [verifie](../commands/verifie.md) | Explicite dans genealogiste-verifier | Ouvrir un contexte indépendant avec identifiant et fait seuls. Rendre un verdict, les contradictions et les prochaines pièces. |

La campagne Claude prévoit une exécution sans surveillance. Le profil Codex livré demande une confirmation native pour chaque appel, y compris les lectures. Le silence du chercheur au sujet des décisions métier laisse ces confirmations actives. Une campagne sans opérateur reste à qualifier. Le mode serveur `GENEALOGISTE_ECRITURE=interdite` ajoute une protection contre les écritures. [Campagne](campagne.md) · [Profil Codex](../scripts/configurer_codex.py)

## Rôles

| Agent Claude | Correspondance Codex documentée | Point à vérifier dans une recette |
|---|---|---|
| [chercheur](../agents/chercheur.md) | genealogiste s’appuie sur les skills de sources et de méthode pour la recherche et l’enquête | Vérifier budgets, interruption et classement des pièces sur plusieurs sources. |
| [redacteur](../agents/redacteur.md) | Les règles de méthode et de contexte apportent des éléments de rédaction. Le paquet ne fournit aucun rôle Codex dédié. | Vérifier le refus pour un vivant, la citation de chaque phrase factuelle et la séparation récit/contexte. |
| [trieur](../agents/trieur.md) | organisation-pieces et paleographie décrivent classement et lecture des pièces. | Vérifier les lots, la confiance et l’absence de déplacement pendant l’identification. |
| [verificateur](../agents/verificateur.md) | genealogiste-verifier prescrit une nouvelle conversation et limite l’entrée à l’identifiant et au fait. | Deux fils éphémères testés en CLI 0.166.0, 0.169.0 et 0.172.0. Le fournisseur reçoit le corps du skill et le fait, sans le marqueur de conclusion du premier fil. L’arbre est identique après lecture. La qualité du verdict reste à évaluer. |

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
| Client CLI et Desktop Codex | La matrice décrit les procédures Claude d’après leurs fichiers. | Recette app-server stdio sur données fictives et backend fichier, CLI admises 0.166 à 0.169 et 0.172.0. La dernière exécution sur les versions CI 0.169.0 et 0.172.0 compte 22 décisions d’approbation simulées. Les interactions graphiques Desktop et les 24 parcours restent à valider. [Résultats et limites](adaptation-codex.md) |
| Gramps et CI | La CI dédiée couvre Gramps Web et les bibliothèques Gramps Desktop. | La recette native Codex a été exécutée sur Gramps Web épinglé ; le workflow Codex lance les recettes fichier et Gramps. L’interface Codex Desktop reste à éprouver. [CI Gramps](../.github/workflows/gramps.yml) · [CI Codex](../.github/workflows/codex.yml) |

Pour le suivi du jalon, consigner le client, sa version, le backend, les données synthétiques, l’action, l’approbation observée et le résultat de chaque nouvelle recette. Une découverte de skill ou la présence d’un outil suffit à vérifier sa distribution. La couverture d’un parcours demande aussi l’observation des décisions et des sorties attendues.

## Inventaire nominatif MCP

Les outils ci-dessous sont communs aux deux clients. La classe est celle du catalogue Claude ; le profil Codex demande une approbation humaine pour chaque appel, quelle que soit cette classe. La recette native contrôle la découverte de ces noms ; les scénarios individuels restent à valider sauf indication contraire dans le guide. Les branches conditionnelles sont définies dans `CONDITIONS`.

- **lecture** : `arbre_ascendance`, `arbre_cercle`, `arbre_coherence`, `arbre_comparer`, `arbre_descendance`, `arbre_fiche`, `arbre_historique`, `arbre_info`, `arbre_lacunes`, `arbre_personne`, `arbre_rapport_preuve`, `arbre_recherche`, `arbre_statut_preuve`, `arbre_statut_transaction`, `arbre_vivant`, `archives_service`, `communicabilite`, `comparer_noms`, `comparer_profils`, `contexte_verifier`, `convertir_date`, `cotes_a_consulter`, `enquete_etat`, `enquete_reprendre`, `gallica_iiif`, `gramps_grouper_noms`, `journal_ajouter`, `journal_lister`, `liens_recherche`, `naissance_depuis_age`, `normaliser_lieu`, `normaliser_nom`, `pdf_markdown`, `piece_nommer`, `pieces_inventaire`, `prochaine_source`, `propositions_lister`, `source_collee`, `sources_catalogue`, `variantes_noms`.
- **collecte** : `archive_image`, `archives_naviguer`, `archives_planche`, `archives_registres`, `archives_sonder`, `ark_resoudre`, `contexte_bibliographie`, `contexte_local`, `diagnostic`, `gallica_alto`, `gallica_recherche`, `gallica_recherche_document`, `gallica_texte`, `geo_commune`, `geo_historique`, `gramps_personne`, `gramps_recherche`, `gramps_synchroniser`, `lieu_historique`, `matchid_recherche`, `piece_archiver`, `pistes_contexte`, `presse_recherche`, `rapport_campagne_enregistrer`, `recherche_multi`, `wikidata_personne`, `wikidata_sparql`, `wikitree_ascendants`, `wikitree_descendants`, `wikitree_personne`, `wikitree_profil`, `wikitree_recherche`.
- **proposition** : `arbre_annuler_modification`, `arbre_annuler_proposition`, `arbre_importer_gedcom`, `arbre_proposer`, `cassini_preparer`, `gramps_bascule_proposer`, `gramps_dater_lieux`, `gramps_normaliser_types`, `gramps_proteger_vivants`, `gramps_recalculer_notes`, `gramps_reglages`, `gramps_relocaliser_medias`, `gramps_structurer_lieux`, `marqueurs_migrer_proposer`, `pieces_proposer`, `propositions_abandonner`, `propositions_deposer`, `propositions_reprendre`.
- **ecriture** : `arbre_appliquer`, `arbre_exporter`, `cache_purger`, `cassini_desinstaller`, `cassini_installer`, `enquete_noter`, `enquete_ouvrir`, `familysearch_exporter`, `gramps_bascule_appliquer`, `gramps_envoyer_medias`, `gramps_tirer`, `marqueurs_migrer_appliquer`, `matchid_appariement_csv`, `matchid_appariement_statut`, `media_enregistrer`, `notes_ajouter`, `notes_generer`, `notes_lire`, `pieces_appliquer`, `rapport_enregistrer`.
