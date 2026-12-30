# ADR 0003 — Accès au coffre par SimpleSync

- **Date** : 2026-12-29 (UTC).
- **Statut** : révisée. Les sections « Décision initiale » à « Conditions de poursuite » décrivent le premier lot (qualification seule) et sont remplacées par la section « Révision » ; seule cette dernière décrit le code livré.
- **Issue** : [#493](https://github.com/Hiobi/Genealogiste/issues/493).
- **Sources** : [étude et références primaires figées](../etude-simple-sync.md).
- **Recette** : [serveur officiel local jetable](../releves-simple-sync-local.md), dix cas validés sur données synthétiques.

## Contexte

Le mainteneur demande l'étude, puis l'implémentation de Simple Sync, configurable dans `.env`,
avant de préparer une version. Le coffre local doit rester le défaut. L'intégration concerne les notes
Markdown ; ni l'arbre, ni les binaires, ni les états JSON des enquêtes ne changent de stockage.

Le produit correspondant au besoin est `jirkacepelka/SimpleSync`, version source 0.9.0,
révision `5c7b0af24316539e5397fedd209988ec3b3a8809`. L'instance de l'utilisateur n'est pas encore
identifiée. Le MCP expose la lecture et des mutations, mais `update_note(base_hash)` fusionne,
crée des copies de conflit ou recrée une note supprimée. Aucun mode de comparaison stricte n'est
exposé. Un renommage et la modification des liens entrants ne constituent pas une transaction.

## Décision initiale (lot de qualification, remplacée)

1. **Implémenter d'abord la qualification de connexion**, configurable dans `.env` et accessible par
   `diagnostic`. Elle ne réalise que `initialize`, la notification d'initialisation et `tools/list` :
   aucun contenu, nom de note ou inventaire de coffres n'est demandé. Le résultat ne révèle que
   la présence des réglages et des capacités connues, jamais les secrets ou les textes du serveur.
2. **Conserver intégralement le stockage local.** Aucune variable SimpleSync n'active un backend
   distant, un miroir, une synchronisation, une génération automatique distante ou un repli vers un
   autre coffre. Le diagnostic annonce explicitement que l'écriture distante reste indisponible.
3. **Ne pas écrire de faux CAS côté client.** Deux lectures successives, un argument `strict` ignoré
   par le serveur ou la détection d'une fusion après écriture ne remplacent pas une précondition
   atomique. Aucune des cinq mutations MCP n'est appelée dans ce lot, même `create_note` : la
   projection sortante et la politique des vivants doivent aussi être qualifiées.
4. **Préparer le contrat de stockage avant le backend complet.** L'interface devra lire un contenu
   avec sa révision, créer exclusivement et appliquer des changements conditionnés aux révisions.
   Toutes les écritures concernées devront y passer, notamment courrier, répertoire et liens entrants.
   Le kit non Markdown et les notes compagnons des pièces restent locaux. Un faux `Path` distant
   et un miroir intégral envoyé après coup sont écartés.

## Réglages du lot de qualification (historique)

Réglages facultatifs dans le `.env` déjà chargé par Genealogiste :

- `GENEALOGISTE_SIMPLE_SYNC_URL` : endpoint HTTPS `/mcp`, sans identifiants, paramètres ni fragment ;
- `GENEALOGISTE_SIMPLE_SYNC_JETON` : jeton dédié, de préférence en lecture seule ;
- `GENEALOGISTE_SIMPLE_SYNC_COFFRE` et `GENEALOGISTE_SIMPLE_SYNC_PREFIXE` : réservés au périmètre
  futur, contrôlés localement mais jamais envoyés par la qualification ;
- hôte (ou hôte:port) déclaré dans `GENEALOGISTE_HOTES_AUTORISES`, même pour un hôte public.

Ces valeurs sont lues par un seul module, hors `Config`. Sans URL, aucune connexion SimpleSync.
Les erreurs ne reprennent aucune valeur reçue ni aucun corps de réponse. TLS est vérifié,
les redirections sont refusées, les tailles, délais, pages et nombres d'outils sont bornés.
Une panne de ce service facultatif est rapportée sans casser les notes locales.

## Vivants, permissions et garanties (lot de qualification, historique)

Aucune donnée du coffre, aucune personne et aucun texte de l'arbre ne sont transmis dans ce lot.
Le diagnostic conserve sa classe actuelle ; les permissions des outils `notes_*` ne changent pas.
L'activation future des écritures devra refuser initialement `NOTES_VIVANTS=complet` et définir une
projection sortante : `masquer` ne supprime pas les identités du texte libre, des sources et du courrier.
L'opérateur SimpleSync peut lire le serveur : aucun chiffrement de bout en bout n'est annoncé.

Les garanties du coffre local restent tenues par le code existant. **Aucune garantie de génération,
mise à jour, renommage ou sauvegarde d'un coffre distant n'est promise par ce premier lot.**

## Conditions de poursuite (levées par la révision)

- Le contrat de l'instance officielle jetable a été relevé sur données synthétiques. Qualifier encore la
  version et les droits de l'instance destinée à l'utilisateur lorsqu'elle sera configurée.
- Disposer d'une mutation conditionnelle stricte annoncée explicitement et testée côté serveur,
  ainsi que d'un contrat de lot/renommage suffisant, ou décider explicitement d'un périmètre réduit.
- Migrer progressivement les accès directs au coffre derrière l'interface et vérifier les contrats
  local/faux distant : idempotence, contenus manuels, concurrence, Unicode, chemins, erreurs partielles,
  confidentialité et génération différée.

Le lot de qualification ne ferme pas #493. Ne pas annoncer une intégration complète ni préparer
une version « Obsidian distant » tant que ces conditions ne sont pas remplies.

## Révision — backend distant avec fusion vérifiée

Décision révisée : le backend distant complet est retenu, avec résolution des conflits. Cette décision remplace le blocage
du backend complet ci-dessus : le distant adopte les garanties réelles de SimpleSync, sans prétendre
les rendre identiques à un stockage local ou à une transaction atomique de coffre.

- Mode local inchangé par défaut ; `GENEALOGISTE_NOTES_BACKEND=simple_sync` sélectionne le distant.
  L'URL, le jeton, le coffre et un préfixe dédié sont configurés dans `.env`. Un accord de transfert
  explicite couvre aussi le texte libre et les courriers : le masquage des fiches ne les anonymise pas.
  `NOTES_VIVANTS=complet` reste refusé au premier lot. Les envois automatiques ont leur propre opt-in.
- Une session matérialise les Markdown du préfixe dans un espace privé dédié sous les données,
  avec leurs contenus et empreintes d'origine. Elle réutilise les transformations conservatrices des
  notes locales et ne publie que les Markdown nouveaux ou effectivement modifiés. Ce n'est jamais
  une importation automatique du coffre local configuré par `NOTES_DIR`.
- Une modification transmet toujours l'empreinte lue. La réponse est analysée puis relue : sauvegarde
  vérifiée, fusion concurrente vérifiée et conflit sont trois résultats distincts. Un chevauchement
  laisse la version distante courante intacte et place la proposition dans la copie créée par le
  serveur ; cette situation est une erreur visible à résoudre, pas un succès de génération.
- L'intention locale est conservée durablement avant toute mutation. Après une réponse perdue,
  aucun rejeu automatique : une relecture prouvant exactement le contenu voulu peut confirmer
  l'enregistrement ; sinon le chemin reste indéterminé ou en conflit jusqu'à résolution explicite.
  Ni `append_to_note`, ni suppression distante automatique ne sont utilisés.
- Les nouvelles fiches de personnes, familles et sources ont des noms stables fondés sur leurs
  identifiants. Les noms existants reconnus sont conservés. Une disparition locale ne supprime pas
  une note distante ; elle est signalée comme une suppression manuelle à effectuer après relecture.
  Les lots multi-fichiers peuvent réussir partiellement, avec le détail de chaque erreur.
- La règle serveur « l'édition gagne sur une suppression simultanée » est acceptée explicitement :
  le client ne peut pas distinguer cette restauration d'un enregistrement normal. Aucun CAS strict
  ni renommage atomique global n'est annoncé. Les modifications disjointes peuvent être fusionnées.
- Les accès directs des outils de notes, courrier, répertoire et vérification de contexte passent par
  la session distante. Le worker de régénération ouvre sa propre session : aucun verrou de coffre
  n'est tenu pendant l'attente de `arbre_appliquer`, afin d'éviter un interblocage.
- Binaires, pièces jointes, kit non Markdown, arbre et JSON d'enquête restent dans les stockages locaux
  prévus. Les ressources locales ne sont jamais téléversées par ce canal. Le kit Obsidian distant
  complet n'est pas proposé. Une sauvegarde de l'arbre ne vaut pas sauvegarde du serveur SimpleSync.

Les erreurs, fusions, conflits et suppressions différées doivent remonter dans le résultat des outils
et le suivi de génération automatique. Les secrets restent lus uniquement par le module de transport,
hors `Config`, avec hôte déclaré, TLS vérifié, limites de taille/inventaire et aucune redirection.
L'acceptation est vérifiée sur un faux serveur et sur une instance officielle synthétique, notamment
pour les conflits, les réponses perdues, les créations concurrentes et l'absence de régression locale.
