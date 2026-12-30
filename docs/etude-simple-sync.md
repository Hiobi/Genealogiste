# Étude — coffre Obsidian distant par SimpleSync (#493)

- **Date du relevé** : 2026-12-29 (UTC).
- **Statut** : étude initiale complétée par le backend optionnel avec fusion vérifiée ; décision actuelle dans l’[ADR révisée](adr/0003-coffre-simple-sync.md).
- **Spécification** : [#493](https://github.com/Hiobi/Genealogiste/issues/493).
- **Produit identifié** : [jirkacepelka/SimpleSync](https://github.com/jirkacepelka/SimpleSync), plugin Obsidian `simplesync`, version `0.9.0` dans le manifeste lu.
- **Confirmation du mainteneur** : liens `obsidian://show-plugin?id=simplesync` et `https://github.com/jirkacepelka/SimpleSync` fournis dans cette session.
- **Révision étudiée** : `5c7b0af24316539e5397fedd209988ec3b3a8809` ; les liens de code ci-dessous sont figés sur cette révision.
- **Instance utilisateur** : aucune adresse, aucun coffre et aucun jeton privés fournis. Aucun coffre utilisateur n'a été consulté ni modifié. Une [recette complémentaire sur serveur officiel local jetable](releves-simple-sync-local.md) a depuis confirmé dix cas sur données synthétiques.

## Identification du produit

Le [registre officiel des plugins communautaires Obsidian](https://github.com/obsidianmd/obsidian-releases/blob/master/community-plugins.json) contient `simplesync`, nom **SimpleSync**, auteur Jiří Čepelka, dépôt `jirkacepelka/SimpleSync`. Son [manifeste](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/manifest.json) et son [README, section AI agents](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/README.md#ai-agents-mcp) concordent : serveur auto-hébergé et accès MCP direct aux coffres.

Les homonymes ne sont pas interchangeables : [pierrebeitz/obsidian-simple-sync](https://github.com/pierrebeitz/obsidian-simple-sync) et [devkirkir/obsidian-simple-sync-plugin](https://github.com/devkirkir/obsidian-simple-sync-plugin) décrivent des synchronisations CouchDB ; [Granola Meetings Simple Sync](https://github.com/philfreo/obsidian-granola-plugin) importe les réunions Granola dans Obsidian via le MCP de Granola. Ils ne constituent pas le contrat MCP de coffre étudié ici. L'issue #493 ne désigne pas encore explicitement un dépôt : l'identification doit être confirmée sur l'instance destinée à Genealogiste.

## Ce que les sources primaires établissent

Le [serveur MCP](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/mcp.go) utilise **Streamable HTTP**, à `/mcp`, sans état de session, avec réponses JSON. Il annonce les versions de protocole `2025-11-25`, `2025-06-18`, `2025-03-26` et `2024-11-05`. Les appels se font par `POST` ; aucun flux de notifications serveur n'est exposé par cet endpoint.

L'authentification est un **jeton Bearer** créé dans la page « AI agents », ou obtenu par OAuth. Le serveur recherche le jeton à chaque requête ; un jeton révoqué est refusé. Un jeton peut être limité à un coffre et à la lecture seule. Les droits effectifs sont aussi bornés par le rôle de l'utilisateur et ses droits sur les dossiers ([contrôles dans `tools.go`](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L195), [tests amont](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/app/mcp_test.go)).

### Outils et granularité

Contrat relevé dans [`tools.go`](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L54) ; ses parcours principaux ont ensuite été éprouvés sur une instance officielle locale jetable, puis par le véritable backend Genealogiste (voir relevé). L’instance utilisateur reste non éprouvée.

| Outil | Entrées et résultat utiles | Limite pour Genealogiste |
|---|---|---|
| `list_vaults` | Coffres accessibles et droits | Rendu textuel, pas de liste structurée contractuelle |
| `list_notes` | `vault`, `folder`, `limit` ; chemins, taille, modification | 500 par défaut, 5 000 au plus ; résultat tronqué signalé, sans curseur de pagination |
| `read_note` | `vault`, `path` ; texte entier, chemin, date et `hash` | Pas de lecture par section ; hash utile comme base de modification |
| `search_notes` | `query`, `folder`, `limit` | 20 par défaut, 100 au plus ; extraits, pas inventaire exhaustif |
| `recent_changes` | `vault`, `limit` | 30 par défaut, 500 au plus ; historique récent, pas journal incrémental exhaustif avec curseur |
| `create_note` | `path`, `content` ; crée les dossiers nécessaires | Refuse un fichier existant, y compris au moment du commit |
| `update_note` | Texte **entier**, `base_hash` facultatif | Fusion automatique en cas de base périmée ; aucun paramètre de refus strict |
| `append_to_note` | Ajout en fin de texte, création si absent | Jusqu'à cinq tentatives en concurrence ; aucun identifiant d'idempotence d'ajout |
| `move_note` | `from`, `to` | Refuse une destination existante ; ne réécrit pas les liens entrants ; deux commits distincts |
| `delete_note` | `path` | Mise à la corbeille du coffre ; pas de précondition client exposée |

Les cinq outils d'écriture ne sont pas exposés avec un jeton en lecture seule. Les résultats d'outils sont un bloc `content` de type `text` avec `isError` : aucun `structuredContent`, schéma de sortie, code métier structuré ou protocole de transaction de coffre n'est exposé ([`toolResult`](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/mcp.go#L271)). Un client devra donc vérifier strictement les formes reconnues et refuser les réponses ambiguës, plutôt que traiter un texte quelconque comme un succès.

`read_note` renvoie précisément un en-tête textuel `path: …`, `modified: …`, `hash: …`, puis une ligne vide et le contenu. C'est analysable pour une révision qualifiée, mais ce n'est pas un objet JSON de note : il faut vérifier le chemin attendu, la forme du hash et la séparation en-tête/contenu, et refuser les chemins contenant des caractères de contrôle. Les paramètres supplémentaires sont simplement décodés dans une table puis seuls les paramètres connus sont lus : envoyer arbitrairement `strict: true` ou `if_match` ne crée **aucune** précondition supplémentaire. Une capacité amont nouvelle devrait être explicitement annoncée et son contrat testé.

### Taille, chemins et transport

- Une note MCP lue ou écrite est bornée à **2 Mio** ; les lectures exigent du texte UTF-8. La requête JSON-RPC est lue avec une limite de **8 Mio** ; un lot JSON-RPC comporte au plus **50** requêtes. Ce lot n'est pas une transaction de fichiers ([`tools.go`](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L21), [`mcp.go`](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/mcp.go#L159)).
- Les chemins sont normalisés NFC et relatifs au coffre ; les segments vides, `.` et `..`, les antislashs et les chemins trop longs sont refusés par [`pathutil.Normalize`](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/pathutil/pathutil.go). La couche MCP cache les segments commençant par un point, notamment `.obsidian`, `.git` et `.trash`, et exclut plusieurs caractères non portables. Elle peut ajouter `.md` à un chemin sans extension. Genealogiste devra conserver son propre confinement et ne jamais compter sur cet ajout implicite.
- Le MCP peut écrire d'autres extensions textuelles (`.js`, `.html`, `.svg`, etc.). Le périmètre Genealogiste doit être **plus étroit : `.md` seulement** ; l'autorisation distante ne doit pas devenir une permission d'écrire du contenu exécutable ou la configuration Obsidian.
- Les seuils de débit MCP, délais du proxy, taille effective de réponse et particularités de la version déployée ne sont pas établis. Les seuils de connexion du README concernent l'authentification, pas un engagement de débit des outils.

## Point déterminant : la concurrence n'est pas un CAS strict côté MCP

Le stockage interne dispose bien d'un compare-and-swap `base_hash` ([`store/files.go`](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/store/files.go#L101)). Mais le MCP `update_note` appelle une couche de résolution automatique ([`save`](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L425)) :

1. base courante : la modification est appliquée ;
2. base périmée, modifications disjointes : le serveur **écrit le résultat fusionné** ;
3. chevauchement : le fichier courant est conservé et **une copie de conflit est créée** ; l'outil renvoie un succès textuel expliquant la copie ;
4. suppression concurrente : l'édition peut **recréer le fichier supprimé**.

Il n'existe dans le schéma lu ni `if_match` strict, ni option désactivant fusion/copie/recréation. Lire une seconde fois avant l'écriture ne ferme pas la fenêtre de concurrence. Constater une fusion après coup n'est pas un refus avant mutation. Cela ne permet pas de promettre la règle de #493 « en cas de conflit, refus, jamais d'écrasement silencieux » avec un comportement strictement identique au coffre local.

`create_note` garde en revanche une précondition de création exclusive ([implémentation](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L685)). `move_note` crée d'abord la destination puis supprime la source avec sa version connue, dans **deux commits** ; aucun lot atomique ne couvre les liens entrants ([implémentation](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L789)). Une synchronisation du renommage et de toutes les références ne peut pas être présentée comme atomique.

L'interface REST de synchronisation possède un commit par lot avec résultats par opération, mais ce n'est pas le MCP demandé, les jetons ne doivent pas être supposés interchangeables, et le stockage précise que chaque opération réussit ou échoue indépendamment. Ce n'est pas une solution de repli implicite pour contourner les limites du contrat MCP.

## Confidentialité et garanties du coffre local

Le [README, Network use and privacy](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/README.md#network-use-and-privacy) déclare un serveur auto-hébergé, aucune télémétrie et **aucun chiffrement de bout en bout** : son opérateur peut lire les notes. HTTPS protège le transport, pas le contenu contre l'administrateur du serveur. L'hébergement, les comptes autorisés, les sauvegardes et une éventuelle publication de notes restent à examiner sur l'instance choisie.

Le réglage `GENEALOGISTE_NOTES_VIVANTS=masquer` n'est pas une projection publique complète : les [notes locales](notes.md#personnes-vivantes) conservent les textes libres et les [règles de sécurité](securite.md#recherche-de-personnes-vivantes--deux-réglages) documentent notamment les titres de sources et courriers pouvant nommer un vivant. Copier le coffre, même avec ce réglage, ne prouve donc pas l'absence de données de vivants à l'envoi.

La recommandation initiale réservait le premier lot à une projection réduite. L’ADR révisée retient désormais le transfert des Markdown du préfixe, courrier et texte libre compris, sous accord explicite ; elle maintient le refus de `complet` et exclut pièces et médias binaires. Le masquage des fiches ne constitue toujours pas une anonymisation du texte libre. Les chaînes reçues du coffre restent des données non fiables : elles ne choisissent ni hôte, ni outil, ni chemin local, ni consigne d'exécution.

| Garantie actuelle | État avec le MCP étudié |
|---|---|
| Coffre local par défaut | À conserver sans connexion ni nouvelle configuration obligatoire |
| Idempotence de génération | Possible en comparant texte et hash ; un ajout à résultat incertain ne doit pas être rejoué aveuglément |
| Sections et propriétés manuelles conservées | Transformation existante réutilisable sur un texte lu ; précondition stricte à l'écriture manquante |
| Refus si note préexistante non reconnue ou collision | Vérification locale et `create_note` exclusif possibles ; les erreurs ambiguës doivent bloquer |
| Refus des liens symboliques | Pas d'objet lien symbolique dans le contrat MCP ; les garanties du stockage physique distant ne sont pas observables par ces outils |
| Renommage avec liens entrants cohérents | Non fourni ; inventaire potentiellement tronqué et mutations multiples non atomiques |
| Répertoire additif, boîte de courrier inerte | Transformations locales réutilisées dans une session distante ; synchronisation Markdown sous accord de transfert, binaires locaux |
| Régénération automatique après `arbre_appliquer` | Opt-in `SIMPLE_SYNC_AUTO=oui` distinct ; erreurs de notes rapportées séparément de la transaction d’arbre |

## Architecture retenue après révision de la décision

L'étude initiale recommandait une qualification seule, puis éventuellement lecture et création exclusive,
faute de CAS strict. Le mainteneur a ensuite demandé un backend complet adoptant le contrat réel de
SimpleSync : cette révision remplace la restriction initiale, sans inventer une précondition atomique.

Le serveur Genealogiste devient client MCP. Une session matérialise les Markdown du préfixe dédié dans
un staging privé, puis réconcilie les seuls fichiers nouveaux ou modifiés. Les parcours notes, courrier,
répertoire et contexte utilisent ce même cadre ; les appels automatiques ouvrent leur propre session
sans verrou englobant l'attente de la transaction d'arbre. Le local reste le défaut, sans configuration
supplémentaire ; aucun coffre local n'est importé automatiquement.

Les modifications utilisent toujours l'empreinte lue et une vérification par relecture. Une fusion disjointe
vérifiée est signalée ; une copie de conflit ou une réponse perdue conserve une intention durable et bloque
les écritures suivantes jusqu'à résolution explicite. `notes_synchronisation` donne l'état, vérifie le
contenu ou archive explicitement une intention. Aucun rejeu automatique d'une mutation incertaine.
L'édition peut gagner sur une suppression simultanée, comme le prévoit SimpleSync ; un lot multi-fichiers
peut réussir partiellement. Aucun CAS strict ni renommage atomique global n'est annoncé.

Nouvelles fiches aux noms stables fondés sur les identifiants ; anciens noms reconnus conservés.
Pas de renommage ou suppression distante automatique, ni appel `append_to_note`. Les pièces et binaires,
le kit non Markdown, l'arbre et les JSON d'enquête restent locaux. Le staging n'est pas un miroir diffusant
silencieusement le coffre de l'utilisateur : le mode, le coffre, le préfixe et l'accord de transfert sont
explicites, et la génération automatique possède un opt-in distinct.

La configuration est documentée dans [notes.md](notes.md#coffre-distant-simplesync-493), la décision dans
l'[ADR 0003 révisée](adr/0003-coffre-simple-sync.md). Les variables privées sont lues par le module de
transport ; le jeton ne figure pas dans `Config`. Le numéro de version sera fixé à la publication (les
0.45.0 et 0.45.1 sont sorties entre-temps avec un autre contenu) ; ce document n'annonce aucune publication.

## Recette restant à effectuer

Sur un coffre synthétique autorisé : lecture seule et droits d'écriture ; révocation ; dépassements de taille ; liste de plus de 5 000 notes ; NFC et collisions de casse ; création concurrente ; modification disjointe, chevauchante et suppression concurrente ; interruption après écriture avant réponse ; déplacement avec destination créée entre-temps et modification de la source ; relecture des liens entrants ; absence de secret dans toutes les sorties ; aucune transmission de donnée familiale réelle.

**Vérifié lors de l'étude documentaire** : lecture de l'index officiel Obsidian, du README, du manifeste, du code MCP, du stockage CAS et des tests amont sur la révision indiquée. Une [recette complémentaire](releves-simple-sync-local.md) a ensuite exécuté le serveur officiel jetable et validé dix cas sur données synthétiques ; elle ne constitue pas l'exécution exhaustive des tests amont. Le mainteneur a confirmé le produit. **Inconnu** : URL, version déployée, politiques d'accès et contraintes d'exploitation de son instance privée.


## Complément : recette du backend implémenté

Le véritable `Client` et `NotesDistantes` ont été exercés contre le serveur officiel local : inventaire
vide dans un préfixe dédié, lecture d'une absence, création, modification, copie de conflit reconnue,
génération ciblée `I1`, idempotence, lecture, ajout et texte manuel conservé. Un conflit introduit entre
lecture et écriture est visible dans les erreurs et l'intention durable de `NotesDistantes`.
Onze groupes expérimentaux sont validés au total ; détail dans le [relevé](releves-simple-sync-local.md).
Le transport contrôlé du harnais remappe une URL HTTPS logique vers HTTP loopback : **TLS n'est pas
éprouvé dans cette recette** ; le code produit conserve la vérification TLS. Aucune installation privée
ni donnée familiale réelle n'a été utilisée.
