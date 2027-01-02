# Sécurité du serveur MCP

Garanties appliquées par le code, indépendamment des consignes données aux agents. Les hooks Claude Code
(`hooks/hooks.json`) ajoutent une confirmation humaine, mais ne s'exécutent pas pour un client MCP tiers :
les protections ci-dessous valent pour tout client.

## Fichiers : rien hors du répertoire de données

Module `chemins.py` (#41, #51). Les chemins sont résolus (liens symboliques compris) **avant** contrôle.

| Outil | Règle |
|---|---|
| `media_enregistrer(chemin, nom)` | `nom` = nom de fichier simple (ni `/`, ni `\`, ni `..`) ; copie confinée à `<données>/medias/` ; un fichier existant au contenu différent n'est pas écrasé (même contenu : sans effet). `chemin` (fichier source) est libre : l'outil n'est pas en lecture seule et demande confirmation. |
| `matchid_appariement_statut(job, sortie)` | `sortie` facultative : fichier `.csv` du répertoire de données (chemin relatif à celui-ci, ou absolu à l'intérieur), hors `.git`. `arbre.ged`, `journal.jsonl` et les autres fichiers internes sont donc inatteignables. Contrôle fait avant l'appel réseau. |
| Envoi des médias vers Gramps Web | Le fichier d'un média est cherché sous le répertoire des données puis, avec `GENEALOGISTE_MEDIA_DIR`, sous le répertoire des médias et l'arborescence des pièces (vault) : un chemin relatif est essayé contre chacune de ces racines, un chemin absolu doit s'y trouver. Un chemin qui sort de toutes (absolu ailleurs, traversant `../`, lien symbolique sortant) n'est jamais lu ; il est listé comme « hors du répertoire de données, refusé ». Un chemin relatif présent sous deux racines avec des contenus différents n'est ni lu ni envoyé (« Chemin ambigu », #193 ; règle dans `docs/operations.md`). |
| `ajouter_media`, `modifier_media`, `gramps_relocaliser_medias` (propositions) | Même confinement (données, répertoire des médias, arborescence des pièces) : un chemin local hors de ces racines ou introuvable fait refuser la proposition ; une URL distante est gardée sans être lue. |
| `arbre_exporter("gramps", chemin_base_medias=…)` (#280) | Chemin de base des médias écrit dans `<mediapath>` **seulement à la demande** : il s'agit d'un chemin de la machine de l'utilisateur, donnée personnelle. Par défaut aucun `<mediapath>` ; refusé avec `masquer_vivants=True` (export public) et pour `gpkg` (Gramps ignore le `<mediapath>` d'un paquet). Validé : absolu (`/…`, `C:\…`, `\\serveur\…`), sans `..`, caractère de contrôle ni accolade (Gramps applique `str.format` au chemin). Les médias exportés ne sont relatifs à cette base que s'ils sont résolus par la règle commune sous l'arborescence des pièces ; les autres gardent leur chemin et sont listés par identifiant. |
| `arbre_exporter`, export public (`masquer_vivants=True`, #280 Gramps, #307 GEDCOM) | Aucun chemin absolu de ce poste dans le fichier, par une règle commune (`export/chemins_medias.py`) : un chemin de média absolu (`/home/…`, `~`, `C:\…`, UNC) ou sortant (`..`) est **réduit à son nom de fichier** (`<file src>` et attribut `Genealogiste-Fichier` / `Sosa-Fichier` en Gramps XML ; `FILE` en GEDCOM 7 et 5.5.1) ; un chemin relatif sans `..` et une adresse web (`://`) restent ; le résultat dit `chemins_absolus_reduits` (nombre et identifiants de médias, jamais un chemin). Pour `gpkg`, `preparer_gpkg` ne laisse déjà que le nom des médias non empaquetés. GeneWeb, fiche, Mermaid et SVG n'écrivent aucun chemin de média. **Garde-fou, tous formats textuels** : l'export est refusé, rien n'écrit, si le répertoire personnel ou le répertoire de données de ce poste figure dans le *contenu* (le chemin de sortie n'en fait pas partie). Il protège aussi les champs en texte libre qu'on ne peut pas réduire mécaniquement (titre de média, URL de source ou de dépôt, note) : un chemin qui s'y glisse bloque l'export au lieu d'être réécrit. `masquer_vivants=False` (export privé), miroir Git du mode gramps et `gramps_tirer` : inchangés (le chemin reste tel qu'enregistré). |
| `arbre_importer_gedcom` sur un fichier Gramps : `<mediapath>` (#280) | Le chemin de base d'un fichier tiers est une **donnée non fiable** : rapporté (nettoyé, 300 caractères au plus), **jamais joint à un chemin de média, jamais lu, jamais écrit dans la configuration**. La résolution des chemins des médias du fichier (`import.medias.resolution`) passe par la seule règle commune (`chemins.localiser`) : un `<mediapath>` `/etc`, `..` ou une variable ne fait lire aucun fichier ; un chemin absolu ou traversant hors des racines est compté « hors_racines ». |
| `diagnostic` : `medias_chemins` / `gramps_medias_chemins` (#280) | Même règle commune : aucune sortie des racines autorisées, aucun contenu lu hors du contrôle d'ambiguïté de `localiser`, 2 000 médias examinés au plus. Comptes par cause et identifiants `gramps_id` en échantillon : ni titre, ni nom de personne, ni chemin dans la sortie. |
| `arbre_importer_gedcom` sur un fichier Gramps (#269) | Format reconnu au contenu. **XML** : analyseur expat de la bibliothèque standard (aucune dépendance ajoutée) ; DTD interne, déclaration d'entité (générale, paramètre, non analysée), entité externe et notation refusées avant toute expansion (bombe d'entités, lecture de fichier ou requête réseau impossibles) ; le DOCTYPE externe de Gramps n'est jamais résolu ; XML décompressé borné à 512 Mio, décompression gzip arrêtée à la limite ; espace de noms étranger, préfixe, élément ou attribut inconnu : refus. **Paquet `.gpkg`** : membres inspectés avant toute écriture ; seuls des fichiers réguliers (lien symbolique ou physique, périphérique, FIFO : refus du paquet entier) ; noms relatifs sans `..`, composant caché (`.env`), antislash, NUL ni lecteur, uniques, un seul `data.gramps` ; 100 000 membres, 2 Gio par membre et 8 Gio au total au plus. Les médias sont copiés dans une zone d'attente **neuve** `<données>/imports/gramps/<nom>-<horodatage>/` (création exclusive, jamais d'écrasement, chemin final revérifié sous la zone), retirée si la lecture échoue ; jamais dans le vault ni ailleurs. Zone suivie par `<zone>.jeton` : supprimée par `arbre_annuler_proposition` seulement (dossier réel directement sous `<données>/imports/gramps/`, aucun lien symbolique suivi, ni l'arbre ni la file de propositions ne citant son chemin ; dans le doute, gardée) ; zone d'une proposition expirée signalée, jamais supprimée d'office. Liste complète des pertes (`*-non-repris.json`) : identifiants Gramps et chemins de champ seulement, aucun nom ni valeur. |

### Base Cassini installée par l'utilisateur (#349) : seule écriture hors des données

`cassini_installer(jeton)` écrit **hors** du répertoire de données, dans `<référentiels>/cassini/`
(`GENEALOGISTE_REFERENTIELS_DIR`, défaut `~/.local/share/genealogiste-referentiels`) : le fichier
`lieux_cassini_devenus_communes.csv` (25 Mo, CC BY-NC-SA 4.0) et `acceptation.json`. C'est voulu : ce jeu ne doit
entrer ni dans le dépôt Git de l'arbre, ni dans une sauvegarde, ni dans le plugin.

- Emplacement contrôlé avant toute requête, puis à chaque lecture (`cassini.refus_emplacement`, liens symboliques
  résolus) : refusé dans le répertoire de données, dans les dossiers de l'utilisateur gérés par le plugin (médias,
  pièces, notes, rapports, exports), dans le plugin, et sous tout dossier qui porte un `.git`.
- Noms de fichiers fixes : aucun paramètre de chemin ; le seul paramètre est le jeton à usage unique (une heure)
  rendu par `cassini_preparer`, qui fige l'empreinte, la taille, l'URL et la destination présentées.
- Écriture atomique (`fichiers.ecrire_atomique`), acceptation écrite après le fichier ; rien n'est écrit tant que
  taille, empreinte SHA-1 publiée par Nakala et en-tête ne sont pas conformes. Dossier créé en `0700`.
- Classe **écriture** pour `cassini_installer` et `cassini_desinstaller` (accord à chaque appel, refus avec
  `GENEALOGISTE_ECRITURE=interdite`) ; `cassini_preparer` est une proposition. `cassini_desinstaller` ne supprime
  que ces deux fichiers et leurs temporaires.
- Lecture : seulement si le fichier est présent, accepté (licence, DOI, date) et d'empreinte égale à celle de
  l'acceptation ; sinon il est ignoré. Détail : [contexte-historique.md](contexte-historique.md#base-cassini-locale-facultative).

## Confirmations (hooks)

Le lanceur expérimental local de revue des visages est décrit dans [visages-experimental.md](visages-experimental.md).
Ce lanceur n'est pas un outil MCP et n'utilise pas les hooks. Les outils `visages_comparer`, `visages_comparer_dossier` et `visages_suggerer` n'écrivent rien mais sont classés « écriture » : leur réponse transmet au modèle de langage des similarités entre visages de personnes qui peuvent être vivantes, d'où l'accord demandé à chaque appel.
En mode Gramps Web, il demande un accord avant la lecture de la destination affichée et un second sur le diff.
Le rattachement ne concerne qu'un média déjà enregistré sur le serveur, dont la somme correspond au fichier local.
Le fichier distant est relu et comparé octet pour octet avant la proposition et avant la transaction. S'il est absent,
l'original n'est envoyé qu'après un troisième accord explicite (saisie de `ENVOYER`), par un dépôt que le serveur
refuse si un fichier existe déjà ou si le contenu diffère : aucun remplacement, objet média inchangé. Aucun vecteur
n'est envoyé. Les notes, tâches et miroir automatiques sont désactivés pour cette transaction. Le journal
local Gramps conserve les objets et liens modifiés, qui peuvent inclure des noms déjà présents dans l'arbre.
La transaction est refusée si l'arbre, les décisions, le fichier ou l'identité de la session ont changé.

Chaque outil a une **classe de permission** déclarée une seule fois dans
`mcp/src/genealogiste_mcp/outils.py`, d'après ce que fait réellement son code (effet maximal). La décision
du hook Claude **découle de la classe** (table `DECISIONS`) ; aucun outil n'est laissé à la règle par défaut
de Claude Code (#153).

| Classe | Définition | Décision | Exemples |
|---|---|---|---|
| Lecture | aucune écriture hors du cache et du journal internes | sans confirmation | `arbre_*` en lecture, `gramps_grouper_noms`, `archives_service`, `repertoire_services`, `courrier_boite` (sans `message`), `sources_catalogue`, `liens_recherche`, `variantes_noms`, `journal_ajouter`, `source_collee`, `pdf_markdown` |
| Collecte | réseau et/ou écriture **additive et réversible** dans un répertoire géré par le plugin (cache, journal, pièce nouvelle archivée avec sa note) ; jamais d'écrasement ni de suppression, jamais l'arbre ni Gramps Web | sans confirmation | sources externes, `repertoire_rechercher` (sans `service`), `ark_resoudre`, `archive_image`, `archives_naviguer`, `archives_planche`, `piece_archiver`, `enquete_ouvrir`, `enquete_noter`, `archives_sonder`, `gramps_synchroniser`, `rapport_campagne_enregistrer` |
| Proposition | prépare une modification sans l'écrire (diff et jeton, file de propositions) | sans confirmation | `cassini_preparer`, `courrier_proposer`, `courrier_repondre`, `arbre_proposer`, `propositions_*`, `pieces_proposer`, `marqueurs_migrer_proposer`, `anom_migrer_urls`, `gramps_bascule_proposer`, `gramps_recalculer_notes`, `gramps_structurer_lieux`, `gramps_dater_lieux`, `gramps_normaliser_types`, `gramps_proteger_vivants` |
| Écriture | arbre, Gramps Web, fichiers de l'utilisateur (notes, pièces existantes, exports), suppression, envoi de ses fichiers à un tiers, identifiants, reconnaissance de visages (résultats transmis au modèle de langage) | confirmation demandée | `courrier_envoyer`, `courrier_releve`, `courrier_reponse_enregistrer`, `courrier_non_rattaches`, `courrier_rattacher`, `courrier_synchroniser`, `courrier_boite` (avec `message`), `repertoire_enregistrer`, `repertoire_rechercher` (avec `service`), `repertoire_synchroniser` (avec `appliquer`), `visages_comparer`, `visages_comparer_dossier`, `visages_suggerer`, `cassini_installer`, `cassini_desinstaller`, `arbre_appliquer`, `pieces_appliquer`, `marqueurs_migrer_appliquer`, `rapport_enregistrer`, `media_enregistrer`, `arbre_exporter`, `notes_*`, `cache_purger`, `gramps_tirer`, `familysearch_exporter`, `matchid_appariement_csv`, `agatha_connexion`, `agatha_image`, `presse_importer` |

**Outils en deux temps** (table `CONDITIONS`) : classés d'après leur effet maximal, mais le hook lit l'entrée
de l'appel pour ne demander l'accord qu'au moment de l'écriture :

- `matchid_appariement_statut` : collecte pour consulter, écriture (confirmation) si `sortie` est renseignée ;
- `gramps_envoyer_medias` : collecte pour lister (`appliquer=false`), écriture (confirmation) avec `appliquer=true`.
- `enquete_ouvrir` / `enquete_noter` : collecte, écriture (confirmation) quand l'appel fixe ou modifie un
  `budget` ou rouvre une enquête (`statut: "ouverte"`) : une boucle autonome ne relève pas seule la limite
  qui l'arrête (#157).

Cas tranchés d'après le code :

- `agatha_image` (#422) est une écriture bien qu'il n'écrive que dans le cache d'images : il télécharge une image
  des Archives de l'État en Belgique au nom du compte de l'utilisateur, sous des conditions que celui-ci a
  acceptées (compte obligatoire, 100 actes par jour, usage personnel) et que le service d'images ne vérifie pas
  lui-même. L'accord est donc demandé à chaque téléchargement, et l'outil est refusé en campagne sans
  surveillance. Plutôt que de reclasser `archive_image` ou `piece_archiver` (tout le parcours `/genealogiste:acte`
  des archives françaises aurait demandé un accord), ces outils restent « collecte » et ne peuvent pas télécharger
  une image AGATHA : la garde de l'hôte `i3f.arch.be` refuse toute requête hors du flux d'`agatha_image`
  ([images AGATHA](#images-agatha--session-plafond-et-referer)).

- `cassini_preparer` (#349) est une proposition : il prépare l'installation sans rien écrire hors du jeton, et sa
  seule requête lit des métadonnées publiques (`api.nakala.fr`), sans donnée de personne ni téléchargement du jeu
  (même règle que `gramps_dater_lieux` : la proposition l'emporte). `cassini_installer` est une écriture : il
  télécharge 25 Mo, écrit un fichier de l'utilisateur hors du répertoire de données et enregistre son acceptation
  d'une licence. `cassini_desinstaller` est une écriture : suppression.
- `presse_importer` est une écriture (#430), bien qu'il n'émette **aucune requête** (adresse analysée hors ligne ;
  RetroNews interdit son site aux robots d'IA par `robots.txt`) et n'ajoute qu'une entrée au journal et une ligne
  au registre des références consultées. Motif : cette ligne rend la référence « consultée », donc citable par la
  rédaction et par `contexte_verifier`, sans réponse HTTP pour la prouver. Sans accord, le modèle pourrait
  importer une référence inventée puis la citer : c'est ce que le registre empêche (#321). L'accord demandé à
  chaque appel montre les paramètres à l'utilisateur, qui **atteste avoir consulté la page**. Refusé en campagne
  sans surveillance et avec `GENEALOGISTE_ECRITURE=interdite`. Ni budgété ni soumis à la garde réseau des vivants.
- `piece_archiver` est une collecte : l'image est écrite sous un nom nouveau (suffixe « (n) » en cas de
  collision, jamais d'écrasement), la note compagnon n'est jamais réécrite, le registre des pièces est en ajout
  seul ; l'arbre n'est touché qu'à la proposition.
- `file_navigateur` est une collecte (#491) : il n'émet aucune requête et ne reçoit qu'un identifiant d'enquête,
  mais écrit le livrable dans un fichier **nouveau** daté de `<données>/rapports/files-navigateur/` (suffixe
  `-2`, `-3`…, jamais d'écrasement, ni commit ni push). Avec `dossier`, il lit seulement les noms des fichiers
  déposés et n'écrit rien. Il ne modifie jamais l'état d'enquête.
- `rapport_campagne_enregistrer` est une collecte (#159) : fichier **nouveau** daté dans
  `<données>/rapports/campagnes/` (suffixe `-2`, `-3`… en cas de collision, jamais d'écrasement), toujours dans
  le répertoire de données (`GENEALOGISTE_RAPPORTS_DIR` ignoré), sans commit, push ni réseau.
  `rapport_enregistrer` reste une écriture : il remplace un rapport existant, peut viser un dossier hors des
  données (vault synchronisé) et commite puis pousse vers `GENEALOGISTE_GIT_REMOTE`.
- `media_enregistrer` reste une écriture : `chemin` désigne n'importe quel fichier lisible, copié dans
  l'arborescence des pièces (souvent synchronisée) ; l'utilisateur fournit d'ailleurs lui-même ce fichier.
  En mode autonome du chercheur (#158), personne ne peut l'approuver : le repli anti-robot devient une tâche
  manuelle de l'enquête ([enquetes.md](enquetes.md#mode-autonome)).
- `notes_lire` est une écriture : une fiche absente est générée, ce qui peut renommer des fiches de personnes,
  retirer des fiches de patronymes et réécrire l'index.
- `cache_purger` est une écriture : suppression, et `coupe_circuit` lève la pause ou l'exclusion anti-robot qui borne la collecte.
- `arbre_exporter` est une écriture : `chemin` libre, un fichier existant est remplacé. Le paquet `gpkg` lit
  les fichiers des médias par la règle commune (`chemins.localiser` : racines autorisées, ni traversée ni lien
  sortant, ambiguïté refusée), refuse en plus tout composant caché (`.env`, `.git`), n'écrit dans l'archive que
  des noms relatifs sûrs et liste les fichiers non empaquetés ([gramps.md](gramps.md#paquet-gpkg)).
- `arbre_importer_gedcom` reste une proposition, y compris pour un fichier Gramps : l'arbre n'est touché qu'à
  `arbre_appliquer`. Pour un paquet `.gpkg`, la seule écriture est la copie additive des médias dans une zone
  d'attente neuve du répertoire de données (rien n'est écrasé, déplacé ni rangé dans le vault : le rangement
  passe par `pieces_proposer` puis `pieces_appliquer`, avec accord). La lecture est locale : aucune donnée
  ne sort, personnes vivantes comprises.
- `gramps_recalculer_notes`, `gramps_structurer_lieux`, `gramps_normaliser_types` et `gramps_proteger_vivants` ne
  font que préparer un diff et un jeton (proposition) ; l'écriture passe par `arbre_appliquer`. Le drapeau privé
  des vivants (#264) n'est jamais posé ni retiré autrement : le réglage `GENEALOGISTE_GRAMPS_PRIVE_VIVANTS=auto` est
  refusé au démarrage.
- `gramps_dater_lieux` (#277) reste une proposition alors qu'il lit le réseau : il télécharge les deux fichiers
  publics du COG de l'INSEE (cache de 180 jours, politique réseau et limites de débit de `www.insee.fr`), sans
  rien envoyer de la base ni d'aucune personne (pas de garde « vivants » : ni nom ni identifiant de personne), et
  trace la requête au journal (source `cog`), y compris négative ou en erreur. Comme toute collecte, ce volet ne
  demande pas d'accord ; la transaction préparée n'est écrite que par `arbre_appliquer`. Aucune classe
  intermédiaire ni condition (`CONDITIONS`) : l'outil n'a pas de branche d'écriture.
- En mode gramps, les propositions (`arbre_proposer`, `gramps_recalculer_notes`, `gramps_structurer_lieux`,
  `gramps_dater_lieux`, `gramps_normaliser_types`, `gramps_proteger_vivants`, `marqueurs_migrer_proposer`, annulation, bascule) et `arbre_appliquer` refusent tôt un compte sans droit
  d'écriture (rôle sous Editor) ; le diagnostic signale aussi un compte Owner ou Admin (privilège excessif).
  Le contrôle ne lit que les droits du jeton et le rôle du compte, jamais `/api/config/` (réservé aux Admin).
- `gramps_grouper_noms` (#276) est une **lecture** : il lit l'arbre Gramps et `GET /api/name-groups/`, ne prépare
  aucun jeton et n'écrit rien. Les groupes de noms de Gramps Web ne sont pas écrits par Genealogiste : leur écriture
  n'entre pas dans l'historique des transactions et ne sait pas revenir à « aucun regroupement », donc elle ne peut pas
  suivre proposition, accord, application, annulation ([gramps-web.md](gramps-web.md#groupes-de-noms-276)). Aucun
  patronyme regroupé n'est ajouté aux requêtes de `recherche_multi` (information locale, `groupe_de_noms`) ; l'export
  public ne nomme pas un patronyme de personne masquée dans `<namemaps>`.
- `gramps_reglages` (#282) est une **proposition** : sans paramètre il ne fait que lire (fiche du chercheur : champs
  renseignés, jamais les valeurs ; signets ; formats de nom) ; avec `chercheur` ou `signets` il prépare un jeton et un
  diff, écrit par `arbre_appliquer` (confirmation) après accord explicite. Ces écritures sont hors transaction Gramps :
  annulables par Genealogiste seulement (état antérieur mémorisé, conflit refusé),
  [gramps-web.md](gramps-web.md#signets-fiche-du-chercheur-et-formats-de-nom-282). La fiche exige le rôle Owner.
- `gramps_synchroniser` est une collecte : relecture de Gramps Web, sans écriture vers lui ; avec le miroir Git,
  les modifications externes constatées sont commitées (ajout à l'historique), comme lors de toute lecture
  rafraîchie de l'arbre en mode gramps.

La collecte est bornée par les **limites de débit par hôte**, le **coupe-circuit** anti-robot, le
**plafond journalier par hôte** ([politique d'accès par service](#politique-daccès-par-service) :
`GENEALOGISTE_PLAFOND_JOUR_ARCHIVES` pour les archives, `GENEALOGISTE_PLAFOND_JOUR_DEFAUT` pour les API et
tout autre hôte, toujours actif) et, pour
un appel lié à une enquête, son **budget** (requêtes par hôte, images ; refus avant l'envoi) — sections
ci-dessous et [enquetes.md](enquetes.md#budget-et-arrêt-propre) (#157, #211). Trois préoccupations
distinctes : le **ménagement des sites** relève de la couche réseau (intervalle par hôte, ralentissement
après 429/503, plafond journalier, coupe-circuit), toujours active ; le **budget d'enquête** arrête une boucle
(images, requêtes par site) ; le **coût réel** se plafonne côté client par `--max-budget-usd`, à fixer pour
toute campagne ([campagne.md](campagne.md)).

`hooks/hooks.json` est **généré** depuis ce catalogue (`make hooks`, `scripts/generer_hooks.py`) : un motif
par classe, puis un motif par outil en deux temps. Les motifs `mcp__.*genealogiste.*__…` couvrent le plugin
stdio et le serveur HTTP Docker. `tests/test_outils.py` refuse un outil enregistré mais non déclaré ou sans
classe, un `hooks.json` différent du rendu du catalogue, et exécute réellement la commande de chaque hook ; il
vérifie aussi que `/genealogiste:acte` se déroule sans demande d'accord jusqu'à `arbre_proposer` (seuls
`arbre_appliquer` et le repli manuel `media_enregistrer` en demandent). `tests/test_chercheur_autonome.py`
vérifie que les outils cités par le mode autonome du chercheur sont tous autorisés sans confirmation et rejoue
ce parcours jusqu'à `propositions_deposer` à travers les hooks réels. Ajouter un outil impose donc de le classer
puis de lancer `make hooks`.

## Modes d'exécution et garde-fou d'écriture

Les hooks ne sont qu'une **demande** faite au client Claude Code : selon le mode de permission, l'accord
humain exigé pour une écriture peut ne plus être demandé du tout. Le **garde-fou côté serveur** ne dépend
pas du client (#159) :

- `GENEALOGISTE_ECRITURE=autorisee` (défaut) | `interdite` ; toute autre valeur est une erreur de
  configuration (`cause: configuration`, `variable: GENEALOGISTE_ECRITURE`).
- Avec `interdite`, le serveur refuse **avant tout effet** chaque appel de classe *écriture* du catalogue
  (`outils.OUTILS`) : `arbre_appliquer` (donc aussi les écritures Gramps Web en mode gramps),
  `pieces_appliquer`, `marqueurs_migrer_appliquer`, `gramps_tirer`, `gramps_bascule_appliquer`,
  `rapport_enregistrer`, `media_enregistrer`,
  `arbre_exporter`, `notes_*`, `cache_purger`, `matchid_appariement_csv`, `familysearch_exporter`… et, pour
  les outils en deux temps (`CONDITIONS`), **seulement la branche écriture** : `gramps_envoyer_medias` avec
  `appliquer=true`, `matchid_appariement_statut` avec `sortie`, `enquete_ouvrir` / `enquete_noter` qui
  fixent un `budget` ou rouvrent une enquête. Le motif est celui du hook, appliqué aux arguments de l'appel.
  Réponse : `{"erreur": …, "refus": "ecriture_interdite", "outil": …, "remede": …}`.
- La liste n'est écrite nulle part en dur : l'enveloppe est posée par `ServeurMCP.tool` sur **chaque** outil
  enregistré (aussi quand la fonction est appelée directement, hors protocole MCP) et consulte la classe du
  catalogue ; un outil d'écriture ajouté plus tard est couvert dès son classement.
- Lecture, collecte et proposition restent permises : sources, archives, `piece_archiver`, `enquete_*` sans
  budget, `propositions_deposer`, `arbre_proposer`, `journal_ajouter`, `rapport_campagne_enregistrer`.
- Tests : `tests/test_ecriture_interdite.py` appelle chaque outil d'écriture directement (sans hooks) et
  vérifie le refus et l'absence de toute modification de fichier ; il vérifie aussi que les autres classes
  passent, que le serveur et le hook tranchent la même branche des outils en deux temps, et que l'enveloppe ne
  change aucun schéma exposé.

**Tableau des modes.** « Vérifié » : établi par les tests du dépôt (sortie réelle des hooks, refus du
serveur) ou cité de la documentation officielle de Claude Code
([hooks](https://code.claude.com/docs/en/hooks), [permissions](https://code.claude.com/docs/en/permissions),
[mode non interactif](https://code.claude.com/docs/en/headless), consultées le 2026-11-17). « Supposé » :
déduit de cette documentation, **non vérifié en réel** (aucune session `claude` lancée pour ce tableau).

| Mode | Lecture, collecte, proposition | Écriture, sans garde-fou (`autorisee`) | Écriture avec `GENEALOGISTE_ECRITURE=interdite` |
|---|---|---|---|
| Interactif (mode Manual par défaut) | permises sans demande : le hook répond `allow` (vérifié : tests ; doc : le hook passe avant l'invite) | **demandée** : le hook répond `ask`, l'utilisateur voit la raison et accepte ou refuse (vérifié : sortie du hook ; doc) | **refusée** par le serveur, même si l'utilisateur accepte (vérifié : tests) |
| `claude -p` (Manual, sans hôte de permission) | permises (hook `allow`) ; les commandes de plugin `/genealogiste:…` sont développées en `-p` (doc) | **refusée** par le client : en `-p`, un appel qui demande un accord est refusé si rien ne l'approuve (doc) ; qu'un `ask` de hook soit traité ainsi est **supposé** | refusée par le serveur (vérifié) |
| `claude -p --permission-mode dontAsk` + profil minimal (`make profil-campagne`) | permises par les règles `allow` du profil (doc : `dontAsk` laisse passer ce qui est pré-approuvé) | **refusée** : règles `deny` du profil, évaluées quels que soient les hooks (doc) ; outils en deux temps : branche écriture `ask` → refusée par `dontAsk` (**supposé**) | refusée par le serveur (vérifié) |
| Sous-agent (`chercheur`, `verificateur`… lancés par une commande) | mêmes décisions : les hooks de plugin s'exécutent aussi dans les sous-agents (doc) | comme la session parente : demandée en interactif, refusée en `-p` (**supposé** : héritage du mode de la session) | refusée par le serveur (vérifié) |
| Sans confirmation (`--dangerously-skip-permissions`, `bypassPermissions`) | permises | **probablement exécutée sans accord** : le mode saute les invites (doc) ; qu'un `ask` de hook soit lui aussi sauté est **supposé** ; une règle `deny` des réglages devrait encore bloquer (**supposé**) | **refusée** par le serveur : seule garantie dans ce mode (vérifié) |
| `--bare` (scripts) | les hooks d'un plugin ne s'exécutent pas en mode bare (doc) : il faut des règles `allow` | aucun hook : dépend des seules règles et du mode (en `-p`, refus de ce qui demanderait un accord, **supposé**) | refusée par le serveur (vérifié) |
| Autre client MCP (serveur HTTP Docker, Codex) | selon la politique du client | **aucun hook Claude** : selon le client (Codex : approbation native de chaque outil, [adaptation-codex.md](adaptation-codex.md)) | refusée par le serveur (vérifié) |

Le mode plan ignore un `allow` de hook pour tout appel qui n'est pas en lecture seule (doc) ; une extension
(mod) installée peut approuver un appel bloqué par un hook dans certaines configurations (doc). Conséquence :
**toute session sans surveillance** (`claude -p`, cron, `bypassPermissions`, sous-agent d'une telle session)
doit tourner avec `GENEALOGISTE_ECRITURE=interdite` dans l'environnement du **serveur** ; les conclusions vont
dans la file (`propositions_deposer`) et sont appliquées plus tard, après accord, par `/genealogiste:valide`
dans une session surveillée lancée avec `autorisee`. Un budget d'enquête ne peut pas être fixé ni relevé
dans une telle session (branche écriture d'`enquete_ouvrir` / `enquete_noter`) : il vient des défauts
`GENEALOGISTE_BUDGET_*` fixés par l'humain dans l'environnement de la tâche. Ce budget compte tout outil
réseau de collecte appelé avec `enquete=<id>` (`outils.BUDGET_ENQUETE`) ; dans tous les modes, la couche
réseau ménage les sites (débit par hôte, coupe-circuit anti-robot, plafond journalier des archives : côté
serveur, indépendants du client) et le coût réel se plafonne par `--max-budget-usd`. Exemple planifié :
[campagne.md](campagne.md).

## Personnes vivantes : rien vers l'extérieur

**Présomption de vie** (`privacy.is_living`) : une personne est présumée vivante tant qu'une naissance il y a
moins de 100 ans reste possible. La décision porte sur la **borne haute** de l'intervalle de naissance, jamais
sur son milieu : `BEF 1970`, `AFT 1900` ou `BET 1900 AND 1930` laissent une naissance récente possible. Sans
naissance datée, la borne vient du mariage ou d'un enfant (15 ans avant), d'un autre fait daté, ou d'un parent
(50 ans après lui). Un décès, une inhumation ou une crémation **réfutés** (statut manuel) sont ignorés, et la
contradiction est signalée (`contradictions`). Le marquage `_VIVANT Y/N` prime.

Règle par défaut : rien sur une personne vivante ne part vers l'extérieur. Deux réglages, fermés par défaut,
ouvrent la recherche puis le contact de personnes vivantes ; ils ne changent rien à la publication (exports,
billets, notes masquées). Voir « [Recherche de personnes vivantes : deux réglages](#recherche-de-personnes-vivantes--deux-réglages) »
plus bas ; ce qui suit décrit le réglage fermé.

**Sorties réseau** (`privacy.external_guard`) : politique unique, appliquée dans le code par tout outil réseau
qui reçoit un nom, un texte libre ou un identifiant de personne (matchID, WikiTree, Gallica, Wikidata dont
SPARQL, recherche multi-sources). Refus sans aucun appel réseau si :

- l'identifiant `personne` est **inconnu** de l'arbre ou désigne une personne présumée vivante ;
- les noms ou le texte désignent un vivant de l'arbre (nom **et** prénom présents), sauf si `ne_vers` est
  incompatible avec sa naissance (homonyme ancien) ou si la requête porte sur la personne décédée désignée
  par `personne`.

Un nom seul (`MARTIN`) n'est pas refusé. L'appariement par lot matchID contrôle **chaque ligne** du CSV : les
lignes désignant un vivant sont retirées du contenu envoyé (`lignes_exclues`, numéros du fichier d'origine) ;
rien n'est envoyé si aucune ligne ne reste. Pour une personne exclue, le contrôle porte sur la ligne entière,
le nom du fichier, le mappage et l'en-tête (« Exclusion d'une personne », plus bas).

**Sépultures (#354)** : `liens_recherche` ne fait aucune requête (liens construits localement, ouverts par
l'utilisateur) et n'est donc pas inscrit dans `GARDE_VIVANTS`. Il ne propose pourtant les sites de sépultures
(`sepultures`) que pour une personne tenue pour décédée : `decede_vers` lisible, ou naissance d'au moins 100 ans
à sa borne haute (même seuil que `privacy.is_living`). Sinon la clé est absente et `sepultures_omises` en donne
le motif. Une tombe récente nomme souvent un conjoint survivant gravé d'avance : ce nom ne doit donner lieu à
aucune recherche externe. Aucun site de sépultures n'est interrogé par le plugin ; un outil réseau qui le
ferait devrait appeler `_garde` et s'inscrire dans `GARDE_VIVANTS`.

**Exports** (`privacy.publication`, `arbre_exporter` avec `masquer_vivants`, par défaut) : projection distincte
de l'arbre de travail.

- Personnes présumées vivantes **ou marquées privées** (`RESN PRIVACY`, Gramps `private`) : réduites à
  « Vivant », sans patronyme, fait, note, média ni association.
- Sources, médias et notes partagées liés à au moins une de ces personnes, ou marqués privés : retirés avec
  **toutes** leurs références, y compris chez les défunts. Liés seulement à des défunts : conservés.
- Événements et citations privés, associations désignant une personne masquée (lien ou nom écrit) : retirés.
  Enregistrements non interprétés : exclus (contenu indécidable).
- Étiquettes (#262) : même politique que les notes. Retirées avec les personnes et familles masquées et avec
  tout objet retiré (note partagée, source, média, événement, citation) ; conservées sur les objets publiés,
  où la passe ci-dessous remplace aussi les noms des masqués (une étiquette « Famille Alice SECRET » devient
  « Famille Vivant »). Une étiquette interne (`ToDo`, `Blog`) d'un défunt publié reste donc visible :
  ne pas mettre d'information confidentielle dans un nom d'étiquette.
- Passe sur tous les textes : « Prénom Nom », « NOM Prénom », « Prénom /Nom/ » d'une personne masquée remplacés
  par « Vivant » (sans tenir compte des accents ni de la casse).
- Garde-fou : si une de ces chaînes subsiste dans le fichier produit, l'export est refusé et rien n'est écrit.
  Gramps XML et `.gpkg` sont aussi relus à plat (balises retirées), car prénom et patronyme y sont dans des
  éléments distincts ; les médias d'une personne masquée ne sont pas empaquetés.

`tests/test_publication.py` exporte un arbre piégé dans les quatre formats et vérifie qu'aucune chaîne
identifiante ne subsiste. `tests/test_vivants_publication.py` refait la preuve, recherche et contact de vivants
ouverts, sur tous les formats de `arbre_exporter` et sur les billets. Pour les notes, la preuve porte sur les
fiches de personnes, de familles et de patronymes ; la fiche d'une source citée pour un seul vivant garde son
titre (limite connue, point 3 plus bas), et le test relève tout le coffre pour qu'aucune autre mention n'y entre.

Texte enrichi des notes (#279) : les exports partent du modèle, qui ne porte que le texte des notes ; ils ne
contiennent donc ni mise en forme ni lien interne `gramps://` (aucun handle de personne, masquée ou non,
`tests/test_notes_texte_enrichi.py`). Les liens internes des notes de preuve ne vivent que dans l'instance Gramps
Web privée. Un lien Markdown (`format_texte: "markdown"`) n'est écrit que pour `http(s)://`, `mailto:` ou un lien
interne vers un objet présent ; `javascript:`, `data:`, `file:`… restent du texte, et Gramps Web filtre en plus
le HTML rendu (bleach).

`tests/test_outils.py` vérifie que tout outil réseau recevant un paramètre de personne figure dans la liste des
outils gardés (exemptions justifiées : communes de l'API Géo, serveur Gramps Web de l'utilisateur), et
`tests/test_vivants.py` qu'aucun de ces outils ne fait d'appel réseau pour un vivant.

### Recherche de personnes vivantes : deux réglages

Chercher un vivant pour un arbre privé et le publier sont deux choses distinctes. Deux réglages ouvrent la
première sans toucher à la seconde. Ils sont posés par l'utilisateur dans sa configuration (`.env`), jamais par
l'assistant, et lus au démarrage du serveur.

| Variable | Valeurs | Défaut | Effet |
|---|---|---|---|
| `GENEALOGISTE_VIVANTS_RECHERCHE` | `non` \| `oui` \| `oui+autonome` | `non` | les outils de `GARDE_VIVANTS` acceptent une personne présumée vivante ; `oui+autonome` aussi sans surveillance |
| `GENEALOGISTE_VIVANTS_CONTACT` | `non` \| `oui` | `non` | `non` : recherche ouverte, un courrier qui concerne ou nomme un vivant ne part que vers un service institutionnel du répertoire (fiche `mairie`, `archives` ou `paroisse`) ; `oui` : une adresse libre est admise (répertoire des particuliers : lot à venir) |

- **Valeurs strictes** : toute autre valeur (`1`, `true`, `yes`…) est une erreur de configuration au démarrage ;
  un réglage qui lève une protection ne s'ouvre pas par une valeur approximative. `CONTACT=oui` sans
  `RECHERCHE` ouvert (`oui` ou `oui+autonome`) est aussi une erreur : on ne contacte pas sans avoir cherché.
- **Ce que `RECHERCHE` ouvre** (`vivants_reglages.recherche_ouverte`, passé à `privacy.external_guard`) : un
  vivant désigné par `personne=`, par nom et prénom ou dans un texte libre n'est plus refusé. La requête part
  avec tous ses éléments (nom, prénoms, date et lieu de naissance, texte) : rien n'est retiré ni dégradé.
  Un courrier à un **service** au sujet d'un vivant (demande d'un acte récent à une mairie :
  `courrier_proposer`, `courrier_repondre`, `courrier_envoyer`) suit la même règle ; l'envoi garde son accord
  par appel. L'appariement par lot matchID garde les lignes de vivants. Les classes de permission des outils
  ne changent pas : l'accord est donné une fois, par le réglage.
- **Ce que `CONTACT=non` borne, recherche ouverte** (`server._refus_contact_vivant`) : dès que la garde relève
  un vivant pour un courrier (sujet vivant, ou vivant de l'arbre nommé dans l'objet ou le texte), le courrier
  n'est accepté que vers un **contact vérifié d'une fiche du répertoire dont la catégorie est un service
  institutionnel** (`repertoire.CATEGORIES_INSTITUTIONNELLES` : `mairie`, `archives`, `paroisse`, cette dernière
  couvrant aussi diocèse et évêché) : `service=` (et `contact=`), ou l'adresse même d'un tel contact. Une
  adresse libre est refusée, de même que le contact d'une fiche de catégorie `autre`, qui peut être celle
  d'un particulier : une telle fiche est créée d'office après un envoi au sujet d'un défunt à un destinataire
  nommé, ou par `repertoire_enregistrer`, et ne fait pas de son adresse un service. Est refusée aussi, dans
  une fiche de mairie, d'archives ou de paroisse, l'**adresse apprise d'un envoi** : le contact ajouté d'office
  par `courrier_envoyer` ou `repertoire_synchroniser`, dont la source commence par « adresse du courrier
  envoyé » (`repertoire.SOURCE_ENVOI`, `Contact.appris_d_un_envoi`). La fiche est alors créée, ou complétée,
  d'après le seul nom affiché du destinataire (`Mairie de … <adresse d'un particulier>`), ce qui n'établit pas
  que l'adresse est celle du service. Coût assumé : une vraie mairie d'abord contactée par une adresse libre
  n'est pas un destinataire pour un courrier nommant un vivant tant que l'utilisateur n'a pas contrôlé cette
  adresse et remplacé lui-même, dans la fiche, la ligne « source » du contact par sa vraie source
  (`repertoire_enregistrer` n'écrit pas sur un contact existant) ; un autre contact de la fiche, enregistré
  avec sa source, reste utilisable. Le refus dit lequel des trois cas s'applique, nomme
  `GENEALOGISTE_VIVANTS_CONTACT` et les deux voies : écrire à un service (`repertoire_rechercher`,
  `repertoire_enregistrer`), ou ouvrir `GENEALOGISTE_VIVANTS_CONTACT=oui`.
  La règle vaut pour le brouillon (`courrier_proposer`, `courrier_repondre` : rien n'est écrit) et elle est
  **rejouée à l'envoi** sur la note relue (`courrier_envoyer` : le destinataire lu dans la note doit être un
  contact vérifié d'une telle fiche, quel que soit son lien `service`, et catégorie et source sont relues dans
  la fiche ; aucune connexion sinon). Avec `CONTACT=oui`, l'adresse libre, la fiche `autre` et l'adresse apprise
  d'un envoi sont admises. Sujet décédé sans vivant nommé, ou recherche fermée : rien ne change. La catégorie
  est celle que porte la fiche : donnée à `repertoire_enregistrer` (accord à chaque appel, service, adresse et
  source montrés) ou relevée de l'annuaire officiel par `repertoire_rechercher` ; celle d'une fiche enregistrée
  à la main n'est pas vérifiée contre un annuaire.
- **Ce qui reste refusé, réglage ouvert** : un identifiant **inconnu** de l'arbre (erreur de saisie) et toute
  personne **exclue** (ci-dessous).
- **Sans surveillance** : `oui` suppose un utilisateur présent. Avec `GENEALOGISTE_ECRITURE=interdite`
  (campagne, tâche planifiée), `oui` est **sans effet** : le vivant est refusé comme réglage fermé, et le refus
  nomme `GENEALOGISTE_VIVANTS_RECHERCHE=oui+autonome`, seule valeur qui autorise la recherche de vivants sans
  surveillance. L'envoi d'un courrier, en classe écriture, reste refusé dans tous les cas. L'agent chercheur en
  `MODE AUTONOME` ne cherche un vivant que s'il a lu `oui+autonome` dans `diagnostic`.
- **Mise en garde** (`mise_en_garde` dans la réponse de l'outil) : dès qu'un appel a désigné au moins un vivant,
  la réponse porte `{"texte": …, "vivants": ["I9", …]}` : le texte fixe de `vivants_reglages.MISE_EN_GARDE_RECHERCHE`
  et les identifiants d'arbre des vivants désignés (jamais un nom), cible et tiers nommés à côté d'elle, une
  fois chacun. Elle est posée aussi sur une réponse en erreur (la requête a pu partir), jamais sur un refus
  (rien n'est parti). L'assistant la relaie telle quelle.
- **Journal** : l'entrée de la recherche porte `vivants` (les mêmes identifiants, rien d'autre). Ses
  `parametres` restent **complets**, comme pour toute requête tracée : nom, prénoms, dates et texte envoyés y
  figurent en clair. Le journal est versionné avec l'arbre et **poussé vers le dépôt distant** s'il y en a un
  (`GENEALOGISTE_GIT_REMOTE`) : ce dépôt doit rester privé. La mise en garde le dit, et `diagnostic` le rappelle.
  La marque signale une requête **préparée** pour un vivant ; `statut` dit si elle est partie : une entrée
  `erreur` peut la porter alors que rien n'a quitté le poste (requête refusée avant l'envoi par le budget par
  hôte d'une enquête, service injoignable).
- **État d'enquête** : une recherche faite avec `enquete=<id>` est aussi notée dans l'état de l'enquête
  (`enquetes/<id>.json` : demandes faites, reste à faire), avec ses paramètres complets, ceux d'un vivant
  compris. Ce fichier est versionné et poussé comme le journal : même exigence de dépôt privé, et
  `diagnostic` le rappelle avec le journal. Un refus de la garde (vivant, réglage fermé ; exclu, toujours)
  n'y laisse rien : il précède le contrôle du budget.
- **Diagnostic** : contrôle `vivants_reglages` de `diagnostic` (et lignes de `make check`) : `ok` réglages
  fermés ; `attention` dès qu'un réglage est ouvert, avec l'état lu (`recherche`, `contact`,
  `recherche_effective` : faux pour `oui` en écriture interdite), le texte des mises en garde et, si un dépôt
  distant est configuré, le rappel que le journal y est poussé (l'adresse du dépôt n'est jamais reprise). En
  mode gramps, `diagnostic(vivants=true)` ajoute au constat `gramps_vivants` (vivants non privés sur une
  instance à comptes Invité ou à inscription libre) que la recherche est ouverte : les vivants retrouvés puis
  ajoutés à l'arbre y seraient lisibles de la même façon (comptes et réglage seulement, jamais un nom).
- **Publication : inchangée.** `privacy.publication`, `arbre_exporter`, les billets et la protection Gramps ne
  lisent aucun de ces réglages. `tests/test_vivants_publication.py` le prouve, les deux réglages à `oui` et
  après une recherche réellement partie sur le vivant : export public de chaque format (`gedcom7`, `gedcom551`,
  `geneweb`, `gramps`, `gpkg`, `mermaid_asc`, `mermaid_desc`, `svg_asc`, `svg_desc`, `fiche`) sans nom, prénom,
  naissance, coordonnée ni pièce d'un vivant, et sans marqueur d'exclusion ; billet public nommant un vivant
  refusé dans les mêmes termes ; fiches de personnes, de familles et de patronymes sans mention d'un vivant
  avec `GENEALOGISTE_NOTES_VIVANTS=masquer` (limite connue pour les fiches de sources : point 3 ci-dessous).
- **Coffre de notes** : espace privé, jamais publié. Une note de courrier au sujet d'un vivant le nomme en
  clair dans `<notes>/courriers/`, même avec `GENEALOGISTE_NOTES_VIVANTS=masquer` ; ce réglage masque la fiche
  de la personne, pas la fiche d'une source dont le titre la nomme (limite connue, point 3 ci-dessous).

**Exclusion d'une personne** : marqueur « ne pas chercher, ne pas contacter », prioritaire sur les deux
réglages. Il sert à respecter une opposition ou à protéger un proche.

- Posé ou levé par proposition seulement : opération `marquer_exclu` (`personne`, `exclu`, `motif`
  obligatoire dans les deux sens), diff puis accord ([opérations](operations.md)). Le motif va dans
  l'historique, jamais dans l'arbre.
- Forme : `_EXCLU Y` en GEDCOM ([extensions](gedcom-extensions.md)) ; en mode gramps, attribut **privé**
  `Genealogiste-Exclu` (`Sosa-Exclu` lu aussi), reposé privé s'il a été rendu public à la main
  ([Gramps Web](gramps-web.md)). Jamais écrit dans un export public, chez un défunt non plus.
- Effet : la personne, vivante **ou décédée**, est refusée par tout outil gardé, réglage ouvert ou fermé,
  qu'elle soit désignée par son identifiant, par nom et prénom ou dans un texte libre (corps d'un courrier,
  requête SPARQL). Le contrôle des exclus (`server._garde_exclus`, `privacy.excluded_named`, paramètres
  déclarés dans `outils.GARDE_EXCLUS`) porte sur la **réunion de tous les paramètres textuels** que l'outil
  envoie, pas seulement sur ceux que reçoit la garde des vivants : `nom`, `prenom`, `texte`, `requete`, mais
  aussi `lieu`, `titre`, `lieu_naissance`, `lieu_deces`, `sujet`, `themes`, `commune`, et pour un courrier
  destinataire, objet et texte (relus dans la note à l'envoi). Un nom et un prénom répartis entre deux champs
  sont reconnus. Aucune dispense : ni l'identifiant d'une autre personne, ni `ne_vers` (l'homonyme ancien
  d'une personne exclue, demandé par `nom` et `prenom`, est refusé lui aussi tant que l'exclusion est posée).
  Le refus précède tout signalement et, dans une enquête, le contrôle du budget : rien n'est noté.
  Sans personne exclue dans l'arbre, ce contrôle est sans effet.
- Portée exacte : la reconnaissance demande le nom **et** un prénom tels qu'écrits dans l'arbre (accents et
  casse ignorés) ; un nom seul, une initiale ou une variante orthographique ne sont pas reconnus. Ne sont pas
  contrôlés : `personne` et `enquete` (identifiants locaux, jamais envoyés), les listes de codes (`services`
  de `contexte_bibliographie`, `sources` de `recherche_multi`) et les outils hors de `GARDE_VIVANTS`. Lot
  matchID (`matchid_appariement_csv`) : tout ce qui part est contrôlé. Chaque ligne l'est **en entier, toutes
  colonnes réunies** (colonnes hors du mappage comprises, nom et prénom répartis entre deux colonnes reconnus,
  sans dispense `ne_vers`) : la ligne qui nomme une personne exclue est retirée et listée dans `lignes_exclues`.
  Un fichier qui n'est pas de l'UTF-8 valide est lu en cp1252 (un seul octet isolé y suffit) et repart avec ses
  octets d'origine : chaque cellule, ligne ou en-tête, est alors contrôlée sous ses deux lectures, cp1252 et
  UTF-8, pour qu'un nom accentué écrit en UTF-8 dans un tel fichier ne passe pas sous une forme illisible au
  contrôle et lisible à l'arrivée ; un vrai fichier cp1252 reste accepté et filtré.
  Le nom du fichier envoyé, le mappage `colonnes` (clés et valeurs), `sep`, `format_date` et la ligne d'en-tête
  partent avec chaque lot et ne peuvent pas être retirés : une personne exclue nommée par leur réunion fait
  refuser l'appel entier (même refus que les autres outils), sans aucun envoi ; renommer le fichier ou la
  colonne. Ce qui reste hors de ce contrôle : les lignes et ces éléments fixes sont contrôlés séparément (un
  nom dans le nom du fichier et un prénom dans une ligne ne sont pas réunis) ; un nom et un prénom collés
  (`pierremartin.csv`) ne sont pas reconnus, la reconnaissance se faisant par mots entiers ; pour le courrier,
  la catégorie d'une fiche enregistrée à la main (`repertoire_enregistrer`) n'est pas vérifiée contre un
  annuaire.
- **« Exclusion perdue »** : toute proposition qui ferait disparaître le marqueur sans `marquer_exclu` (import
  en remplacement d'un fichier qui ne le porte pas, suppression de la personne, fusion puis suppression de la
  fiche gardée) porte un avertissement « Exclusion perdue : <id> <nom> » dans `avertissements` et une ligne
  courte au résumé ; de même l'annulation (`arbre_annuler_modification`) de la modification qui l'avait posé.
  Rien n'est bloqué : l'utilisateur décide en voyant l'alerte.

### Limites connues de la garde (réglage fermé)

Quatre comportements antérieurs aux réglages de recherche de vivants, conservés à l'identique (le réglage fermé
ne devait rien changer) et figés par des tests nommés comme tels. Points ouverts, à trancher par le mainteneur.

1. Un tiers vivant nommé à côté d'une cible décédée désignée par `personne=` n'est pas refusé : dès que le nom
   de la cible figure dans la requête, le reste du texte n'est plus contrôlé.
2. Avec `ne_vers`, un vivant nommé dans un texte libre dont la naissance est incompatible avec `ne_vers` n'est
   pas refusé : la date demandée dispense de lui comme d'un homonyme ancien.
3. Notes, `GENEALOGISTE_NOTES_VIVANTS=masquer` : la fiche d'une source citée pour un seul vivant est générée
   avec son titre et listée dans `index.md`. Si ce titre nomme le vivant (« Acte de naissance de … »), son nom
   figure dans le nom du fichier, le titre et l'en-tête de la fiche, et dans la ligne d'`index.md`. Le coffre
   n'est pas publié, mais `masquer` ne tient pas là ce que son nom laisse attendre. Indépendant des réglages
   de recherche.
4. La garde des vivants ne lit que les paramètres que l'outil lui passe (`outils.GARDE_AVANT_BUDGET` :
   `personne`, `nom`, `prenom`, `texte`, `requete`, et selon l'outil `lieu`, `commune`, `sujet`, `themes`),
   chacun de son côté. Un vivant nommé dans un autre paramètre envoyé (`lieu` de `wikitree_recherche`, de
   `wikidata_personne` ou de `contexte_bibliographie`, `titre` de `gallica_recherche`, `lieu_naissance` et
   `lieu_deces` de `matchid_recherche`…), ou dont le nom et le prénom sont répartis entre deux champs contrôlés
   séparément (`texte="MARTIN"`, `lieu="Lucas"`), n'est **ni refusé réglage fermé ni signalé réglage ouvert**.
   Seul le contrôle des personnes exclues porte sur la réunion de tous les paramètres textuels (ci-dessus).

Points 1 et 2 (`tests/test_vivants.py`) : réglage ouvert, ces deux cas sont signalés (`mise_en_garde`), et une
personne exclue y est refusée dans les deux réglages. Point 3 (`tests/test_vivants_publication.py`) : le test
relève tout le coffre et n'admet que ces mentions. Point 4 (`tests/test_vivants.py`,
`test_garde_limite_connue_vivant_nomme_hors_des_champs_gardes`) : identique dans les deux réglages ; une personne
exclue y est refusée (`tests/test_garanties.py`, tout paramètre textuel de tout outil gardé).

### Fiche du chercheur de Gramps (#282)

La fiche du chercheur (nom, adresse, téléphone, courriel) est une donnée **personnelle** de l'utilisateur, stockée dans sa
base Gramps. Règles :

- **Jamais vers l'extérieur** : aucun outil réseau de sources externes (matchID, WikiTree, Wikidata, Gallica, archives…) ne
  la lit ni ne la reçoit (`tests/test_gramps_reglages_export.py` : requêtes sortantes de `recherche_multi`, et garantie
  statique sur `sources/`) ; elle ne passe par aucune garde « vivants » parce qu'elle n'est jamais envoyée.
- **Jamais dans le diagnostic** : `gramps_chercheur` dit seulement « renseignée » ou « vide » et si le compte peut la
  modifier. **Jamais dans le journal de recherche**, les résumés de propositions en attente, ni les rapports d'import
  (`import.metadonnees` : renseignée ou non, nombre de champs). Seul `gramps-transactions.jsonl` (local, droits privés) en
  garde l'état avant et après, nécessaire à l'annulation, comme il garde déjà les objets des transactions.
- **Exports** : `SUBM` (GEDCOM) et `<researcher>` (Gramps XML) n'écrivent la fiche que dans un export **privé**
  (`masquer_vivants=False`) ou sur demande explicite (`chercheur=True`, avertissement en export public). **Export public par
  défaut : aucune coordonnée** (sortie inchangée octet pour octet). Un soumetteur `SUBM` importé d'un autre fichier n'est
  jamais écrit dans un export public (la projection de publication exclut les enregistrements non interprétés).
- **Valeurs fournies par l'utilisateur** : une modification de la fiche n'utilise que ce qu'il donne explicitement (jamais
  l'environnement, git ni le système).

### Billets du blog de Gramps Web (#261)

Gramps Web est le backend, pas un service extérieur ; mais un billet **public** de sa page Blog (source étiquetée
`Blog`) est lisible par tout compte Invité (Guest, rôle 0), et Gramps Web ne masque pas les vivants par rôle.
D'où, pour toute proposition qui crée ou modifie un billet : privé par défaut (source et corps) ; titre, auteur,
corps et titres des médias contrôlés comme un export public (prénom et nom accolés d'une personne présumée
vivante, `is_living`, ou marquée privée, `privacy.hidden_ids` et `identifying_patterns`) et liens internes
`gramps://Person/gramps_id/I…` vers elle ; billet public qui en nomme une : **refusé**, avec la liste ; billet
privé : avertissement. Le contrôle est local, rien n'est envoyé ailleurs. Limites : un prénom seul, un surnom,
un lien interne par handle ou une image ne sont pas reconnus ; la confidentialité des médias reste la leur
(avertissement par média public d'un billet privé, #264 ; l'identifiant seul d'un vivant compte aussi depuis #264).
Détails : [opérations](operations.md#billets-du-blog-de-gramps-web-261), [Gramps Web](gramps-web.md#blog-261).

### Tâches de Gramps Web (#263)

Même raisonnement que les billets : une tâche **publique** (source étiquetée `ToDo`) et sa description sont
lisibles par tout compte Invité dans la vue Tâches. Une tâche de recherche nomme presque toujours des personnes :
privée par défaut (`ajouter_tache`, `ajouter_source` avec `ToDo`) ; titre et description contrôlés comme un
billet, plus l'**identifiant seul** d'une personne présumée vivante ou privée (`I9`, mot entier) et le paramètre
`personnes` ; tâche publique qui en nomme une : **refusée**, avec la liste ; privée : avertissement (« elle ne
doit pas devenir publique en l'état »). Rendre publique une tâche existante repasse par le même contrôle.
Le réglage `GENEALOGISTE_GRAMPS_TACHES` est désactivé par défaut et rien n'est écrit sans proposition validée.

### Vivants dans Gramps Web (#264)

En mode `gramps`, les vivants sont écrits en clair dans Gramps Web, qui **ne les masque pas par rôle** : un compte
Invité (Guest, rôle 0) lit tout ce qui n'est pas privé ; Membre (1) et au-dessus lisent aussi le privé. Le seul
rempart contre un Invité est le drapeau privé, posé objet par objet.

- **Ce que protège le privé** : un objet principal privé est introuvable par toutes les voies (listes, handle,
  `gramps_id`, recherche, rétroliens, `/api/living/`, export) et les références vers lui sont retirées des objets
  visibles. **Ce qu'il ne protège pas** : un objet non privé reste visible même si tout ce qui le référence est
  privé (événement, note, image d'une personne privée) ; d'où un périmètre (personne, familles, événements,
  citations, sources, médias, notes propres, notes générées qui la nomment) calculé par `gramps_proteger_vivants`.
- **Partagés** : un objet lié aussi à un défunt resté visible n'est jamais rendu privé en silence : il est listé
  (`partages`, avec la raison) ; une famille avec un conjoint décédé reste visible (le vivant n'y figure plus) ;
  un texte saisi qui nomme un vivant reste visible et est listé (`residus`).
- **Règle** : pose et retrait seulement par proposition (diff, accord explicite, `arbre_appliquer`, journal,
  annulable) ; `GENEALOGISTE_GRAMPS_PRIVE_VIVANTS` vaut `off` (défaut) ou `propose` ; `auto` est refusé. Le retrait
  au décès est proposé, jamais automatique, et ne retire que ce que le plugin a posé (trace dans le journal local
  des transactions ; aucun attribut écrit dans Gramps).
- **Diagnostic** (`diagnostic(vivants=true)`, explicite : lecture de l'arbre et 30 requêtes `/api/living/` au
  plus) : vivants non privés alors que l'instance a des comptes Invité ou l'inscription libre (comptes seulement),
  privés à retirer, divergence entre la règle du plugin et celle de Gramps ; jamais de nom. Recherche de
  personnes vivantes ouverte (`GENEALOGISTE_VIVANTS_RECHERCHE`) : le constat d'exposition le dit, les vivants
  retrouvés puis ajoutés à l'arbre étant lisibles de la même façon tant qu'ils ne sont pas privés. Par défaut, une ligne
  « non lancé », en `attention` sans rien lire si l'inscription libre est ouverte et le réglage vaut `off`.
- **Limite par version** : avant l'API 3.25.0 (constaté sur 3.13.0), la recherche plein texte trouve encore une
  famille ou un événement partagés en cherchant le nom du vivant (le nom n'est pas renvoyé) : mettre à jour.

- **Marqueur vivant en double** (#311) : une fusion native de Gramps (interface Gramps Web, Gramps Desktop,
  synchro) ou un GEDCOM d'un autre outil peut laisser deux `Genealogiste-Vivant` (ou `Sosa-Vivant`, ou `_VIVANT`)
  de valeurs différentes. La lecture retient **la valeur la plus protectrice** (forcé vivant > déduit > forcé
  décédé) : un `Y` suffit à garder la personne vivante (exports, garde des recherches externes). Aucune écriture
  ordinaire ne retire l'autre valeur ; seule une proposition `marquer_vivant` (ou `dedoublonner_marqueurs`) le
  fait, ligne visible dans le diff, après accord. `arbre_coherence` (`vivant_contradictoire`) et `diagnostic`
  (contrôle `marqueurs`, identifiants seulement ; mode gramps : avec `vivants=true`) le signalent.

Détails, routes amont et constats par image : [Gramps Web](gramps-web.md#vivants-et-privé-264).

## Réseau : seules les adresses publiques

Module `reseau.py` (#42), appliqué par le client HTTP commun (`http.py`) à **toutes** les sources externes
(matchID, WikiTree, Gallica, Wikidata, API Géo, IIIF, ARK…) :

- schémas `http` et `https` uniquement ;
- après résolution DNS, refus des adresses loopback (`127.0.0.0/8`, `::1`), privées (`10/8`, `172.16/12`,
  `192.168/16`, réseaux Docker), link-local (`169.254/16`, dont les services de métadonnées cloud),
  partagées (`100.64/10`), multicast, réservées, non spécifiées (`0.0.0.0`), y compris sous forme IPv4
  mappée en IPv6 ;
- redirections suivies à la main et **revalidées à chaque saut** (5 au plus) : un manifeste IIIF public
  qui redirige vers `127.0.0.1` est refusé avant toute requête interne ;
- un nom non résolu n'est pas bloqué (la requête échouera d'elle-même sans rien atteindre).

Exception voulue (service local, miroir interne) :

```bash
GENEALOGISTE_HOTES_AUTORISES=iiif.local,localhost:8182   # hôte ou hôte:port, séparés par des virgules
```

Le client Gramps Web n'est pas soumis à cette politique : son URL (`GENEALOGISTE_GRAMPS_URL`) vient de la
configuration, pas d'une donnée externe.

## Débit : jamais de requêtes en rafale

`http.py` (#140). Chaque hôte a un intervalle minimal entre deux requêtes, y compris un service d'archives
absent de toute liste : un feuilletage vue après vue (`archives_naviguer` puis `archive_image`) reste espacé.
Ordre de priorité, du plus fort au plus faible :

1. `GENEALOGISTE_DEBITS=hote=secondes,hote2=secondes` (configuration de l'utilisateur) ;
2. `intervalle_requetes` (secondes) d'un service du référentiel `archives_fr.json`, appliqué aux hôtes de
   son `site` et de sa `visionneuse` ;
3. table des services de `politique_acces.py` (matchID, WikiTree, Gallica, Wikidata : 1 s ; API Géo : 0,1 s ;
   voir [politique d'accès par service](#politique-daccès-par-service)) ;
4. `GENEALOGISTE_DEBIT_DEFAUT` pour tout autre hôte (1,5 s par défaut ; 0 désactive).

Le créneau est réservé sous un verrou court puis l'attente se fait hors verrou : un hôte lent ne retarde
pas les requêtes vers les autres. Une redirection suivie est une requête de plus : elle attend le même intervalle
de l'hôte visé (#422). Une valeur invalide arrête le démarrage avec un message nommant la variable.

### Débit partagé entre processus

`http.py`, `cache.py` (#211). Le créneau de chaque hôte est réservé dans le cache SQLite (table `creneaux`),
pas seulement en mémoire : une transaction `BEGIN IMMEDIATE` lit le dernier créneau de l'hôte, calcule
`max(maintenant, dernier + intervalle)` et l'enregistre ; le client attend ensuite son créneau hors de toute
transaction. L'horloge est l'heure murale (`time.time`), commune aux processus d'une même machine et aux
conteneurs d'un même hôte. Tous les serveurs qui partagent le fichier cache (`GENEALOGISTE_CACHE` : session
interactive et campagne `claude -p`, plusieurs conteneurs Docker sur le même volume) respectent donc
**ensemble** l'intervalle de chaque hôte, au lieu de le multiplier par le nombre de processus.

- Verrou SQLite tenu par un autre processus : attente bornée à 5 s, puis repli sur le créneau en mémoire de
  ce processus (l'espacement local est conservé, aucune requête n'est bloquée indéfiniment).
- Créneau enregistré à plus d'une heure dans le futur (horloge reculée) : ignoré.
- Caches distincts (fichiers différents, machines différentes) : aucun partage ; utiliser le même
  `GENEALOGISTE_CACHE` pour que plusieurs serveurs se coordonnent.

### Ralentissement durable après surcharge

Une réponse 429, 502, 503 ou 504 d'un hôte **double** son intervalle pour le reste de la journée (date
locale : jusqu'à minuit, comme le plafond journalier), dans la limite de `GENEALOGISTE_RALENTISSEMENT_MAX`
secondes (60 par défaut ; 0 désactive). Les incidents se cumulent (×2, ×4, ×8…) jusqu'au plafond ; l'état
est persistant (table `ralentissements` du cache SQLite) et partagé entre processus. Un hôte dont
l'intervalle de base est nul (`GENEALOGISTE_DEBITS=hote=0`) n'est pas ralenti.

**Anti-rebond** : un hôte n'est doublé qu'**une fois par fenêtre de 5 minutes** (`ANTI_REBOND = 300` s
dans `http.py`, comptés depuis le dernier doublement). Une rafale d'erreurs d'un même épisode (requêtes
parallèles de plusieurs serveurs, reprises d'un même appel) ne vaut donc qu'un doublement : les réponses
suivantes de la fenêtre sont comptées (nombre d'incidents, dernier statut) et l'erreur indique toujours
l'intervalle courant, mais le facteur n'augmente pas. L'horodatage du dernier doublement (colonne
`double_a`, ajoutée automatiquement aux caches existants) est lu et écrit dans la même transaction que le
facteur : la règle tient entre processus. Un changement de jour repart de ×1 quelle que soit la fenêtre.

- `Retry-After` continue de primer pour l'attente immédiate ; le ralentissement règle le rythme des
  requêtes suivantes.
- L'enveloppe d'erreur indique l'intervalle courant (`intervalle_actuel`, et dans le message) en plus de
  `reessayer_apres`.
- `diagnostic` liste les hôtes ralentis (contrôle `debit` : intervalle, nombre d'incidents, dernier statut).
- `cache_purger("ralentissement")` rétablit le rythme normal de tous les hôtes (écriture, confirmée) ; une
  purge complète `cache_purger()` ne le lève pas. Le lendemain, le rythme normal revient de lui-même.

## Politique d'accès par service

`politique_acces.py` (#211, lot B). Une seule table donne, pour chaque hôte externe, l'**intervalle** minimal
entre deux requêtes, le **plafond** de requêtes émises par jour, la **concurrence** (requêtes simultanées) et
la **référence** (CGU ou documentation d'API, avec sa date de relevé). Le client HTTP (intervalle) et le
plafond journalier la lisent tous deux : aucune autre valeur n'est codée ailleurs. Le référentiel
`archives_fr.json` reste la source de `intervalle_requetes` des services d'archives (validation inchangée).

Chaque valeur porte sa **provenance** :

| Provenance | Sens |
|---|---|
| `sourcee` | valeur prise dans la référence citée (`reference` + `releve_le` obligatoires, sinon refus au chargement) |
| `historique` | valeur historique du plugin, reprise telle quelle (ancienne table `RATE` de `server.py`) |
| `referentiel` | `intervalle_requetes` d'un service du référentiel des archives |
| `environnement` | surcharge par `GENEALOGISTE_DEBITS` ou `GENEALOGISTE_PLAFONDS_JOUR` |
| `defaut` | défaut prudent du plugin (`GENEALOGISTE_DEBIT_DEFAUT`, `GENEALOGISTE_PLAFOND_JOUR_ARCHIVES`, `GENEALOGISTE_PLAFOND_JOUR_DEFAUT`) |

Aucune valeur n'est présentée comme officielle sans référence vérifiée. Quand la documentation d'un service
publie des limites, elles sont relevées dans `limites_documentees` à titre d'information : la valeur
appliquée reste la valeur historique, plus prudente. Le relevé des accès machine (#119,
[acces-machine-archives.md](acces-machine-archives.md), 2026-11-18) ne marque `sourcee` que les valeurs
appliquées égales à une limite publiée : intervalles de matchID et de l'API Géo. Aucun service relevé ne
publie de plafond journalier ni de concurrence applicables : ces valeurs restent des défauts du plugin.

Table au 2026-11-18 (défauts de configuration : intervalle 1,5 s, plafond 1000 requêtes/jour) :

| Hôte | Service | Intervalle | Plafond/jour | Concurrence | Référence (relevé) |
|---|---|---|---|---|---|
| `deces.matchid.io` | matchID | 1 s (sourcée) | 1000 (défaut) | 1 (défaut) | [matchID, API](https://matchid.io/link-api) (2026-11-18) : recherche limitée à une requête par seconde ; sans jeton, nombre d'appels limité |
| `api.wikitree.com` | WikiTree API | 1 s (historique) | 1000 (défaut) | 1 (défaut) | [README de l'API](https://github.com/wikitree/wikitree-api/blob/main/README.md) (2026-11-17) : limites strictes sans `appId`, aucun chiffre publié |
| `gallica.bnf.fr` | Gallica (BnF) | 1 s (historique) | 1000 (défaut) | 1 (défaut) | — (aucune limite chiffrée trouvée sur [api.bnf.fr](https://api.bnf.fr/fr/api-gallica-de-recherche)) |
| `oai.bnf.fr` | BnF, entrepôt OAI-PMH des documents numérisés (OAI-NUM, #430) | 2 s (défaut) | 1000 (défaut) | 1 (défaut) | [OAI-NUM](https://www.bnf.fr/fr/recuperer-des-notices-descriptives-de-documents-numerises-en-dublin-core-oai-num) (2026-12-07) : canal de moissonnage officiel, aucune limite publiée ; repli de `gallica_notice` (une requête `GetRecord` par notice) ; **HTTP en clair** (`http://oai.bnf.fr/oai2/OAIHandler`, aucune réponse en HTTPS à cette date) : métadonnées publiques en lecture seule, seul l'ARK du document est envoyé ([presse ancienne](presse-ancienne.md#repli-oai-pmh-de-gallica_notice)) |
| `query.wikidata.org` | Wikidata Query Service | 1 s (historique) | 1000 (défaut) | 1 (défaut) | [User Manual, Query limits](https://www.mediawiki.org/wiki/Wikidata_Query_Service/User_Manual#Query_limits) (2026-11-17) : 60 s de calcul/min, 30 erreurs/min, 5 requêtes parallèles par IP |
| `geo.api.gouv.fr` | API Géo | 0,1 s (sourcée) | 1000 (défaut) | 1 (défaut) | [FAQ data.gouv.fr](https://guides.data.gouv.fr/foire-aux-questions) (2026-11-18) : 10 requêtes/s par IP (API Découpage administratif) ; la [fiche data.gouv.fr](https://www.data.gouv.fr/dataservices/672cf6946a8456f417812b0f) annonce 50 appels/s : la plus stricte est retenue |
| `api-lannuaire.service-public.fr` | Annuaire de l'administration (service-public.gouv.fr, DILA, #476) | 1 s (défaut) | 1000 (défaut) | 1 (défaut) | [jeu de données](https://www.data.gouv.fr/datasets/service-public-fr-annuaire-de-l-administration-base-de-donnees-locales/) (2026-12-18) : Licence Ouverte 2.0, aucune limite de débit publiée ; seul `repertoire_rechercher` l'interroge (commune, code INSEE ou département, jamais une donnée de personne ; [répertoire des services](courrier.md#répertoire-des-services)) |
| `www.insee.fr` | INSEE (fichiers du COG) | 1,5 s (défaut) | 1000 (défaut) | 1 (défaut) | — |
| `n2t.net` | N2T (registre des NAAN ARK) | 1,5 s (défaut) | 1000 (défaut) | 1 (défaut) | — |
| `forum-archivesdepartementales.lenord.fr` | Forum des AD59 (veille des ajouts, #380) | 10 s (défaut) | 20 (défaut) | 1 (défaut) | — (`robots.txt` : HTTP 404 au 2026-11-27, aucune règle ni limite publiée ; [veille des AD59](veille-ad59.md)) |
| `agatha.arch.be` | Archives de l'État en Belgique (AGATHA, #420) | 3 s (défaut) | 100 (défaut) | 1 (défaut) | [aide AGATHA](https://agatha.arch.be/fr/help/) (2026-12-02) : téléchargement limité à 100 actes par jour, aucune limite publiée pour la recherche ; 100 requêtes par jour pour la recherche, les fiches et les manifestes ([archives belges](archives-belges.md)) |
| `i3f.arch.be` | Archives de l'État en Belgique (images AGATHA, #422) | 3 s (défaut) | 200 (défaut) | 1 (défaut) | [aide AGATHA](https://agatha.arch.be/fr/help/) (2026-12-02) : compte obligatoire, 100 actes par jour ; au plus 100 images par jour (compteur dédié) et 200 requêtes avec les `info.json`, seulement par `agatha_image` ([images AGATHA](#images-agatha--session-plafond-et-referer)) |
| `search.rediffusion.anom.ligeo-archives.com` | ANOM, moteur de l'état civil (Ligeo, #429) | 5 s (défaut) | `GENEALOGISTE_PLAFOND_JOUR_ARCHIVES` (1000) | 1 (défaut) | [robots.txt du formulaire](https://recherche-bases-anom.culture.gouv.fr/robots.txt) (2026-12-07) : `Crawl-delay: 5`, repris pour le moteur, qui ne publie ni `robots.txt` ni limite ; taille de page refusée au-delà de 99 |
| hôtes du référentiel des archives (sous-domaines compris, hors type « autre ») | service du référentiel | `intervalle_requetes` (référentiel ; ANOM : 5 s sur `recherche-anom` et `recherche-bases-anom`, `Crawl-delay` de leurs robots.txt) sinon 1,5 s (défaut) | `GENEALOGISTE_PLAFOND_JOUR_ARCHIVES` (1000) | 1 (défaut) | référentiel ([archives.md](archives.md)) |
| tout autre hôte (IIIF, visionneuses…) | — | `GENEALOGISTE_DEBIT_DEFAUT` (1,5 s) | `GENEALOGISTE_PLAFOND_JOUR_DEFAUT` (1000) | 1 (défaut) | — |

**Services de contexte historique** (#285, référentiel `sources_contexte.json`,
[contexte-historique.md](contexte-historique.md#services-de-contexte)) : chaque hôte d'un point d'accès est
déclaré dans la table (catégorie `contexte`, service « … (contexte) »), avec l'intervalle
`GENEALOGISTE_DEBIT_DEFAUT` et le plafond `GENEALOGISTE_PLAFOND_JOUR_DEFAUT` (provenance « défaut » : aucune
limite publiée relevée) ; `gallica.bnf.fr` et `query.wikidata.org` gardent leur ligne ci-dessus. Hôtes :
`api.archives-ouvertes.fr`, `api.isidore.science`, `oai.persee.fr`, `data.persee.fr`, `oai.openedition.org`, `www.sudoc.abes.fr`,
`www.idref.fr`, `theses.fr`, `catalogue.bnf.fr`, `data.bnf.fr`, `api.openalex.org`, `api.crossref.org`,
`api.europeana.eu`, `api.nakala.fr`, `fr.wikipedia.org`, `query.wikidata.org`, `api.insee.fr`, `data.geopf.fr`,
`culture.data.gouv.fr`, `gallica.bnf.fr`, `www.loc.gov`, `catalog.archives.gov`. Un service désactivé, en lien
seulement, protégé ou sans sa clé requise n'émet aucune requête ; les clés `GENEALOGISTE_CLE_*` et
`GENEALOGISTE_CROSSREF_MAILTO` (vide par défaut) ne sont jamais journalisées, écrites ni renvoyées par un outil.

**Base Cassini (#349)** : `cassini_preparer` et `cassini_installer` interrogent `api.nakala.fr`, déjà déclaré
(service `NAKALA` du référentiel, mêmes intervalle, plafond journalier et délais que les autres requêtes, par le
client HTTP commun ; aucun nouvel hôte). Requêtes : `GET /datas/10.34847/nkl.e0556oog` (métadonnées, une par
préparation, une par installation, jamais mises en cache) et `GET /data/10.34847/nkl.e0556oog/<sha1>` (le fichier,
une fois par installation, jamais mis en cache). Aucune donnée de personne, de lieu ni de recherche n'est envoyée :
ces outils n'ont aucun paramètre de personne (pas de garde « vivants » à poser). Service `NAKALA` désactivé
(`GENEALOGISTE_CONTEXTE_SERVICES`) ou mode hors ligne : aucune requête. Ensuite, la lecture par `lieu_historique`
est locale et n'émet rien.

Un test dérive des modules `sources/` (et des URL COG de la configuration) la liste des hôtes réellement
interrogés et exige qu'ils soient tous déclarés (table ou référentiel) ; un hôte dynamique (manifeste IIIF
d'un tiers) tombe sur le défaut explicite.

**Surcharges** (priorité décroissante) :

- intervalle : `GENEALOGISTE_DEBITS=hote=secondes,…` > `intervalle_requetes` du référentiel > table >
  `GENEALOGISTE_DEBIT_DEFAUT` ;
- plafond/jour : `GENEALOGISTE_PLAFONDS_JOUR=hote=requetes,…` > table > `GENEALOGISTE_PLAFOND_JOUR_ARCHIVES`
  (hôtes d'archives) > `GENEALOGISTE_PLAFOND_JOUR_DEFAUT` (tout autre hôte) ; 0 désactive.

**Concurrence** : tous les outils qui utilisent le client HTTP des sources sont sérialisés par le verrou
d'appel « sources » (outils réseau de collecte) ou prennent aussi ce verrou (`outils.VERROU_EXCLUSIF`) ; les
outils d'arbre du verrou général (#447) et les lectures sans verrou n'utilisent pas ce client. Le client n'émet
donc jamais deux requêtes en parallèle ; la valeur 1 est donc la contrainte effective par processus (et l'intervalle partagé espace les
départs entre processus). Elle est consignée pour une éventuelle parallélisation, sans sémaphore aujourd'hui.

**Visibilité** : `diagnostic` (contrôle `politique_acces`) liste la politique effective de chaque service
nommé et des hôtes surchargés, avec la provenance de chaque valeur, les défauts par catégorie et la
consommation du jour ; `archives_service` ajoute `politique_acces` pour le site et la visionneuse du service.

## Identification : User-Agent et contact facultatif

`config.py` (#211, lot D). Chaque requête externe (sources, archives, IIIF, ainsi que Gramps Web) porte
l'en-tête `User-Agent` suivant, de la forme produit + commentaire (RFC 9110) :

```text
genealogiste-mcp/<version> (plugin Claude Code; usage genealogique personnel)
```

**Contact facultatif** : `GENEALOGISTE_CONTACT` (adresse électronique ou URL fournie par l'utilisateur) est
ajouté à la fin du commentaire, pour qu'un service puisse joindre l'utilisateur au lieu de le bloquer :

```text
genealogiste-mcp/<version> (plugin Claude Code; usage genealogique personnel; contact: contact@example.org)
```

- **Opt-in, jamais de valeur par défaut** : absente ou vide, l'en-tête est identique, octet pour octet, à
  celui sans contact. Le plugin n'invente ni ne déduit aucun contact (compte Git, adresse système…).
- **Donnée personnelle** : le contact est envoyé à **chaque hôte externe** interrogé (services d'archives,
  matchID, WikiTree, Gallica, Wikidata, API Géo, INSEE, manifestes IIIF de tiers…), qui peut le conserver
  dans ses journaux. Préférer une adresse dédiée à cet usage plutôt qu'une adresse personnelle principale.
- **Jamais journalisé** : ni dans le journal de recherche, ni dans le journal d'exploitation. `diagnostic`
  n'indique que son état (`valeurs.contact_user_agent` : `absent`, `configuré`, `rejeté`, `ignoré`), et
  `make check` de même ; la valeur n'est jamais affichée.
- **Validation** : espaces de début et de fin retirés ; refus d'une valeur de plus de 200 caractères, non
  ASCII, contenant un caractère de contrôle (dont retour chariot et saut de ligne) ou l'un de `(`, `)`, `;`,
  `\` (qui sortiraient du commentaire de l'en-tête). Une valeur refusée est **ignorée** (User-Agent sans
  contact), sans bloquer le démarrage, et signalée par `diagnostic` (contrôle `configuration`, état
  `attention`, avec le motif mais sans la valeur).
- **User-Agent explicite** : si `GENEALOGISTE_USER_AGENT` est défini, il est envoyé **tel quel** et le contact
  n'y est jamais ajouté ; `diagnostic` signale alors le contact comme ignoré. Pour combiner les deux, inclure
  le contact dans `GENEALOGISTE_USER_AGENT`.

**Filtre de WikiTree contre les robots d'IA (#253)** : depuis novembre 2026, `api.wikitree.com` renvoie une
page 403 « Error 403 - Access Blocked » (« problems with AI-scraping bots ») à tout User-Agent contenant
« claude », donc au User-Agent par défaut. Le plugin la reconnaît comme blocage (`bloque_antirobot`,
protection `blocage robots IA`) : tâche manuelle, coupe-circuit, aucun réessai. **Le User-Agent n'est pas
modifié pour passer ce filtre** : masquer l'outil reviendrait à contourner une décision délibérée du site.
Voie légitime : écrire à WikiTree (info@wikitree.com) en citant l'`appId` pour demander son autorisation ;
en attendant, consulter WikiTree depuis son navigateur et reprendre le relevé avec `source_collee`.

## Plafond journalier par hôte et budget d'enquête

`budget.py`, `http.py`, `cache.py` (#157, étendu à tous les hôtes par #211).

- **Plafond journalier** : au plus `GENEALOGISTE_PLAFOND_JOUR_ARCHIVES` requêtes **émises** par jour (date
  locale) vers chaque hôte d'un service d'archives du référentiel (`site` et `visionneuse`, sous-domaines
  compris ; pas les services de type « autre » : matchID, Gallica, RetroNews, FranceArchives), et au plus
  `GENEALOGISTE_PLAFOND_JOUR_DEFAUT` vers tout autre hôte (API comprises) ; `GENEALOGISTE_PLAFONDS_JOUR`
  règle un hôte précis ([politique d'accès par service](#politique-daccès-par-service)). Défauts
  **1000**, 0 désactive. Indépendant de toute enquête, il s'applique aussi aux appels interactifs.
  Compteur persistant dans la table `compteurs_jour` du cache SQLite (survit aux redémarrages, partagé
  entre serveurs, transaction par requête ; jamais vidé par `cache_purger`). Une réponse servie par le cache
  ne compte pas ; chaque essai et chaque redirection compte. Au plafond, la requête n'est **pas envoyée** :
  enveloppe d'erreur tracée au journal, `reessayer_apres` = secondes jusqu'à minuit.
  **Pourquoi 1000** : une vue lue coûte 1 à 3 requêtes (manifeste ou `info.json`, image) et une fenêtre de
  navigation 1 à 2 ; 1000 requêtes permettent de feuilleter et lire plusieurs centaines de vues dans la
  journée, plus qu'une séance humaine attentive, alors que la visionneuse du service charge elle-même des
  dizaines de tuiles par vue. Le plafond ne gêne donc pas l'usage interactif ; il arrête une boucle
  autonome qui feuilletterait un fonds entier. Avec le débit (1,5 s par défaut), 1000 requêtes
  représentent au moins 25 minutes de requêtes continues.
  **Pourquoi 1000 pour les API** : une recherche multi-sources émet une requête par source, une fiche
  WikiTree ou une requête Wikidata une ou deux ; le budget d'une enquête est de 200 requêtes par hôte. 1000
  requêtes par jour couvrent donc plusieurs enquêtes complètes, et bien davantage en usage interactif,
  puisque les réponses servies par le cache (30 à 365 jours selon la source) ne comptent pas. Le plafond
  borne en revanche une boucle autonome : à 1 s d'intervalle, 1000 requêtes représentent au moins
  17 minutes de requêtes continues vers le même service. Un usage légitime plus intense (structuration de
  milliers de lieux par l'API Géo) se règle par `GENEALOGISTE_PLAFONDS_JOUR=geo.api.gouv.fr=5000`.
- **Budget d'enquête** : avec `enquete=<id>`, tout outil réseau de collecte du catalogue
  (`outils.BUDGET_ENQUETE`, dérivé de `outils.OUTILS` ; exemptions motivées dans `outils.HORS_BUDGET`) est
  mesuré côté serveur : l'enveloppe de `serveur_mcp.py` ajoute le paramètre facultatif `enquete` et exécute
  l'appel sous la mesure (#211). Une requête qui dépasserait le budget de l'hôte est refusée **avant
  l'envoi** (voir [enquetes.md](enquetes.md#budget-et-arrêt-propre)). Dimensions : `images` et
  `requetes_par_hote` ; la durée et le coût estimé ne sont plus des limites (le coût réel :
  `--max-budget-usd` côté client).

## Reprises automatiques : jamais de doublon

`http.py` (#50). Une requête est rejouée (backoff exponentiel, `Retry-After` respecté) :

| Requête | Rejouée après |
|---|---|
| GET, HEAD, OPTIONS, ou POST de pure lecture déclaré `idempotent=True` (WikiTree) | erreur réseau, 429, 502, 503, 504 |
| Autre POST (ex. dépôt d'un lot matchID) | seulement si elle n'est certainement pas partie : connexion impossible, 429 |

Dans les autres cas (délai de réponse dépassé, 502/503/504), l'outil renvoie une erreur
« **résultat indéterminé** » : la requête a pu être traitée ; vérifier côté service avant de recommencer.

**Plafond de durée** (#141) : un appel ne bloque jamais au-delà de `GENEALOGISTE_HTTP_DUREE_MAX` (60 s par
défaut), attentes et essais compris ; le délai de chaque essai est borné par le temps restant. `Retry-After`
est lu en secondes ou en date HTTP. Si l'attente demandée dépasse le temps restant, ou après le dernier essai
(aucune attente inutile), l'outil renvoie aussitôt une enveloppe d'erreur avec `reessayer_apres` (secondes),
tracée au journal : passer à une autre source et revenir plus tard, sans relancer en boucle.

| Variable | Défaut | Rôle |
|---|---|---|
| `GENEALOGISTE_HTTP_TIMEOUT` | 30 | délai d'un essai (s) |
| `GENEALOGISTE_HTTP_TENTATIVES` | 5 | essais au plus (requête rejouable) |
| `GENEALOGISTE_HTTP_DUREE_MAX` | 60 | plafond d'un appel d'outil (s) |
| `GENEALOGISTE_RALENTISSEMENT_MAX` | 60 | intervalle maximal (s) d'un hôte ralenti après 429/5xx ; 0 désactive |
| `GENEALOGISTE_EXCLUSION_ANTIROBOT` | 604800 | exclusion (s) d'un hôte dont le défi anti-robot persiste ; 0 = pause seule |

## Échecs mémorisés, coupe-circuit, caches bornés

`http.py`, `cache.py`, `menage.py` (#142).

- **Cache négatif** : un 403, 404 ou 429 d'une requête rejouable est mémorisé par URL
  (`GENEALOGISTE_CACHE_ECHEC`, 900 s ; pour un 429, la durée du `Retry-After`). L'appel suivant échoue sans
  requête ; l'enveloppe porte `echec_memorise: true`, `depuis_cache: true` et `reessayer_apres`.
  `cache_purger(<source>)` oublie aussi les échecs de cette source. Une erreur 5xx n'est pas mémorisée.
- **Coupe-circuit** : après un défi reconnu (Cloudflare, hCaptcha, reCAPTCHA, DataDome, page d'attente ou
  Anubis, ce dernier quel que soit son statut HTTP — #196), même servi en HTTP 200 ou 503, l'hôte entier est mis en pause. La détection précède le décodage, la mise
  en cache du contenu et les reprises HTTP ; un défi 503 ne déclenche donc aucune nouvelle tentative.
  La pause dure `GENEALOGISTE_COUPE_CIRCUIT` secondes (1800 par défaut) : les appels suivants échouent
  aussitôt avec la raison, l'heure de
  reprise et `coupe_circuit: true`, sans retenter le site. `cache_purger("coupe_circuit")` lève la pause.
  Aucun contournement n'est tenté. Une page de blocage générée par Cloudflare (structure `cf-error-details`,
  ex. erreur 1020) est reconnue en 403 seulement ; servie en 5xx, elle signale une panne de l'origine (#150).
- **Vérification Naoned / Mnesys** (#489) : la page « Vérification de votre navigateur… » (preuve de travail
  JavaScript, cookie `js_challenge_pow`) est reconnue en HTTP 200, 403 ou 503 par trois marqueurs réunis dans un
  même script (`js_challenge_pow=`, `js_challenge_tries`, `document.cookie`), sous le nom de protection
  « preuve de travail Naoned ». Une page qui cite ces noms dans son texte n'est pas un défi. **Le plugin ne
  calcule pas la preuve, ne dépose ni ne rejoue aucun cookie et ne modifie pas son User-Agent** : la première
  réponse arrête les requêtes vers l'hôte (coupe-circuit, puis exclusion si le défi persiste), si bien qu'aucun
  réessai n'entame le plafond journalier. Ces services répondent aussi par un **403 à corps vide** au User-Agent
  du plugin. Un tel refus ne se distingue pas seul d'un refus ordinaire : il n'est rapporté comme
  `bloque_antirobot` que sur un hôte dont le référentiel déclare `protection: preuve_de_travail`, ou sur lequel
  la page de vérification a été observée depuis moins de 30 jours ; partout ailleurs, et dès que le 403 porte un
  corps, il reste un refus ordinaire. Décision et options écartées : [ADR 0001](adr/0001-defis-anti-robot.md).
- **Exclusion durable** (#150) : chaque défi est consigné par hôte dans le cache SQLite (table
  `defis_antirobot` : protection, URL, statut HTTP, première et dernière détection, nombre). Un défi
  observé de nouveau dans les 30 jours après le précédent — il a donc persisté après la pause — exclut
  l'hôte `GENEALOGISTE_EXCLUSION_ANTIROBOT` secondes (604800, soit 7 jours, par défaut ; 0 = pause seule) :
  aucune requête n'est émise, l'enveloppe porte `exclusion: true` et `exclu_jusqu_au` (UTC). L'exclusion
  survit au redémarrage et à une purge complète du cache ; `cache_purger("coupe_circuit")` la lève (nouvel
  essai explicite, l'historique reste) et `cache_purger("antirobot")` oublie l'historique. Cet historique
  vaut pour l'adresse réseau de cette installation : `archives_service` l'expose sous `defi_observe`, à
  côté de `acces_vps` (mesure de recette), sans le confondre avec elle. La sonde de `diagnostic` consigne
  ses défis mais n'exclut jamais.
- **Suite sans navigateur** : les enveloppes portent `statut: bloque_antirobot`, `service`, `protection`,
  `date_detection` (UTC), l'URL effective, une `tache_manuelle`, `bloque: "anti-robot"`, une `consigne`
  (vue fournie par l'utilisateur puis `media_enregistrer`) et `suite`, exploitable par le modèle sans
  navigateur côté serveur : `relancer: false`, `navigateur_serveur: false`, lien à `ouvrir` par
  l'utilisateur depuis son poste, ce qu'il faut relever, outils de `reprise` (`source_collee`,
  `piece_archiver`, `media_enregistrer`) et levée explicite. Cette tâche et la provenance du défi
  sont conservées au journal (`journal_lister(statut="bloque_antirobot")`), y compris après passage dans
  un adaptateur ou réutilisation du coupe-circuit. Avec `enquete=<id>`, la consultation devient une tâche
  manuelle `a_faire` de l'enquête (une par URL bloquée, champ `url`), reprise par `enquete_reprendre` ;
  l'enveloppe renvoie son `id`. L'agent poursuit les autres pistes, puis reprend avec `source_collee` ou
  `piece_archiver` sur un fichier local fourni depuis un accès autorisé.
- **Proxy sortant** : aucun nouveau mécanisme de proxy résidentiel, rotation d'adresse ou reprise via
  une autre identité n'est ajouté. Les variables proxy standard du transport restent des paramètres de
  déploiement réseau ; elles ne doivent pas servir à contourner un refus. Une éventuelle sortie vers
  la connexion de l'utilisateur reste un chantier distinct, à examiner avec les conditions du service.
- **Taille** : entrées expirées purgées au démarrage et à chaque `cache_purger` ; cache SQLite plafonné à
  `GENEALOGISTE_CACHE_MAX_MO` (500) et `cache-images` à `GENEALOGISTE_CACHE_IMAGES_MAX_MO` (2000), les plus
  anciennes d'abord (0 = aucun plafond). Les pièces archivées (répertoire des médias) ne sont jamais touchées.

## Transport HTTP du serveur MCP : jeton

Module `auth.py` (#52). En `stdio` (plugin Claude Code), rien ne change. En HTTP (`--transport
streamable-http` ou `sse`) :

| Variable | Effet |
|---|---|
| `MCP_TOKEN` | jeton exigé sur chaque requête : `Authorization: Bearer <jeton>` (sinon 401). Générer : `openssl rand -hex 32` |
| `MCP_SANS_AUTH=1` | dérogation explicite : démarrage sans jeton sur une adresse non locale |

Sans jeton ni dérogation, le serveur **refuse de démarrer** s'il écoute ailleurs que sur `127.0.0.1`,
`::1` ou `localhost`.

| Déploiement | Réglage par défaut |
|---|---|
| `make run-http`, `genealogiste-mcp --transport streamable-http` | écoute sur 127.0.0.1, jeton facultatif |
| `docker-compose.yml` | le conteneur écoute sur `0.0.0.0` mais le port n'est publié que sur `127.0.0.1` : `MCP_TOKEN` exigé par défaut, y compris sur le réseau interne Docker |
| `docker-compose.portainer.yml` | `MCP_BIND` configurable : `MCP_TOKEN` exigé (`MCP_SANS_AUTH=0`) |

Client Claude Code avec jeton :

```bash
claude mcp add --transport http genealogiste http://127.0.0.1:8765/mcp --header "Authorization: Bearer $MCP_TOKEN"
```

**Mise à jour d'une stack Portainer existante** : sans `MCP_TOKEN`, le conteneur s'arrête au démarrage avec
le message « Refus de démarrer… ». Définir `MCP_TOKEN` (recommandé) ou, si `MCP_BIND=127.0.0.1` ou derrière
un proxy authentifiant, `MCP_SANS_AUTH=1`.

## Arbre et dépôt Git : écritures sûres

- **Verrou** : `arbre_appliquer` s'exécute sous un verrou exclusif (`<données>/.genealogiste.lock`, `flock`),
  entre processus et entre fils. Vérification de l'empreinte, écriture, commit et consommation du jeton forment
  un tout : deux applications concurrentes ne peuvent pas réussir sur la même base.
- **Instantané unique** : le diff et l'empreinte d'une proposition sont calculés sur le même texte lu.
- **Diff concis** (#124) : le diff est découpé par enregistrement de niveau 0, sans contexte débordant sur
  l'enregistrement voisin. Sont détaillés les enregistrements visés par les opérations (identifiants, `$x`
  résolus, objets créés), ceux qui contiennent un événement visé (UID) et ceux dont une ligne modifiée cite une
  cible. Les autres restent signalés : notes hors cible comptées et nommées sans contenu, autres
  enregistrements sur une ligne `+a/-b`. Chaque ligne est plafonnée à 300 caractères (« … (+N car.) »), le
  tout à 400 lignes. Le contenu écrit reste exactement celui de la proposition (jeton, empreinte inchangés).
- **Écriture atomique** : fichier temporaire du même répertoire, `fsync`, puis `os.replace`. Jamais d'arbre
  tronqué.
- **Reprise** : si le commit échoue, l'arbre précédent est restauré et le jeton reste valable ; le résultat
  distingue `ecrit` et `commite`. Une annulation (`git revert`) en échec est abandonnée (`revert --abort`).
- **Indexation explicite** : jamais de `git add -A`. Un commit d'arbre ne contient que `arbre.ged` ; le journal
  est versionné dans un commit à part (une annulation n'efface pas d'entrées du journal), un rapport dans le
  sien. `.gitignore` est complété à chaque démarrage, même s'il existait (`.env`, `.env.*`, `*.token`, `*.key`,
  `*.pem`, `.propositions/`, `exports/`, `*.sqlite`, verrou, temporaires).
- **Aperçu d'annulation** : `arbre_annuler_modification` montre le diff complet du commit et la liste
  `fichiers_annules` ; `attention` signale tout fichier autre que l'arbre.
- **Journaux JSONL** (`journal.jsonl`, `gramps-transactions.jsonl`) : ajout avec `flush` + `fsync` ; une ligne
  tronquée par un arrêt est ignorée et signalée (`journal_lister` : `avertissement` en tête), les autres entrées
  restent lisibles.

Tests : `tests/test_ecritures.py`.

## Images AGATHA : session, plafond et Referer

`sources/agatha.py`, `http.py` (`gardes_hote`), #422 ; détail et marche à suivre :
[archives-belges.md](archives-belges.md#images--téléchargement-encadré).

Les Archives de l'État en Belgique exigent un compte pour voir les images et limitent le téléchargement à 100
actes par jour, pour un usage personnel. Leur service d'images (`i3f.arch.be`) ne vérifie pourtant que l'en-tête
`Referer` de la visionneuse : sans lui HTTP 403, avec lui HTTP 200, session ou non. Le plugin envoie cet en-tête,
ce qui revient à se présenter comme la visionneuse du site ; il le fait seulement pour un utilisateur réellement
connecté, et applique lui-même les règles que le service ne vérifie pas. **L'accord des Archives de l'État pour
cet accès machine n'est pas encore obtenu** : l'adaptateur est un choix du mainteneur, pour un usage personnel, et
sera retiré s'ils le demandent.

Une garde d'hôte du client HTTP est franchie juste avant chaque requête réellement émise vers `i3f.arch.be`,
redirections comprises, d'où qu'elle vienne. Elle refuse, sans rien envoyer :

1. toute requête hors du flux d'`agatha_image` (classe « écriture » : accord demandé à chaque appel ; refusé avec
   `GENEALOGISTE_ECRITURE=interdite`) : `archive_image`, `piece_archiver`, `archives_planche` ou un lien direct ne
   téléchargent jamais une image AGATHA, ils relisent seulement le cache local ;
2. toute requête sans session ouverte par `agatha_connexion` dans cette session du serveur ;
3. toute image au-delà de **100 par jour civil** : compteur `agatha:images` de la table `compteurs_jour`
   (persistant, partagé entre serveurs, hors de `cache_purger`). Toute image demandée compte, même refusée par le
   service ; `info.json` ne compte pas comme image mais franchit la même garde et le plafond de l'hôte (200).

Passé ces contrôles, la garde ajoute `Referer: https://agatha.arch.be/viewer` à **cette requête seulement** :
l'en-tête n'est jamais posé sur le client, ne part vers aucun autre hôte et ne suit pas une redirection. Le cookie
de session reste sur `agatha.arch.be` ; l'identifiant et le mot de passe ne sont ni journalisés ni mis en cache.
Débit : 3 s entre deux requêtes vers chaque hôte, sans reprise automatique. Chaque appel d'`agatha_image` est
tracé au journal (source `agatha`). La mention « AGR Copyright — usage personnel ; reproduction soumise à
redevance » accompagne l'image (réponse, note compagnon) et est rappelée avant tout billet ou récit publié.

## Courrier SMTP : identifiants hors du modèle

`courrier/smtp.py`, `courrier/brouillons.py`, #470 ; usage et réglages : [courrier.md](courrier.md).

`courrier_envoyer` est le seul outil qui émet un courrier électronique, au nom de l'utilisateur et avec les
identifiants de sa boîte ; `courrier_repondre` (#478) ne prépare qu'un brouillon. Règles appliquées par le code :

1. **Identifiants lus par le module d'envoi seulement.** `GENEALOGISTE_SMTP_HOTE`, `_PORT`, `_UTILISATEUR`,
   `_MOT_DE_PASSE`, `_EXPEDITEUR` (et les options `_SECURITE`, `_COPIE`, `_IMAP_*`) viennent du `.env` local, chargé
   dans l'environnement du serveur ; `courrier/smtp.py` les lit au moment de l'envoi. Ils ne sont pas des champs de
   `Config` : ni la configuration effective, ni `diagnostic`, ni `make check` ne peuvent les rendre. Ces deux
   derniers affichent « présent » ou « absent » par variable, hôte et compte compris.
2. **Rien ne revient au modèle que le résultat.** `smtp.envoyer` ne lève jamais : il rend `envoye: true` (et l'état
   de la copie) ou `envoye: false` avec une erreur rédigée par le module (cause, remède, code du serveur), sans
   trace d'exécution. Toute réponse du serveur citée passe par `smtp.masquer` : mot de passe sous forme brute, en
   base64 (AUTH LOGIN, AUTH PLAIN) et encodé dans une URL, remplacé par `***`. Le journal de recherche reçoit
   l'id de la note, l'adresse et l'objet ; la note ne reçoit que `envoye_le`.
3. **Jamais en clair.** TLS implicite (`ssl`) ou STARTTLS obligatoire, contexte `ssl.create_default_context()`
   (certificat et nom d'hôte vérifiés, non désactivable). Un serveur sans STARTTLS : refus avant l'authentification.
4. **Un courrier, un destinataire, un accord.** Classe « écriture » (effet « identifiants ») : le hook demande
   l'accord à chaque appel, sans branche dispensée ; le serveur refuse avec `GENEALOGISTE_ECRITURE=interdite`.
   `destinataire` et `objet` sont contrôlés (une seule adresse, une seule ligne : pas d'injection d'en-tête). Une
   note dont `envoye_le` est renseigné n'est jamais renvoyée. Les identifiants de fil d'une réponse
   (`en_reponse_a`, `references`) sont contrôlés à l'envoi (`smtp.mid_sur` : `<…@…>` sans espace, guillemet,
   crochet ni accent grave) : une note retouchée ne peut injecter aucun en-tête.
5. **Vivants.** `personne` est obligatoire, sauf courrier institutionnel déclaré par `sans_personne=true` (note
   `sans_personne: "oui"`, aucun `personne_id`) : la garde y est plus stricte (`_garde_sans_personne` : tout
   vivant de l'arbre nommé dans l'objet ou le texte est refusé, même recherche ouverte ; seule dispense, le
   signataire désigné par l'utilisateur, `GENEALOGISTE_SIGNATAIRE`, connu de l'arbre et non exclu) et le destinataire est
   limité à un contact vérifié, non appris d'un envoi et portant une source, d'une fiche institutionnelle du
   répertoire (`_refus_destinataire_sans_personne`), quel que soit `GENEALOGISTE_VIVANTS_CONTACT` ; les deux contrôles sont rejoués à l'envoi sur la note relue, et une
   note sans `personne_id` ni marque reste refusée (`test_courrier.py`, « courrier institutionnel sans
   personne »). Seule exception à « rien ne revient au modèle » : l'adresse d'envoi (`smtp.expediteur`, vide si
   absente ou invalide) est rendue par `courrier_proposer` et `courrier_repondre` pour être contrôlée avant
   l'accord, et rappelée par `courrier_envoyer` après un envoi réussi ; hôte, compte et mot de passe ne le sont
   jamais, et `diagnostic` comme `make check` n'affichent toujours que « présent » ou « absent ». `courrier_proposer` refuse avant toute écriture, et `courrier_envoyer`
   rejoue la garde (`_garde`, `GARDE_VIVANTS`) sur la note relue au moment de l'envoi : `personne_id` inconnu,
   absent (hors note `sans_personne: "oui"`) ou présumé vivant, ou texte désignant un vivant de l'arbre : refus, aucune connexion. Comme pour les
   autres outils gardés, un texte qui nomme la personne décédée désignée par l'identifiant est accepté.
6. **Notes.** `courrier_proposer` (classe « proposition ») crée une note nouvelle dans `<notes>/courriers/`, en
   création exclusive : rien n'est écrasé. L'id reçu par `courrier_envoyer` est un nom de fichier simple, confiné à
   ce dossier (`chemins.nom_simple`, `chemins.sous`).

### Interdire la lecture du `.env` à Claude Code

Le serveur MCP ne rend jamais le mot de passe ; il reste à empêcher l'agent de lire le fichier lui-même. Ajouter
une règle de refus dans les réglages de Claude Code : `.claude/settings.json` du projet où vous travaillez (ou
`~/.claude/settings.json` pour tous vos projets, le `.env` des données étant hors de tout projet).

```json
{
  "permissions": {
    "deny": [
      "Read(./.env)",
      "Read(./.env.*)",
      "Read(~/.local/share/genealogiste/.env)"
    ]
  }
}
```

Adapter le dernier chemin à `GENEALOGISTE_DATA_DIR` ou à `GENEALOGISTE_ENV_FILE` (`~/` : dossier personnel ; `//` :
chemin absolu). Une règle `deny` l'emporte sur toute autorisation et vaut pour les outils de fichiers de Claude
Code (lecture, recherche). Elle ne couvre pas un sous-processus lancé par une commande shell (`cat`, un script) :
garder la confirmation des commandes Bash, ou activer le bac à sable de Claude Code, qui applique ces refus au
niveau du système. Préférer aussi un **mot de passe d'application** dédié au plugin, révocable sans changer celui
du compte.

Limites : le serveur SMTP est celui que l'utilisateur configure ; la politique « adresses publiques seulement »
du client HTTP ne s'y applique pas (un relais local est légitime). Le contenu du courrier quitte la machine pour un
tiers : c'est l'objet de l'accord demandé à chaque envoi, à donner après relecture du destinataire et du texte.

Tests : `tests/test_courrier.py` (SMTP et IMAP simulés, aucun réseau) : envoi nominal, TLS, copie, échecs sans
fuite du mot de passe dans les réponses, les journaux, les notes ni la configuration, refus pour un vivant,
accord requis, `envoye_le`.

## Courrier : répertoire des services

`courrier/repertoire.py`, `sources/annuaire.py`, #476 ; usage et format : [courrier.md](courrier.md#répertoire-des-services).
Le répertoire décide à qui un courrier part : le risque est qu'une adresse y entre sans que l'utilisateur l'ait
voulue.

1. **Données de l'utilisateur.** Fiches Markdown de `<notes>/repertoire/`, jamais dans le dépôt du plugin ;
   sauvegardées et restaurées avec les notes. Chemins confinés (`chemins.sous`), noms assainis, liens symboliques
   sortants ignorés à la lecture.
2. **Écritures additives.** Création exclusive d'une fiche ; pose d'une ligne du frontmatter (`dernier_usage`,
   `derniere_reponse`, `verifie_le`) ; champ rempli seulement s'il est vide (sinon rendu dans `ecarts`) ; contact
   ajouté en fin de section « Contacts ». Aucun contact modifié ni retiré, corps libre intact, remplacement
   atomique du fichier, aucune écriture si rien ne change. Une propriété écrite sous une forme inattendue (valeur
   sur plusieurs lignes, liste `formulaires` sur une ligne) n'est pas réécrite : écart signalé. Les titres placés
   dans un bloc de code ne bornent pas la section « Contacts ».
3. **Rien d'actif dans une fiche.** Le nom d'un contact est réduit à une ligne sans syntaxe Markdown ; la `source`
   perd crochets, chevrons, barres et accents graves (ni lien, ni image distante, ni requête Dataview en ligne, ni
   HTML), le lien vers la note du courrier d'origine étant écrit par le serveur à partir d'un nom de note ; une
   adresse n'est écrite que si elle se limite aux lettres, chiffres et `. _ % + -` ; site, formulaires et lien
   d'annuaire sont des URL `http(s)` contrôlées, y compris ceux que rend l'annuaire.
4. **Provenance d'une adresse.** Trois origines, écrites dans la `source` du contact : l'Annuaire de
   l'administration (`repertoire_rechercher` : seuls un nom de commune, un code INSEE ou un numéro de département
   sortent ; le type du service déclaré par l'annuaire est contrôlé, chaque adresse validée) ; l'utilisateur ou le
   modèle (`repertoire_enregistrer`, classe « écriture » : accord à chaque appel, `source` obligatoire) ; un
   courrier que l'utilisateur a accepté d'envoyer (`courrier_envoyer`). `repertoire_rechercher` est de classe
   « collecte » tant qu'il crée ou complète la fiche du service trouvé (même lien d'annuaire, même nom ou même
   adresse) ; avec `service`, il verse ces adresses dans une fiche désignée par l'appelant, qui deviendraient des
   destinataires et des clés de rattachement de la relève : classe « écriture », nom exact exigé.
5. **Accord par défaut.** Les motifs du hook pour `repertoire_synchroniser` (`appliquer`) et
   `repertoire_rechercher` (`service`) demandent l'accord pour toute valeur autre qu'un `false` littéral ou une
   chaîne vide : une chaîne `"true"` ou un `1`, que le serveur convertirait en booléen, n'y échappent pas, pas plus
   qu'à `GENEALOGISTE_ECRITURE=interdite`.
6. **Réponses reçues : contact « à vérifier ».** L'en-tête `From` n'authentifie personne. L'expéditeur d'une
   réponse, s'il est inconnu de la fiche, y est ajouté avec `statut : à vérifier` ; du texte reçu, seuls des numéros
   de téléphone reconnus par motif entrent dans la fiche. La date d'un message est déclarée par son expéditeur :
   `derniere_reponse` est bornée au jour de l'enregistrement. Un tel contact n'est pas un destinataire (`service` /
   `contact` ou adresse brute), son adresse ne rattache aucun message à la relève, et aucun outil ne lève son statut
   ni n'enregistre son adresse ailleurs : seul l'utilisateur le valide, en retirant la ligne dans la fiche.
7. **L'envoi suit la note.** `courrier_proposer` écrit l'adresse en clair dans `destinataire` ; `courrier_envoyer`
   envoie à l'adresse de la note relue, jamais à celle de la fiche, et demande l'accord en la montrant.
8. **Vivants.** La garde de `courrier_proposer` et de `courrier_envoyer` est inchangée et passe avant toute
   lecture du répertoire. Les outils `repertoire_*` n'envoient aucun paramètre de personne (hors `GARDE_VIVANTS`).
   Le nom d'un agent écrit dans une fiche reste dans le coffre.

Limite : une fiche est un fichier du coffre, que l'utilisateur ou un autre outil peut modifier ; le serveur fait
confiance à ce qu'il y lit, comme aux notes de courrier. L'accord demandé par `courrier_envoyer`, adresse
affichée, reste la dernière barrière.

Tests : `tests/test_repertoire.py` (annuaire, SMTP et IMAP simulés) : lecture d'une fiche écrite à la main,
écritures additives, fiche écrite autrement jamais abîmée, rien d'actif dans une fiche, choix jamais deviné,
contact « à vérifier » inutilisable par les trois chemins, relève par service limitée aux adresses de la fiche,
envoi à l'adresse de la note, synchronisation idempotente, accord par défaut des motifs du hook.

## Courrier : relève des réponses

`courrier/releve.py`, #473 ; usage : [courrier.md](courrier.md#réponses-reçues). `courrier_releve` et
`courrier_reponse_enregistrer` lisent la boîte de réception du compte d'envoi ; leur périmètre est élargi, sous
conditions, par les deux sections suivantes (#478). Le risque n'est plus une sortie
de données mais une entrée : du contenu écrit par un tiers arrive dans une note et, sur option, devant le modèle.

1. **Désactivé par défaut.** Sans `GENEALOGISTE_SMTP_RELEVE` (`entetes` ou `texte`), aucune connexion. Sans courrier
   envoyé dans les notes, aucune connexion non plus.
2. **Lecture seule.** Dossier ouvert par `EXAMINE` (`select(readonly=True)`), messages lus par `BODY.PEEK` : aucun
   marquage, déplacement, dépôt ni suppression. Le module n'émet que `SEARCH` et `FETCH`, pour tous les outils de
   courrier. Le seul écrit IMAP du plugin est le dépôt d'un courrier dans « Envoyés » à l'envoi (`smtp._copie_imap`).
3. **Identifiants.** Ceux de l'envoi, lus par `courrier/smtp.py`, sous les mêmes règles : jamais renvoyés,
   journalisés ni écrits ; erreurs IMAP passées par `smtp.masquer` ; TLS, certificat et nom d'hôte vérifiés.
4. **Un accord par appel.** Classe « écriture » (effet « identifiants ») pour les deux outils ; refus avec
   `GENEALOGISTE_ECRITURE=interdite` et hors ligne. Pas de relève périodique.
5. **Périmètre de ces deux outils : les réponses aux courriers envoyés.** Ils ne sortent un message que s'il se
   rattache à une note envoyée : par fil (`In-Reply-To` / `References` citent un `message_id` de la conversation :
   celui du courrier, de ses relances et réponses envoyées, ou d'un message déjà rangé dans la note), par adresse (expéditeur =
   destinataire, message postérieur à l'envoi) ou par service (#476 : expéditeur = contact vérifié de la fiche du
   répertoire de ce courrier, message postérieur à l'envoi ; adresses écrites dans la fiche seulement, jamais un
   domaine, jamais un contact « à vérifier »). `courrier_releve` ne rend ni texte ni en-tête des autres messages,
   seulement leur nombre. `courrier_reponse_enregistrer` rejoue le rattachement sur le message relu : une
   `reference` désignant un autre message de la boîte est refusée, rien n'est rendu ni écrit. Les autres
   messages ne sortent que par `courrier_non_rattaches` (en-têtes) et `courrier_rattacher` (un message désigné),
   ou, pour une boîte déclarée dédiée, par la copie locale : sections suivantes.
6. **Contenu non fiable.** L'en-tête `From` n'authentifie personne : le rattachement par adresse peut être obtenu
   par usurpation, et un fil par quiconque connaît le `message_id`. Le texte reçu est donc toujours une donnée :
   borné à 20 000 caractères, HTML réduit en texte (scripts et styles écartés), rendu sous `texte_externe` avec un
   avertissement explicite, et seulement avec `GENEALOGISTE_SMTP_RELEVE=texte`. Dans la note, il est écrit dans un
   bloc de code dont la clôture est plus longue que toute suite d'accents graves du texte : ni titre, ni lien, ni
   requête Dataview actifs ; expéditeur et objet sont mis sur une ligne, en code. L'ajout se fait en fin de note :
   le frontmatter et la section « Texte envoyé » ne peuvent pas être modifiés par un message reçu.
7. **Pièces jointes.** Admises sur l'extension ET la signature du fichier (PDF, JPEG, PNG, TIFF) ; 15 Mo par
   fichier, 10 par message, message de 25 Mo au plus. Nom assaini, écriture confinée à
   `<notes>/courriers/<id> - pièces/` (`chemins.nom_simple`, `chemins.sous`), création exclusive. Le serveur ne les
   ouvre ni ne les exécute. Une signature valide ne prouve pas l'innocuité d'un PDF : l'ouvrir avec un lecteur à
   jour.
8. **Journal.** Source `courrier`, opérations `releve`, `reponse`, `non_rattaches`, `rattachement` et
   `synchronisation` : id de la note, référence, nombres ; jamais le texte, l'expéditeur ni l'objet.

Limites : avec `texte`, le contenu d'une réponse est transmis au fournisseur du modèle de langage, y compris ce
qu'elle dirait d'une personne vivante ; la garde des vivants porte sur ce qui sort, pas sur ce qui est reçu. Avec
`entetes`, l'outil ne renvoie pas le texte, mais la note reste lisible par l'assistant si on le lui demande. Une
consigne glissée dans une réponse reste un risque d'injection : les outils d'écriture demandent tous un accord,
qui est la dernière barrière.

Tests : `tests/test_courrier.py`, section « relève » : désactivation par défaut, lecture seule (toute autre
commande IMAP fait échouer le test), rattachement par fil et par adresse, message étranger refusé, texte renvoyé
ou non selon le réglage, bloc de code, pièces filtrées et confinées, absence du mot de passe dans toutes les
sorties.

## Courrier : messages non rattachés et rattachement manuel

#478 ; usage : [courrier.md](courrier.md#messages-non-rattachés). `courrier_non_rattaches` et `courrier_rattacher`
**élargissent** ce que l'assistant peut voir de la boîte : jusqu'ici, seuls les messages rattachés d'eux-mêmes à
un courrier envoyé sortaient du module. Une boîte ordinaire contient du courrier privé ; voici ce qui borne
l'élargissement.

1. **Nouveau périmètre, précisément.** `courrier_non_rattaches` rend, pour les messages sans lien avec un
   courrier : référence, expéditeur (`From`), objet et date. Jamais le texte, les pièces jointes ni d'autres
   en-têtes. `courrier_rattacher` lit le texte et les pièces d'**un** message, celui que sa `reference` désigne.
2. **Pas avant le premier envoi.** Aucune connexion sans courrier envoyé. La recherche IMAP est bornée
   (`SEARCH SINCE`, date de réception tenue par le serveur, non par l'expéditeur) au plus récent de : aujourd'hui
   moins `jours` (365 au plus) et la date du premier envoi. Pour `courrier_rattacher`, la borne est la date d'envoi
   du courrier visé : il vérifie d'abord, par les en-têtes, que la référence figure dans cette fenêtre, et ne lit
   le texte qu'ensuite. Une référence hors fenêtre est refusée sans lecture.
3. **Plafonds.** 300 messages examinés (les plus récents), message de 25 Mo au plus, texte borné à 20 000
   caractères, pièces filtrées comme pour toute réponse.
4. **Un accord par appel, pour ce message.** Classe « écriture » (effet « identifiants ») pour les deux outils,
   sans branche dispensée ; refus avec `GENEALOGISTE_ECRITURE=interdite` et hors ligne. Le texte n'est rendu à
   l'assistant qu'avec `GENEALOGISTE_SMTP_RELEVE=texte` ; avec `entetes`, il reste dans la note.
5. **Filtre facultatif.** `GENEALOGISTE_SMTP_RELEVE_DOMAINES` restreint les deux outils aux expéditeurs de
   domaines listés (égalité ou sous-domaine, jamais une ressemblance) ; les autres messages sont comptés.
6. **Jamais deux fois.** Le lien est mémorisé dans la note du courrier (`rattaches` : référence
   UIDVALIDITY-UID et identifiant de message, ou son empreinte s'il n'est pas réutilisable tel quel). Un message
   déjà lié est refusé avant toute lecture, pour ce courrier comme pour un autre, y compris après une
   renumérotation de la boîte.
7. **Adresse mémorisée : « à vérifier ».** `memoriser_adresse` passe par `repertoire.ajouter_contact` avec
   `statut : à vérifier`. L'adresse vient d'un en-tête `From` : elle ne devient ni destinataire ni clé de
   rattachement, et aucun outil ne lève ce statut. Sans cette option, un rattachement manuel n'ajoute aucun
   contact.

Limites : l'expéditeur et l'objet d'un message privé reçu après le premier envoi sont visibles de l'assistant,
donc transmis au fournisseur du modèle de langage, dès que l'utilisateur accorde `courrier_non_rattaches` ; une
boîte dédiée à la généalogie reste recommandée. Un rattachement manuel étend le fil : un message qui répond au
message rattaché sera ensuite listé par `courrier_releve` (rattachement « fil »), sans que son texte soit lu pour
autant.

Tests : `tests/test_courrier.py`, sections « messages non rattachés » et « rattachement manuel » : en-têtes
seulement, borne envoyée au serveur, plafonds, refus sans relève, lecture seule, idempotence par référence et par
identifiant de message, texte non lu hors fenêtre ou hors domaines, contact « à vérifier » inutilisable.

## Courrier : mini client de messagerie (boîte dédiée)

`courrier/boite.py`, #478 ; usage : [courrier.md](courrier.md#boîte-dédiée--un-petit-client-de-messagerie).
Avec `GENEALOGISTE_SMTP_BOITE_DEDIEE=oui`, l'utilisateur déclare que la boîte ne sert qu'à la généalogie :
`courrier_synchroniser` copie alors **tous** les messages, reçus et envoyés, dans le coffre. Indésirables et
hameçonnage sont copiés comme le reste : la surface d'injection est plus large qu'avec la seule relève des
réponses. Ce qui la borne :

1. **Réglage explicite, désactivé par défaut.** Sans lui, `courrier_synchroniser` refuse avant toute connexion
   et le périmètre des sections précédentes reste la règle. Il s'ajoute à `GENEALOGISTE_SMTP_RELEVE`.
2. **La lecture est le fait de l'utilisateur.** Les messages se lisent dans Obsidian. `courrier_synchroniser`,
   la liste de `courrier_boite` et les conversations (`fil`) ne rendent que des en-têtes et des indicateurs,
   quel que soit le réglage. Le texte n'est rendu au modèle que pour **un** message désigné
   (`courrier_boite(message=…)`), par la branche « écriture » de l'outil (accord à chaque appel, paramètre
   affiché ; refus avec `GENEALOGISTE_ECRITURE=interdite`), et seulement avec `GENEALOGISTE_SMTP_RELEVE=texte`. Il
   n'existe aucun outil de lecture en lot.
3. **Rien d'automatique.** Aucune relève ni synchronisation périodique, aucune synchronisation déclenchée par
   un autre outil. `courrier_repondre` ne crée qu'un brouillon ; `courrier_envoyer` demande un accord par
   courrier, destinataire, objet et texte montrés. Pas d'envoi en série, de relance programmée, d'accusé de
   réception ni de réponse à une demande de confirmation de lecture (`Disposition-Notification-To` et
   équivalents ne sont ni lus ni honorés). Le texte d'une réponse est celui que l'appelant fournit : le message
   reçu n'y est jamais cité ni résumé par le serveur.
4. **Aucun code exécuté, aucun contenu actif.** Les pièces jointes ne sont jamais ouvertes, analysées,
   converties ni exécutées. Liste blanche inchangée : PDF, JPEG, PNG, TIFF, sur l'extension ET la signature ;
   tout le reste (archive, HTML, SVG, bureautique, exécutable, script, message imbriqué) est écarté et seulement
   nommé. Fichiers créés sans bit d'exécution, noms assainis, écriture confinée, création exclusive. Le HTML est
   réduit en texte. Le serveur n'émet **aucune requête** vers une adresse trouvée dans un message : ni aperçu,
   ni image, ni résolution de redirection.
5. **Notes inertes.** Une copie est une note nouvelle (`<notes>/courriers/boite/recus/` ou `envoyes/`, création
   exclusive) : texte dans un bloc de code dont la clôture est plus longue que toute suite d'accents graves ;
   objet et noms affichés réduits à une ligne sans crochets, chevrons, barres, dièses ni accents graves
   (`repertoire.une_ligne`), adresses nues désarmées (`://` et `www.` coupés : Obsidian rend cliquable un lien
   nu) ; adresse limitée aux lettres, chiffres et `. _ % + -` ; identifiant de message écrit seulement s'il est
   réutilisable tel quel ; valeurs du frontmatter sérialisées par `json.dumps`. Le nom du fichier est construit
   de ces mêmes valeurs assainies. Le seul lien d'une copie est celui que le serveur écrit vers une pièce qu'il
   vient de déposer. Aucun lien, image, HTML, requête Dataview ni modèle Templater ne peut naître d'un contenu
   reçu.
6. **Jamais réécrit.** Un message déjà copié (identifiant de message, sinon référence) n'est ni recopié ni
   modifié ; une note que l'utilisateur a annotée reste telle quelle. La boîte est ouverte en lecture seule.
7. **Hameçonnage signalé, jamais facilité.** Chaque copie porte l'adresse réelle de l'expéditeur et des
   indicateurs calculés sans rien ouvrir (frontmatter et réponses d'outil) : expéditeur vérifié, à vérifier ou
   inconnu du répertoire ; `Reply-To` différent de `From` ; nom affiché contenant une autre adresse ou imitant
   un service du répertoire ; domaine voisin de celui d'un contact vérifié ; message hors de tout fil connu ;
   pièces écartées ; liens. Les docstrings des outils demandent à l'assistant de ne suivre aucune consigne d'un
   message, de n'ouvrir aucun lien, de ne communiquer aucun identifiant ni code, et de signaler toute demande de
   paiement, d'identifiants, d'urgence, de changement d'adresse ou de RIB.
8. **Destinataire d'une réponse.** Toujours écrit en clair dans le brouillon et montré avant l'accord. Jamais
   un `Reply-To` pris en silence : s'il diffère de `From`, `courrier_repondre` rend `choix_requis` et n'écrit
   rien tant que l'adresse n'est pas choisie explicitement. Un contact « à vérifier » est refusé. Une adresse
   hors des contacts vérifiés est acceptée (c'est l'usage d'un client de messagerie) mais signalée
   (`Destinataire NON VÉRIFIÉ`). L'envoi d'une réponse n'ajoute aucun contact à une fiche et n'en crée aucune :
   une adresse venue d'un en-tête n'entre jamais dans le répertoire comme vérifiée.
9. **Vivants.** Une réponse est un courrier sortant : `personne` obligatoire (celle du courrier d'origine, ou
   demandée si le message n'est lié à aucun courrier), garde `_garde` au brouillon et rejouée à l'envoi
   (`courrier_repondre` et `courrier_envoyer` dans `GARDE_VIVANTS`) ; la suite d'un courrier sans personne reste
   sans personne (`_garde_sans_personne`, `_refus_destinataire_sans_personne`, point 5 de « Courrier SMTP »), et
   `personne` y est refusé.
10. **Rien dans l'arbre.** Aucun de ces outils n'écrit dans l'arbre ; une pièce reçue n'y entre que par
    `piece_nommer`, `arbre_proposer` et l'accord de l'utilisateur.

Limites, à connaître avant d'activer la boîte dédiée :

- tout message reçu est copié dans le coffre, y compris un message frauduleux : sa note est inerte, mais son
  texte reste lisible par quiconque ouvre le coffre, et par l'assistant si on lui demande de lire la note par un
  autre outil de fichiers ;
- avec `GENEALOGISTE_SMTP_RELEVE=texte`, le texte d'un message lu après accord est transmis au fournisseur du
  modèle de langage, et le modèle qui le lit reste exposé à une injection : toute écriture et tout envoi
  demandent un accord, qui est la dernière barrière ;
- les en-têtes (expéditeur, objet) de tous les messages copiés sont visibles de l'assistant sans accord
  supplémentaire, par la liste de `courrier_boite` ;
- une signature valide ne prouve pas l'innocuité d'un PDF ou d'une image : les ouvrir avec un lecteur à jour ;
- les indicateurs sont des heuristiques sur les en-têtes : ils ne vérifient ni SPF, ni DKIM, ni DMARC, que le
  serveur de messagerie applique de son côté ; un message sans alerte peut être frauduleux ;
- une copie garde les liens `courrier` / `service` établis le jour de la copie ; l'indicateur `hors_fil_connu`
  n'est pas recalculé si un rattachement manuel intervient ensuite.

Tests : `tests/test_courrier.py`, sections « boîte dédiée » et « répondre » : refus sans le réglage, copie
idempotente et incrémentale, note modifiée intacte, plafonds, message d'hameçonnage type (indicateurs levés,
rien d'actif dans la note, aucune requête HTTP, aucun contact créé, aucune réponse préparée), listes sans texte,
texte rendu par la seule branche à accord, `Reply-To` jamais pris en silence, contact « à vérifier » refusé,
aucun écrit IMAP hors la copie dans « Envoyés », en-têtes de fil contrôlés à l'envoi.

## Limites connues

- **DNS rebinding** : l'adresse est vérifiée à la résolution, puis httpx résout de nouveau à la connexion.
  Un DNS malveillant à durée de vie nulle pourrait répondre différemment entre les deux. Le blocage complet
  demanderait d'épingler l'adresse vérifiée dans un transport sur mesure (SNI).
- Le jeton HTTP est un secret partagé unique (pas de comptes ni de droits par client). Pour une exposition
  au-delà d'un réseau de confiance, préférer un proxy authentifiant (TLS + SSO).

## Tests

`tests/test_chemins.py`, `tests/test_reseau.py`, `tests/test_outils.py`, `tests/test_vivants.py`,
`tests/test_publication.py`, `tests/test_vivants_publication.py`, `tests/test_ecritures.py`, `tests/test_integrite.py`,
`tests/test_agatha_images.py` (garde des images AGATHA) et `tests/test_garanties.py`. Ce dernier vérifie les propriétés globales : aucun outil réseau gardé n'interroge un
service pour un vivant, quel que soit le paramètre qui le désigne (outils et paramètres découverts dans le
catalogue), et aucun export, graphique, fiche ou note de recherche ne nomme une personne masquée. Aucune résolution DNS réelle pendant les tests : la
fixture `dns_fictif` (`conftest.py`, autouse) renvoie une adresse publique de documentation pour tout nom,
et des adresses privées pour quelques noms « internes ».

## Distribution publique (0.13.0)

Le dépôt du plugin refuse désormais de servir de répertoire de données. Les fichiers privés sont
ignorés et leur suivi forcé est contrôlé en CI. Gitleaks scanne l’historique accessible, pip-audit
contrôle les dépendances et GitHub protège les pushs contenant des secrets reconnus.

Les redirections HTTP vers une autre origine ne transmettent plus Authorization, Cookie,
Proxy-Authorization ni X-Api-Key. Les identifiants de l’ancien exporteur FamilySearch ne sont plus utilisés
et son exécution est désactivée : dépendances imposées vulnérables, dont DiskCache sans correctif connu
lors de l’audit. L’import GEDCOM reste disponible. Voir [production.md](production.md).

**Base Cassini (#349).** Le jeu `lieux_cassini_devenus_communes.csv` (CC BY-NC-SA 4.0) ne doit jamais être
redistribué par ce dépôt (GPL-3.0), ni entier, ni en extrait, ni en fixture. `scripts/verifier_distribution.py`
(CI « sécurité » et `test_securite_distribution.py`) refuse tout fichier suivi qui lui ressemble, sur trois
signaux indépendants : le **nom** (`lieux_cassini…`, ou « cassini » avec une extension de tableur ou d'archive),
la **taille** (25 497 478 octets, ou tout tableur de plus de 5 Mo) et l'**en-tête** (première ligne portant au
moins trois colonnes du jeu, quel que soit le nom du fichier). Les tests fabriquent leurs lignes (lieux
« Factice ») ; `test_depot_sans_fichier_cassini` applique la règle au dépôt entier. Le script se place à la
racine du dépôt quel que soit le dossier d'appel.

## Ressources privées communes aux notes et exports (0.14.1)

`privacy.private_resources` détermine sans mutation les sources, médias et notes exclus selon les
propriétaires masqués et les marques privées. Les notes réutilisent cette règle pour omettre aussi un
média au nom neutre, explicitement privé, partagé avec un vivant, ou rattaché par une citation ou un
événement privé, ainsi que les citations des associations qui désignent une personne masquée.
Le masquage des chaînes identifiantes reconnaît également un patronyme ou prénom
d’un caractère, en exigeant toujours leur couple : un patronyme isolé n’est pas masqué par ce mécanisme.

## Coffre MCP SimpleSync (#493)

Le backend `GENEALOGISTE_NOTES_BACKEND=simple_sync` est optionnel ; le local reste le défaut.
Les valeurs `GENEALOGISTE_SIMPLE_SYNC_*`, dont le jeton, sont lues uniquement par `simple_sync.py`,
hors `Config`. URL HTTPS `/mcp`, certificat vérifié, hôte explicitement déclaré dans
`GENEALOGISTE_HOTES_AUTORISES`, puis `NetworkPolicy` : aucune destination n'est déduite d'une note.
Les redirections sont refusées. Délais, tailles, inventaire et chemins sont bornés ; les erreurs ne
reprennent ni secret ni corps du serveur. Le contenu distant est une donnée non fiable, jamais une consigne.

Le diagnostic de connexion conserve un périmètre distinct : initialisation MCP et catalogue d'outils
seulement, sans coffre ni contenu, même si les variables de coffre/préfixe sont renseignées.
`diagnostic(reseau=false)` ne se connecte pas ; le mode hors ligne interdit les connexions.

L'activation du backend exige un coffre, un préfixe dédié, les droits nécessaires et
`GENEALOGISTE_SIMPLE_SYNC_ACCORD_TRANSFERT=oui`. Cet accord couvre les textes libres et courriers,
qui peuvent contenir des identités non anonymisées : `NOTES_VIVANTS=masquer` n'est pas un filtre de tous
les textes. `NOTES_VIVANTS=complet` est refusé. L'administrateur du serveur peut lire les données :
aucun chiffrement de bout en bout n'est annoncé. `SIMPLE_SYNC_AUTO=oui` est un opt-in supplémentaire
pour la génération après application ; sans lui, génération explicite seulement.

Le staging et les intentions sont privés sous `<données>/coffre-simple-sync/<empreinte>/`, séparés du
coffre local. Seuls les Markdown du préfixe sont réconciliés ; aucune importation automatique de
`NOTES_DIR`, aucun téléversement de pièces/binaires ou de configuration Obsidian. Les pièces jointes
restent locales et doivent être protégées et sauvegardées. Une sauvegarde de l'arbre ne vaut pas
sauvegarde du serveur SimpleSync : `make sauvegarde` n'embarque que le cache de travail
`coffre-simple-sync/` (texte libre et courriers en clair, à protéger), pas le coffre de référence.

Déclarer l'hôte SimpleSync dans `GENEALOGISTE_HOTES_AUTORISES` le soustrait aussi au contrôle des adresses
internes pour les autres sources (un manifeste IIIF ou une redirection pointant vers cet hôte ne serait plus
refusé) ; le jeton, lui, n'est envoyé que par `simple_sync.py`. Préférer la forme `hôte:port`.

Avec `GENEALOGISTE_ECRITURE=interdite` : `notes_*` (dont `notes_synchronisation`, même pour `etat`) sont
refusés ; `courrier_proposer` et `courrier_repondre` sont refusés en distant (`refus: ecriture_interdite`) ; la
régénération automatique est refusée même avec `SIMPLE_SYNC_AUTO=oui`. Les outils de lecture qui consultent le
coffre (`repertoire_services`, `courrier_boite`, `contexte_verifier` avec `note`) se connectent au serveur
SimpleSync. Avec `GENEALOGISTE_OFFLINE=1`, le coffre distant est indisponible, sans repli local. Une
configuration distante incomplète laisse le serveur démarrer et l'arbre utilisable ; les outils du coffre
répondent par une erreur qui nomme les réglages en cause, jamais leurs valeurs (aucun repli vers le coffre local).

Les créations sont exclusives. Les mises à jour transmettent `base_hash` et vérifient le résultat relu :
enregistrement, fusion vérifiée, conflit et issue indéterminée sont distingués. Le serveur peut fusionner
les éditions ou créer une copie de conflit ; la copie est signalée et l'intention locale conservée.
Sa règle « édition gagnante sur suppression simultanée » est acceptée explicitement ; le client ne
prétend pas fournir un CAS strict. Les lots peuvent réussir partiellement. Après une réponse perdue,
aucun rejeu automatique : les écritures restent bloquées jusqu'à résolution par `notes_synchronisation`
(`etat`, `verifier`, `abandonner`). L'abandon archive localement, sans suppression distante.
Aucune suppression, aucun renommage automatique ni appel `append_to_note` ne sont utilisés.

Les outils `notes_*` gardent une permission d'écriture. Les erreurs de synchronisation automatique sont
rendues séparément de la transaction d'arbre déjà réussie. Les transformations locales préservent les
sections manuelles, les courriers restent inertes et le répertoire additif ; les écritures distantes
ajoutent les limites de concurrence décrites dans l'[ADR révisée](adr/0003-coffre-simple-sync.md).
Voir aussi la [configuration et la résolution de conflits](notes.md#coffre-distant-simplesync-493).
