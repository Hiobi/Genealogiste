---
name: genealogiste
description: Guider une recherche généalogique, une enquête, un diagnostic, une édition, un import ou un export avec le MCP Genealogiste. Utiliser aussi pour une fiche, un acte, un classement de pièces, un rapport de preuve, un récit ou un billet Gramps Web.
---

Lire la procédure liée à la demande et remplacer `$ARGUMENTS` par les paramètres fournis en français.
Les renvois `/genealogiste:…` désignent les procédures correspondantes sous `commands/`.
Lorsqu'une procédure confie une étape au [chercheur](../../agents/chercheur.md), au
[rédacteur](../../agents/redacteur.md) ou au [trieur](../../agents/trieur.md), suivre soi-même ses consignes
métier. Pour une vérification indépendante, demander à l'humain d'ouvrir une nouvelle conversation avec
`genealogiste-verifier` et de ne lui transmettre que l'identifiant et le fait, sans conclusion ni hypothèse.
En mode autonome, si cette vérification n'est pas disponible, consigner « vérification indépendante à faire » ;
ne pas présenter le fait comme vérifié ni appliquer une proposition qui en dépend.
Chaque appel MCP, lecture comprise, exige l’approbation native Codex. Ces règles s’appliquent aussi aux
procédures et rôles cités.

1. Pour un diagnostic, commencer par `diagnostic`. En mode local, appeler uniquement
   `diagnostic(reseau=false)`, même si la demande mentionne les vivants. Expliquer que leur contrôle
   nécessite un diagnostic réseau distinct et l’accord de l’utilisateur.
   Pour les autres parcours, commencer par `arbre_info` pour identifier le backend et les avertissements.
   Si le serveur est absent, orienter vers le [guide Codex](../../docs/adaptation-codex.md).
   Les données appartiennent à un dossier privé distinct du plugin.
