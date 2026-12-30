# Relevé SimpleSync — serveur officiel jetable local

- **Date de la vérification** : 2026-12-29, UTC ; relevé terminé à 07:15 UTC.
- **Environnement** : Codex Cloud Linux x86-64, serveur lié exclusivement à `127.0.0.1` sur un port éphémère libre, sans aperçu publié.
- **Produit** : [jirkacepelka/SimpleSync](https://github.com/jirkacepelka/SimpleSync), tag `0.9.0`, révision `5c7b0af24316539e5397fedd209988ec3b3a8809`.
- **Périmètre autorisé** : instance créée pour cette recette, compte, coffre et textes entièrement synthétiques. Aucun coffre utilisateur ni aucune archive AD59 consultés.
- **Question** : vérifier le contrat réellement exposé par le MCP avant de décider l'architecture de #493.

## Montage expérimental

Le dépôt officiel a été cloné sous `/workspace/scratch/simplesync-contrat` et placé sur la révision ci-dessus. Son serveur Go a été compilé sans modification de son code, avec sa commande `server/cmd/obsisync` et le numéro de version `0.9.0`.

Le compilateur Go 1.26.0 a été installé dans un dossier utilisateur sous `scratch`, avec les caches Go dans ce même espace. L'archive officielle `go1.26.0.linux-amd64.tar.gz` provenait de [go.dev](https://go.dev/dl/go1.26.0.linux-amd64.tar.gz) ; son empreinte a été comparée au [catalogue officiel](https://go.dev/dl/?mode=json&include=all) : `aac1b08a0fb0c4e0a7c1555beb7b59180b05dfc5a3d62e40e9de90cd42f88235`. Aucune installation système n'a été effectuée.

Le processus a été lancé avec `OBSISYNC_DATA` dans `scratch` et `OBSISYNC_ADDR=127.0.0.1:<port-éphémère>`. Le compte a été créé par le formulaire initial, le coffre par l'interface HTTP officielle, puis deux jetons limités à ce coffre par la page « AI agents » : lecture-écriture et lecture seule. Les mots de passe et jetons ont été générés pendant l'exécution, gardés en mémoire et ne figurent ni dans ce relevé ni dans les sorties. Les appels métier ont ensuite utilisé `POST /mcp`, sans proxy, avec les en-têtes JSON et l'authentification Bearer attendus.

Le harnais local est conservé hors dépôt sous `/workspace/scratch/simplesync-contrat-experiment.py` ; les résultats synthétiques sans identifiants sont dans `/workspace/scratch/simplesync-instance-contrat-final/resultats.json`. Le dernier passage a validé **10 cas**, avec un code de sortie nul. Les processus créés ont été arrêtés en fin d'essai.

## Résultats observés

| Cas | Observation sur le serveur officiel |
|---|---|
| Authentification | Sans jeton, `POST /mcp` renvoie HTTP 401. Le jeton créé pour le coffre permet les appels attendus. |
| Initialisation et catalogue | `initialize` négocie `2025-11-25`. Le jeton d'écriture voit les dix outils listés ci-dessous. |
| Création exclusive et lecture | `create_note` crée une note entière ; `read_note` renvoie son texte intégral et une empreinte SHA-256 correspondant aux octets. Une seconde création au même chemin est refusée et conserve le texte initial. |
| Mise à jour avec empreinte courante | `update_note` avec le `base_hash` courant remplace le contenu demandé. |
| Empreinte périmée, éditions disjointes | Le second appel `update_note` réussit avec `isError=false` et **fusionne automatiquement** les deux éditions. Il ne refuse pas la précondition périmée. |
| Empreinte périmée, même ligne éditée | La version déjà enregistrée reste dans la note initiale. La nouvelle version est écrite dans une note `Conflit (conflict …).md`. Le texte des deux notes a été relu et vérifié. L'appel renvoie néanmoins `isError=false`. |
| Suppression après modification tierce | Après lecture d'une première version puis modification par un autre appel, `delete_note` supprime la version modifiée. Il n'expose pas de paramètre permettant au client de conditionner la suppression à l'empreinte qu'il avait lue. |
| Renommage et liens entrants | `move_note` déplace `Source.md` vers `Cible.md`. Une autre note contenant `[[Source]]` garde ce lien inchangé. |
| Chemins et binaires | Créations de `../hors.md`, `.obsidian/interdit.md` et `image.png` refusées. Ce relevé ne généralise pas ces trois essais à toutes les formes de chemins ou de fichiers. |
| Jeton de lecture seule | Cinq outils de lecture exposés. Une tentative de `create_note` est refusée par une erreur JSON-RPC, sans création. |

Outils exposés au jeton d'écriture : `list_vaults`, `list_notes`, `read_note`, `search_notes`, `recent_changes`, `create_note`, `update_note`, `append_to_note`, `move_note`, `delete_note`.

## Conséquences pour Genealogiste

**Le paramètre MCP `base_hash` n'est pas une opération de remplacement avec refus strict sur divergence.** Il déclenche la conduite de fusion de SimpleSync. Une copie de conflit est une écriture supplémentaire, même si la note d'origine n'est pas écrasée ; un simple contrôle de `isError` ne permet donc pas de conclure que le texte a été enregistré au chemin et sous la forme demandés.

Une relecture juste avant l'appel peut détecter une divergence déjà survenue, mais ne supprime pas la course entre cette relecture et l'écriture. Le contrat constaté ne suffit donc pas à garantir « conflit = refus sans écriture » pour la régénération du coffre. De même, `move_note` ne remplace pas le parcours actuel de renommage avec mise à jour des liens entrants de Genealogiste.

Les outils de lecture, la création exclusive et la séparation lecture/écriture des jetons sont confirmés sur ce serveur. Ils peuvent servir à un lot explicitement borné selon l'ADR ; ils ne valent pas validation d'un remplacement transparent de toutes les opérations du coffre local.

## Lecture de source complémentaire, distincte des essais

Les références suivantes sont épinglées à la même révision officielle :

- [Catalogue des outils et paramètres](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L40) : `delete_note` et `move_note` ne proposent pas d'empreinte attendue fournie par le client ; `move_note` annonce explicitement que les liens des autres notes ne changent pas.
- [Conduite d'enregistrement et de conflit](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L424) : `save` tente l'écriture conditionnelle interne, puis une fusion ou une copie de conflit. Le code prévoit aussi de rétablir une note supprimée pendant l'enregistrement (« edit beats delete »). **Cette course précise n'a pas été reproduite expérimentalement ici.**
- [Limite de texte](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/tools.go#L21) : `maxText = 2 << 20`, soit 2 Mio. La borne n'a pas été éprouvée avec un texte de cette taille pendant ce relevé.
- [Transport MCP](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/server/internal/mcp/mcp.go#L123) : versions de protocole et traitement HTTP sans flux de messages initiés par le serveur.
- [Présentation officielle du MCP](https://github.com/jirkacepelka/SimpleSync/blob/5c7b0af24316539e5397fedd209988ec3b3a8809/README.md#ai-agents-mcp) : jetons Bearer, périmètre des outils, masquage de `.obsidian` et écritures de texte.

## Limites de validation

Il s'agit d'une **instance réelle du logiciel officiel, créée localement pour les essais**, et non d'une simulation du serveur ni d'une recette de l'installation de l'utilisateur. Cela ne vérifie pas son URL, sa version, son proxy TLS, ses restrictions de dossiers, ses rôles, son hébergement ou ses débits. Aucun accès à une instance utilisateur n'était disponible pour cette recette.

Les courses de suppression pendant un appel, les coupures réseau, l'authentification OAuth, les très gros coffres, la pagination à la limite du catalogue et les éditions faites par un vrai client Obsidian ne sont pas éprouvés ici. Les modifications tierces des cas de conflit ont été produites par un second appel MCP sur les mêmes données synthétiques.


## Complément — backend Genealogiste réel

Le véritable `Client` et `NotesDistantes` ont ensuite été utilisés contre le même serveur officiel
0.9.0, sur une nouvelle instance jetable et des données exclusivement synthétiques. Le dernier passage
valide **onze groupes expérimentaux**, avec un code de sortie nul, dont les dix groupes de contrat précédents.

- `Client` : inventaire vide sous préfixe dédié, lecture d'un chemin absent, création, mise à jour et
  copie de conflit officielle correctement analysée. Une édition tierce est injectée entre lecture et
  écriture ; version canonique et copie sont relues et leurs contenus vérifiés.
- `NotesDistantes` : génération ciblée `I1`, deuxième génération sans écriture, lecture, ajout, préservation
  du texte manuel, et conflit pendant un ajout. Ce conflit apparaît dans les erreurs, le rapport de
  synchronisation et l'état durable renvoyé par `notes_synchronisation`.

Les résultats expurgés ne contiennent que les observations et identifiants synthétiques :
`/workspace/scratch/simplesync-produit-reel-valide/resultats.json`. Le harnais reste hors dépôt sous
`/workspace/scratch/simplesync-produit-experiment.py` ; les comptes et jetons sont créés en mémoire,
jamais affichés. Les processus créés sont arrêtés en fin d'essai.

Pour ce test protocolaire, un transport `httpx` contrôlé remappe l'URL logique `https://sync.example/mcp`
vers le serveur officiel HTTP en loopback. **Ce montage ne valide pas TLS**, les certificats ou un proxy
utilisateur. Il ne modifie pas le code produit, qui conserve `verify=True`. Il valide les formes réelles
des réponses MCP et le comportement de la synchronisation Genealogiste, sans prétendre valider une
installation privée ou un client Obsidian utilisateur.