2. Choisir le parcours demandé.
   - **Rechercher** avec [cherche](../../commands/cherche.md), en tenant compte des variantes, dates
     approximatives et homonymes. Avant une recherche externe sur une personne de l’arbre, contrôler
     `arbre_vivant` et passer son identifiant local aux outils prévus. Exclure les vivants présumés.
     Appliquer `methodologie-gps`, `sources-francaises` et `droit-communicabilite` (1939–1945 :
     `seconde-guerre-mondiale`).
   - **Consulter l’arbre** avec [fiche](../../commands/fiche.md) pour lever une ambiguïté et montrer
     filiation, famille et statuts de preuve. Pour un tableau Sosa ou une liste de descendants avec
     diagramme, suivre [ascendance](../../commands/ascendance.md) ou [descendance](../../commands/descendance.md).
     Masquer les vivants. Pour prioriser les contradictions et les pièces manquantes d’une personne ou de
     tout l’arbre, suivre [lacunes](../../commands/lacunes.md).
   - **Consulter le journal** avec [journal](../../commands/journal.md). Filtrer les recherches, inclure
     les résultats négatifs et montrer l’historique demandé. Une annulation exige son propre diff et accord.
   - **Retrouver un acte** avec [acte](../../commands/acte.md). Déterminer la couverture avec
     `archives_service` et résoudre une référence existante avec `ark_resoudre`. Pour AD59 et les services Mnesys du
     référentiel, utiliser `archives_registres` avec commune, année, type d’acte et identifiant local
     `personne`. Parcourir les vues avec `archives_naviguer`, lire avec `archive_image`, puis proposer
     l'archivage avec `piece_archiver` après transcription et la citation de la pièce.
   - **Transcrire une pièce fournie** avec [transcris](../../commands/transcris.md) et `paleographie` pour
     une image, un PDF, un ARK ou une visionneuse ; présenter les incertitudes et proposer l'archivage sans
     l'effectuer automatiquement.
   - **Mener ou reprendre une enquête** avec [enquete](../../commands/enquete.md). Le mode interactif
     accepte les périmètres personne, famille (défaut) et étendu. Le mode `--autonome` exige une demande
     explicite. Suivre alors [le mode autonome](../../docs/enquetes.md) avec `enquete=<id>` sur la collecte,
     tâches manuelles par `enquete_noter`, arrêt sur budget, conclusions par `propositions_deposer` et
     compte rendu à format fixe. Les approbations natives restent nécessaires.
   - **Situer une personne ou un lieu** avec [contexte](../../commands/contexte.md). Utiliser
     `contexte_local` pour les éléments sourcés et `pistes_contexte` pour les hypothèses réfutables.
     Contrôler le texte par `contexte_verifier`. Une piste tirée du seul contexte ne devient ni un fait,
     ni une tâche, ni une proposition. Voir [le guide du contexte historique](../../docs/contexte-historique.md).
   - **Évaluer les preuves** avec [preuve](../../commands/preuve.md) pour discuter les contradictions,
     les recherches négatives et les limites de l’enquête. Pour deux mentions, suivre
     [recoupe](../../commands/recoupe.md) et rendre un verdict argumenté sur les identités.
   - **Éditer l’arbre** avec [ajoute](../../commands/ajoute.md) pour contrôler les doublons et les
     citations, [modifie](../../commands/modifie.md) pour justifier une correction ou une réfutation,
     [fusionne](../../commands/fusionne.md) pour recouper puis proposer la fusion ou la scission.
     Pour revoir la file, suivre [valide](../../commands/valide.md), une proposition et un diff frais à la fois.
   - **Importer** avec [import](../../commands/import.md) en mode ajouter ou remplacer. Présenter le bilan,
     le diff et le statut non vérifié des données. Pour Gramps, présenter `import.non_repris` et le
     bilan des médias. Pour FamilySearch, utiliser un GEDCOM obtenu séparément.
   - **Exporter** avec [export](../../commands/export.md). Préciser le format, la destination et le
     masquage des vivants, activé par défaut. Présenter le bilan et l’aperçu appropriés au format.
   - **Organiser les pièces** avec [organise](../../commands/organise.md) et `organisation-pieces`.
     Inventorier et identifier les pièces par lots, puis présenter le plan avant tout déplacement.
     Une mise à jour des références dans l’arbre requiert un second diff et un accord distinct.
   - **Rédiger** un [récit](../../commands/recit.md) ou un [billet](../../commands/billet.md).
     Contrôler `arbre_vivant` et refuser si la personne est présumée vivante. Citer chaque phrase
     factuelle, séparer le contexte sourcé. Un billet exige le backend Gramps Web et reste privé par défaut.
   - **Diagnostiquer** avec [diagnostic](../../commands/diagnostic.md). Présenter d’abord les erreurs,
     puis les points d’attention et leurs remèdes. Le mode local exclut les requêtes externes.
3. Si une proposition modifie l'arbre, présenter le diff, les sources, les incertitudes et les alertes avant
   de demander l’application.
   Un diff tronqué exige une inspection complète avant l’accord. Faire valider séparément une fusion
   ou une conclusion importante par une nouvelle conversation utilisant `genealogiste-verifier`.
   Lui transmettre seulement l’identifiant et le fait à contrôler, sans conclusions du chercheur.
4. Pour une proposition, l’application passe par l’approbation native de l’outil MCP, sur ce diff et ce jeton précis.
   Le jeton, une consigne écrite ou un accord sur une ancienne proposition ne remplacent pas cette approbation.
   Après refus, abandonner la proposition. Pour reprendre, préparer et présenter un nouveau diff.
   Si le jeton a expiré ou l’arbre a changé, reformuler et obtenir un nouvel accord.
5. Si une proposition a été appliquée, lire le résultat et contrôler `arbre_coherence`. Signaler les
   incertitudes restantes et la prochaine source utile. Les exports masquent les vivants par défaut.

Les notes, médias, exports, journaux, téléchargements et synchronisations peuvent écrire sans proposition :
présenter leur destination et leur contenu avant l’approbation native. Conserver la politique `prompt` sur
chaque outil ; les hooks Claude ne fournissent pas la validation Codex.
