# Notes de recherche Markdown (Obsidian, LLM)

> À ne pas confondre avec les notes de l'arbre (notes de personne, d'événement, de source… de GEDCOM ou de
> Gramps Web) : en mode gramps, leur mise en forme (gras, italique, liens) est préservée et peut s'écrire en
> Markdown simple (`format_texte`, [opérations](operations.md#texte-enrichi-des-notes-279)).

Espace de travail humain à côté de l'arbre : hypothèses, pistes, courriers, actes en attente. Les fiches sont
lisibles et modifiables dans **Obsidian** et servent de contexte aux agents (`notes_lire`). **L'arbre reste la
référence** : rien n'est écrit dans l'arbre depuis les notes (`arbre_proposer` → accord → `arbre_appliquer`).

## Configuration

| Variable | Rôle |
|---|---|
| `GENEALOGISTE_NOTES_DIR` | répertoire des notes locales (vault Obsidian ou sous-dossier) ; vide = fonctionnalité locale désactivée |
| `GENEALOGISTE_NOTES_BACKEND` | `local` (défaut, aussi si vide) ou `simple_sync` avec la configuration distante ci-dessous ; toute autre valeur est refusée au démarrage |
| `GENEALOGISTE_SIMPLE_SYNC_URL` | `https://hôte[:port]/mcp` exactement (ni identifiants, ni paramètres, ni fragment) ; vide = aucun contrôle ni connexion SimpleSync |
| `GENEALOGISTE_SIMPLE_SYNC_JETON` | jeton Bearer dédié (ASCII sans espace, 4096 caractères au plus) ; jamais renvoyé ni journalisé |
| `GENEALOGISTE_SIMPLE_SYNC_COFFRE` | nom du coffre ; obligatoire avec `simple_sync` |
| `GENEALOGISTE_SIMPLE_SYNC_PREFIXE` | dossier dédié, relatif, en NFC, sans segment caché ; obligatoire avec `simple_sync` |
| `GENEALOGISTE_SIMPLE_SYNC_ACCORD_TRANSFERT` | `oui` (exactement, en minuscules) pour autoriser le transfert ; toute autre valeur = refus |
| `GENEALOGISTE_SIMPLE_SYNC_AUTO` | `oui` (exactement) : régénération distante après `arbre_appliquer` / `journal_ajouter` ; défaut : génération explicite seulement |
| `GENEALOGISTE_NOTES_VIVANTS` | `masquer` (défaut) : fiche réduite, sans nom dans le nom de fichier ; `complet` |
| `GENEALOGISTE_NOTES_KIT` | `true` (défaut) : `notes_generer("tout")` dépose le kit Obsidian (voir « Kit Obsidian ») ; `false` : aucun fichier de kit |
| `GENEALOGISTE_NOTES_AUTO` | `true` (défaut) : après `arbre_appliquer`, fiches des personnes, familles et sources modifiées régénérées ; après `journal_ajouter` avec `personne`, fiche de cette personne |
| `GENEALOGISTE_NOTES_ATTENTE` | `20` (s) : après `arbre_appliquer`, la régénération tourne en arrière-plan ; l'outil attend au plus ce délai puis répond `notes.etat = en_cours`, consultable par `arbre_statut_transaction(jeton)` |
| `GENEALOGISTE_SOSA_RACINE` | id de la personne n° 1 : propriété `sosa` des ascendants ; écrite comme personne de référence (`<people home>`) des exports Gramps XML et comparée à celle de Gramps par `diagnostic` (docs/gramps-web.md, « Personne de référence et racine Sosa ») |
| `GENEALOGISTE_MARQUEURS` | forme écrite des balises des sections générées : `genealogiste` (défaut) ou `sosa` (ancienne forme, pour partager le vault avec une ancienne version) ; les deux formes sont toujours lues |

### Coffre distant SimpleSync (#493)

Le coffre **local reste le défaut** ; aucune variable SimpleSync ni dépendance nouvelle n'est requise
pour le conserver. `GENEALOGISTE_NOTES_BACKEND` vide ou absent équivaut à `local`.
Le backend optionnel utilise le MCP du serveur [SimpleSync](https://github.com/jirkacepelka/SimpleSync).
Configurer le `.env` privé déjà chargé par Genealogiste, sans modifier `mcp.json` :

```dotenv
GENEALOGISTE_NOTES_BACKEND=simple_sync
GENEALOGISTE_SIMPLE_SYNC_URL=https://sync.example.org/mcp
GENEALOGISTE_SIMPLE_SYNC_JETON=
GENEALOGISTE_SIMPLE_SYNC_COFFRE=Recherche
GENEALOGISTE_SIMPLE_SYNC_PREFIXE=genealogie
GENEALOGISTE_SIMPLE_SYNC_ACCORD_TRANSFERT=oui
GENEALOGISTE_SIMPLE_SYNC_AUTO=non
GENEALOGISTE_NOTES_VIVANTS=masquer
GENEALOGISTE_HOTES_AUTORISES=sync.example.org
```

Remplacer l'hôte et le coffre ; renseigner le jeton dans le fichier privé, jamais dans une conversation
ou une note. Conserver les autres hôtes autorisés. Utiliser un compte dédié et un jeton limité au coffre,
avec droits de lecture-écriture sur le préfixe. HTTPS, certificat vérifié et hôte déclaré sont obligatoires ;
les redirections sont refusées. Pour qualifier seulement la connexion en gardant `NOTES_BACKEND=local`,
un jeton en lecture seule suffit : `diagnostic(reseau=false)` vérifie la configuration sans connexion et
`diagnostic(reseau=true)` vérifie protocole et catalogue sans lire de notes ni lister les coffres. Ce dernier
contrôle aussi les autres sources habituellement vérifiées par le diagnostic.

**L'accord de transfert est obligatoire** et désactivé dans l'exemple de configuration livré. Il couvre
les Markdown du préfixe : fiches, texte libre, courriers et répertoire. Ces contenus ne sont pas tous
anonymisés par le masquage des fiches ; l'opérateur du serveur peut les lire. `NOTES_VIVANTS=complet`
est refusé en distant. Aucun coffre local existant n'est importé automatiquement depuis `NOTES_DIR`.

`notes_generer`, `notes_lire`, `notes_ajouter`, les parcours courrier/répertoire et les lectures de contexte
utilisent le coffre distant. Les nouvelles fiches de personnes, familles et sources ont des noms stables
(`personnes/I1.md`, `familles/F1.md`, `sources/S1.md`) ; les anciennes fiches reconnues conservent leur nom.
Aucun renommage distant automatique n'est exécuté. Les sections et propriétés manuelles sont conservées.
Une session lit les Markdown dans un espace privé sous `<données>/coffre-simple-sync/<empreinte>/notes`,
puis publie seulement les Markdown nouveaux ou modifiés. Ce cache et ses intentions contiennent des
informations privées : les protéger comme les données de l'arbre.

Pièces, médias, pièces jointes binaires, arbre et JSON d'enquête restent locaux ; les binaires conservés
dans l'espace de travail privé ne sont jamais téléversés. Le kit Obsidian est désactivé en mode distant :
le kit complet comprend aussi des fichiers `.base`, `.css` et `.json`, hors du canal Markdown.
Une sauvegarde de l'arbre ne garantit pas une sauvegarde du coffre réellement stocké sur SimpleSync ;
prévoir et vérifier également les sauvegardes du serveur distant.

#### Concurrence et résolution

Une mise à jour envoie l'empreinte lue, puis vérifie la réponse et relit le résultat. Les modifications
disjointes peuvent être **fusionnées par SimpleSync** ; une fusion vérifiée est signalée dans `alertes`
et `synchronisation.fusions`. Un chevauchement conserve la version canonique et crée une copie de conflit
côté serveur : le résultat porte une erreur et une intention locale durable. Ce n'est pas un CAS strict.
La règle SimpleSync « l'édition gagne sur une suppression simultanée » peut recréer une note ; elle fait
partie du contrat distant. Un lot peut réussir partiellement, avec les chemins concernés dans le rapport.
Aucune suppression distante automatique n'est propagée : les disparitions locales sont signalées comme
suppressions manuelles à effectuer après relecture.

Les copies de conflit créées par le serveur restent disponibles dans Obsidian, mais sont exclues des fiches
actives du générateur, du courrier et du répertoire. Une régénération ne les réécrit pas.

Après conflit ou réponse perdue, **aucun rejeu automatique** : les nouvelles écritures du coffre sont
bloquées jusqu'à résolution explicite des intentions. Pour les examiner :

1. `notes_synchronisation()` renvoie l'état local sans connexion ni texte de note.
2. Relire la note canonique et la copie éventuelle dans Obsidian.
3. `notes_synchronisation(action="verifier", chemin="personnes/I1.md")` relit le chemin ; l'intention est
   clôturée seulement si le contenu distant correspond exactement au contenu attendu.
4. Sinon, après résolution humaine, `notes_synchronisation(action="abandonner", chemin="personnes/I1.md")`
   archive l'intention locale sans modifier ni supprimer de note distante. Une nouvelle génération est alors
   possible ; l'archivage conserve la proposition locale pour consultation.

Une suppression différée (fiche disparue localement), une écriture refusée par le serveur et une opération
interrompue créent elles aussi une intention qui bloque les écritures suivantes. Pour une suppression différée,
le plugin ne supprime jamais la note distante. Deux issues :

- la note doit disparaître : la supprimer à la main dans Obsidian, puis
  `notes_synchronisation(action="verifier", chemin=…)`, qui constate son absence, retire la copie de travail et
  clôt l'intention (`confirme`, `suppression: true`) ;
- la note doit rester : `notes_synchronisation(action="abandonner", chemin=…)`.

Tant que la note distante existe, `verifier` laisse l'intention en place et le dit.

Avec `GENEALOGISTE_NOTES_BACKEND=simple_sync`, une configuration incomplète (accord absent, coffre ou préfixe
vide, hôte non déclaré, `NOTES_VIVANTS=complet`) n'empêche pas le serveur de démarrer : les outils de l'arbre
et des sources restent disponibles. Les outils qui touchent au coffre (`notes_*`, `courrier_*`, `repertoire_*`,
`contexte_verifier` sur une note, `marqueurs_migrer_*`) répondent « Coffre SimpleSync indisponible, réglage
manquant ou à corriger : … » en nommant chaque réglage en cause, jamais sa valeur ; une écriture dans l'arbre
aboutit et signale la même erreur pour ses fiches. `diagnostic` le signale au contrôle `notes_distantes`. Aucun
repli vers le coffre local : corriger le `.env` puis redémarrer, ou revenir à `local`.

Avec `GENEALOGISTE_ECRITURE=interdite` : `notes_*` (dont `notes_synchronisation`, même pour `etat`) sont refusés
comme en local ; `courrier_proposer` et `courrier_repondre`, d'ordinaire permis, sont refusés en distant
(`refus: ecriture_interdite`) ; la régénération automatique est refusée même avec `SIMPLE_SYNC_AUTO=oui`. Les
outils de lecture qui consultent le coffre (`repertoire_services`, `courrier_boite`, `contexte_verifier` avec
`note`) ouvrent une session et se connectent au serveur SimpleSync. Avec `GENEALOGISTE_OFFLINE=1`, le coffre
distant est indisponible : ces outils renvoient une erreur, sans repli local.

La régénération distante automatique demande **un second accord**, `GENEALOGISTE_SIMPLE_SYNC_AUTO=oui`,
en plus de `NOTES_AUTO=true`. Sans cet opt-in, utiliser `notes_generer` explicitement. Les erreurs des
notes remontent dans le suivi différé ; elles n'annulent pas une transaction d'arbre déjà appliquée.

Voir l'[étude sourcée](etude-simple-sync.md), l'[ADR révisée](adr/0003-coffre-simple-sync.md) et les
[essais sur serveur officiel jetable](releves-simple-sync-local.md). L'installation privée de l'utilisateur
reste à qualifier ; aucune recette locale ne valide son hébergement, ses droits ou son proxy TLS.

## Arborescence

Les parcours ci-dessous décrivent le coffre local ; les différences de noms, de kit, de concurrence
et de sauvegarde du mode distant sont précisées dans la section précédente.

```
<NOTES_DIR>/
├── personnes/I1 - Jean MARTIN (1820-1885).md
├── familles/F1 - MARTIN × DUPONT.md
├── sources/S1 - Registres d'état civil de Rochefort.md
├── patronymes/MARTIN.md
└── index.md
```

Le nom de fichier est préfixé par l'id. Les fiches de personnes portant encore leur nom généré sont
**renommées lors de `notes_generer`** si le nom ou les dates ont changé, y compris après une application
avec génération automatique. Les anciens noms issus d'un affichage erroné (par exemple `~1874` pour
`BEF 1925`) sont ainsi corrigés. Le résultat indique les chemins `ancien` et `nouveau` dans `renommees`.
Une génération ciblée ne renomme que la personne demandée ; `notes_generer("tout")` traite l'ensemble.
Le passage de vivant à décédé suit la même règle (#247) : `<id> - personne vivante.md` devient
`<id> - Prénom NOM (naissance-décès).md`, les liens entrants suivent et le texte libre est conservé ; aucun
fichier ne reste sous le nom masqué.

Les dates compactes conservent leur sens : `BEF 1925` → `av. 1925`, `AFT` → `ap. …`, `ABT`/`EST`/`CAL`
→ `~…`, `BET 1920 AND 1925` et `FROM 1920 TO 1925` → `1920/1925`. Les arbres en liste, Mermaid et SVG
partagent ce formatage. Pour les noms de fichiers portables, les points sont retirés et la barre d'un
intervalle est remplacée par ` à ` : `(1820-av 1925)` ou `(1820-1920 à 1925)`.

Les destinations des wikilinks et des liens Markdown URL encodés du vault sont mises à jour, y compris
leurs fragments ; les alias/libellés et le reste du texte libre sont conservés. Les exemples en code et
les liens externes restent inchangés. Les références hors du vault et les wikilinks sans dossier dont le
nom est ambigu restent à vérifier manuellement. Les noms personnalisés par l'utilisateur sont conservés
(préfixe `<id> - ` requis) : seul un nom personnalisé remasqué reste à traiter à la main (voir plus bas).

Les dossiers `recherches/`, `courriers/` et `repertoire/` peuvent être créés librement : aucune fiche n'y est générée,
mais les liens vers une fiche renommée peuvent y être actualisés. Les propriétés manuelles sont conservées.
Une collision de noms ou un lien symbolique sur une fiche à renommer provoque un refus sans écrasement.
Le renommage nécessite un système de fichiers acceptant les liens physiques ; sinon il est refusé en
conservant les originaux. Garder la sauvegarde habituelle du vault avant une régénération importante.

**Noms accentués sur macOS ou Nextcloud (#255).** Ces systèmes écrivent les noms de fichiers en forme Unicode
décomposée (NFD). Depuis 0.26.1, une fiche existante ainsi nommée (`patronymes/ÉLÈVE.md`, fiche de personne)
est reconnue sous son nom réel : elle est mise à jour, ou renommée si ses dates changent, sans doublon et
sans perte du texte manuel.

## Reprendre des notes existantes

Un dossier de notes Markdown écrit avant Genealogiste (recherches, transcriptions, courriers) peut servir de
`GENEALOGISTE_NOTES_DIR`. Les fiches sont générées dans `personnes/`, `familles/`, `sources/` et `patronymes/` ;
les autres notes ne sont ni déplacées ni modifiées, ni par `notes_generer`, ni par l'organisation des pièces.

- **Analyse** : le modèle lit les notes pour en tirer des pistes. Une information sans source citée reste une
  piste ou une hypothèse.
- **Rapprochements** : une personne ou un fait trouvé dans une note est cherché dans l'arbre ; tout ajout passe
  par `arbre_proposer`, puis accord, puis `arbre_appliquer`.
- **Texte libre et propriétés** : jamais réécrits. Pour une fiche générée, voir « Format d'une fiche » ; pour une
  note compagnon de pièce, voir [pièces](pieces.md#règles-de-sûreté).
- **Liens** : quand une organisation de pièces rendrait un lien caduc, le plan le signale (`references_notes`) sans le
  corriger.
- **Réorganisation** (déplacer, fusionner, renommer des notes) : jamais automatique ; un plan est présenté, puis
  exécuté seulement après accord explicite.

Parcours pas à pas : [organiser un fonds](../wiki/Organiser-un-fonds.md#reprendre-des-notes-markdown-existantes).

## Format d'une fiche

- **Frontmatter** (propriétés Dataview / Bases) : `id`, `type` (`personne` | `famille` | `source` | `patronyme` |
  `index`), `nom`, `patronyme`, `statut` (statut le plus faible parmi naissance, décès, filiation), `sosa`, `naissance`, `deces`,
  `lieux`, `sources` (liens), `journal` (ids des entrées), `vivant`, `mis_a_jour`. Les propriétés ajoutées à la
  main sont **conservées** (replacées en fin de frontmatter).
- **Sections générées** entre `<!-- genealogiste:debut NOM -->` et `<!-- genealogiste:fin -->` : identité et
  liens familiaux, faits et statut de preuve, sources, prochaines sources, recherches du journal. Elles sont
  réécrites à chaque génération : ne pas écrire dedans. Voir « Marqueurs historiques » pour la forme
  `<!-- sosa:debut NOM -->` / `<!-- sosa:fin -->`.
- **`## Notes libres`** : jamais modifiée par l'outil. `notes_ajouter` y ajoute seulement une entrée datée, sous
  `### Hypothèses`, `### Pistes`, `### Conclusions`, `### Courriers`, `### À faire` ou `### Notes`.

Régénérer sans changement dans l'arbre ne modifie **aucun** fichier (`mis_a_jour` ne bouge que si le contenu
change).

### Section Contexte (#291)

Le contexte historique d'une personne s'écrit dans sa fiche comme une **section manuelle** `## Contexte`, placée
hors des sections générées et **avant** `## Notes libres` :

```markdown
<!-- genealogiste:fin -->

## Contexte

<une phrase par élément de contexte, selon son niveau de rattachement> [^c1].

[^c1]: <citation de la référence, telle que rendue par contexte_local>

## Notes libres
```

- **Régénération** : la section est du texte hors balises, elle est conservée telle quelle par `notes_generer` et
  par la régénération automatique (testé : `tests/test_redaction_contexte.py`). Une section générée manquante est
  réinsérée juste avant `## Notes libres`, donc après la section « Contexte », sans la modifier.
- **Avant, pas après, `## Notes libres`** : `notes_ajouter` ajoute ses entrées à la fin du texte libre ; une section
  « Contexte » placée après recevrait ces entrées, que le contrôle lirait comme des phrases de contexte sans
  référence.
- **Appels de note** : notes de bas de page (`[^c1]`, définition `[^c1]: …` dans la section), lues par
  `contexte_verifier` où qu'elles soient ; la citation est celle de l'outil, recopiée telle quelle.
- **Écriture** : aucun outil n'écrit cette section ; le `redacteur` la propose et la fiche n'est modifiée qu'après
  accord. Hypothèses et « contexte à documenter » vont dans le texte libre par `notes_ajouter`
  (`section="hypothese"`, `section="a_faire"`).
- **Contrôle** : `contexte_verifier(note="I1")` lit la fiche telle quelle (sections générées ignorées) et signale
  les phrases de la section sans référence consultée. Rien sans élément sourcé : pas de section.
- **Vivants** : fiche masquée d'une personne présumée vivante : rien n'y est écrit (règle inchangée ; un texte
  manuel resté dans une fiche remasquée est signalé par `notes_generer`, comme avant).

Règle de rédaction complète : [contexte historique](contexte-historique.md#rédaction).

## Marqueurs historiques (`sosa:`)

Les fiches écrites avant le renommage (#182) portent `<!-- sosa:debut NOM -->` / `<!-- sosa:fin -->`. Les deux
formes sont **lues sans limite de durée** (sauvegardes, anciens vaults) :

- **Régénération** : une fiche régénérée (`notes_generer`, régénération automatique) est écrite dans la forme
  de `GENEALOGISTE_MARQUEURS` ; ses anciennes balises sont converties, le texte hors balises n'est jamais touché.
- **Fiche mixte** (même section sous les deux formes) : un seul bloc en sortie, avec le contenu régénéré ; le
  texte libre entre ou autour des blocs est conservé.
- **Migration explicite** : `marqueurs_migrer_proposer` liste les fiches concernées avec le diff (seules les
  balises changent) et renvoie un jeton ; après accord, `marqueurs_migrer_appliquer` réécrit ces fiches (refus si
  l'une a changé entre-temps) et fait **un commit** des seuls fichiers migrés si le répertoire des notes est dans
  un dépôt Git. Une section présente deux fois avec des contenus différents est laissée en l'état et listée dans
  `a_regenerer` : `notes_generer(id)` la résout. Deuxième exécution : rien à migrer, pas de jeton.
- **Vault partagé avec une ancienne version** : `GENEALOGISTE_MARQUEURS=sosa` garde l'ancienne forme en écriture
  (la migration est alors désactivée).

## Kit Obsidian

`notes_generer("tout")` dépose de quoi exploiter les fiches sans extension à développer :

```
<NOTES_DIR>/_genealogiste/
├── vues/Genealogiste.base       # Obsidian Bases (intégré) : Ascendance (Sosa), À reprendre, Personnes,
│                                #   Familles, Sources, Patronymes, Recherches et courriers
├── vues/Tableau de bord.md      # mêmes vues en Dataview (extension communautaire) + sans source,
│                                #   courriers sans réponse (et depuis 30 jours), boîte dédiée, fiches récentes
├── modeles/Recherche.md         # fiche de recherche (question, sources consultées y compris négatives,
│                                #   analyse, conclusion, prochaine source) : type: recherche
├── modeles/Courrier.md          # demande à un service d'archives : type: courrier, statut, envoye_le, relance_le,
│                                #   reponse_le, personne_id (ou sans_personne: "oui")
├── modeles/Service.md           # fiche du répertoire des services : type: service, contacts, formulaires
└── .kit.json                    # empreintes des fichiers déposés
<vault>/.obsidian/snippets/genealogiste.css
```

- **Filtres sur la propriété `type`** : les vues fonctionnent quel que soit l'emplacement des notes dans le vault.
  Les modèles (dans `_genealogiste/`) sont exclus des vues de recherches et courriers.
- **Extrait CSS** : déposé dans `.obsidian/snippets/` du vault qui contient les notes (le répertoire des notes ou
  le premier parent qui a un dossier `.obsidian`). Sans vault détecté, il reste dans `_genealogiste/` à copier
  à la main. À activer dans *Réglages → Apparence → Extraits CSS* : les lignes de balises
  `<!-- genealogiste:debut … -->` / `<!-- genealogiste:fin -->` (ou `sosa:`) sont surlignées en mode source et aperçu en direct, pour repérer
  les sections régénérées (tout commentaire HTML seul sur sa ligne l'est aussi).
- **Modèles** : régler le dossier de l'extension *Modèles* sur `_genealogiste/modeles` (ou le dossier
  équivalent de Templater). Si les notes sont dans un sous-dossier du vault, préfixer ce chemin par
  ce sous-dossier, par exemple `Genealogie/_genealogiste/modeles` ; `kit.consigne` donne le chemin adapté.
- **Mise à jour** : un fichier du kit n'est remplacé que s'il est absent ou identique à la version déposée
  précédemment. Une copie modifiée est conservée et signalée dans `kit.conserves` ; la supprimer pour reprendre
  la version du plugin. Une copie personnelle non UTF-8 est également conservée. Un lien symbolique
  sur une cible est refusé (`kit.refuses`) ; si le dossier du kit ou son manifeste est lié, le dépôt du
  kit est refusé avant toute lecture du manifeste ou écriture.
- Une génération ciblée (une personne, un lot) ne touche pas au kit.

## Patronymes

Une fiche par nom principal, normalisé en Unicode NFC, en capitales et avec des espaces réguliers.
`MARTIN` produit `patronymes/MARTIN.md`. L’identité du patronyme reste distincte du nettoyage de son
nom de fichier : deux noms différents ne sont pas regroupés parce qu’ils donnent le même chemin nettoyé.
Les dossiers de pièces suivent toujours la convention de [pieces.md](pieces.md).

- **Porteurs** : liens vers les fiches, triés par année de naissance ;
- **Variantes** : autres noms et « dit » des porteurs, patronymes de l'arbre de même clé phonétique (liens) ;
- **Berceau** : les 5 communes les plus fréquentes dans leurs faits ;
- **Pièces** : fichiers rangés sous `documents/*/<NOM>/`, `photographies/<NOM>/` et
  `photographies/Sépultures/<NOM>/` (liens Markdown avec destinations URL encodées, notamment pour les crochets des années) ;
- **Requête Dataview** sur `personnes/` (propriété `patronyme`), plus les propriétés `variantes` et `berceau`.

Comme les autres fiches, sections générées et texte libre préservé. Créées par `notes_generer("tout")`, et mises
à jour avec les fiches de personnes (`notes_generer("I1")`, hook après écriture). Une régénération ciblée
réconcilie aussi les fiches de patronymes existantes et un index déjà présent : changement de nom,
remasquage ou disparition du dernier porteur ne laissent pas leurs anciennes sections générées. `notes_lire("MARTIN")` et
`notes_ajouter("MARTIN", …)` acceptent un patronyme.

**Vivants** (mode `masquer`) : les personnes masquées ne sont ni comptées ni listées, ni leurs lieux ; une pièce
dont le nom désigne une personne masquée (`NOM Prénom`) est omise. Un patronyme porté seulement par des personnes
masquées n’a pas de nouvelle fiche ; si elle existait, ses sections générées sont vidées et elle est
signalée dans les `alertes`. Le filtrage des pièces reconnaît les noms connus dans les deux ordres, leurs
graphies sans accents et les caractères nettoyés par la convention de fichier. Il ne permet pas de
classifier une photo anonyme : les notes restent un espace privé, pas un export destiné à publication.

### Noms de fichiers, collisions et contenu manuel

Les noms Windows réservés, les caractères incompatibles et les noms trop longs reçoivent un chemin
portable comportant une empreinte stable du patronyme. La longueur est bornée en octets UTF-8. Les liens
utilisent ce même chemin, sans modifier l’identité enregistrée dans le frontmatter ni la requête Dataview.

Un fichier préexistant non reconnu comme fiche gérée du même patronyme bloque la génération avant
écriture, plutôt que de recevoir le contenu d’un autre nom. Les anciennes fiches gérées dont le nom
ne correspond plus au chemin canonique sont conservées : leurs sections générées sont retirées, leurs
propriétés manuelles et notes libres restent sur place et une alerte demande de vérifier contenu et liens.
Aucun texte libre n’est déplacé ou supprimé automatiquement. La nouvelle fiche canonique est générée à part.

En mode masqué, une fiche qui conserve des porteurs affichables signale également son texte manuel
lorsqu’un porteur du même patronyme est masqué. Ces alertes remontent aussi après une écriture ou un ajout
au journal. Les noms de fichiers et textes libres existants peuvent encore identifier des personnes :
les relire avant tout partage.

## Outils

| Outil | Rôle |
|---|---|
| `notes_generer(id \| "tout")` | crée ou met à jour les fiches (sections générées et frontmatter seulement) ; réconcilie les patronymes et actualise un index existant, `tout` crée aussi `index.md` |
| `notes_lire(id)` | fiche complète, texte libre compris (générée si absente) |
| `notes_ajouter(id, texte, section)` | entrée datée dans le texte libre |
| `notes_synchronisation(action, chemin)` | coffre distant seulement : `etat` (défaut, local, sans connexion), `verifier` (relit une note distante ; clôt une suppression différée quand la note a disparu du coffre), `abandonner` (archive l'intention locale, aucune mutation distante) ; classe écriture : accord demandé à chaque appel, refusé avec `GENEALOGISTE_ECRITURE=interdite` |
| `courrier_proposer(…)`, `courrier_envoyer(id)` | brouillon d'une demande dans `courriers/`, puis envoi SMTP après accord ([courrier.md](courrier.md)) |
| `courrier_releve(jours)`, `courrier_reponse_enregistrer(id, reference)` | réponses reçues (IMAP, lecture seule), rangées dans la note du courrier avec leurs pièces jointes |
| `courrier_non_rattaches(jours)`, `courrier_rattacher(id, reference, memoriser_adresse)` | messages sans lien avec un courrier : liste en en-têtes, puis rattachement manuel d'un message à sa note |
| `courrier_repondre(id, reference, corps, …)` | brouillon d'une réponse ou d'une relance dans le même fil ; envoi par `courrier_envoyer` après accord |
| `courrier_synchroniser(jours, dossier)`, `courrier_boite(…)` | boîte dédiée : copie des messages dans `courriers/boite/recus/` et `envoyes/` (`type: message`), puis lecture locale sans connexion |
| `repertoire_services`, `repertoire_rechercher`, `repertoire_enregistrer`, `repertoire_synchroniser` | répertoire des services contactés dans `repertoire/` : une fiche par service, ses contacts et la source de chaque adresse ([courrier.md](courrier.md#répertoire-des-services)) |

## Personnes vivantes

Par défaut, la fiche d'une personne présumée vivante ou marquée privée ne contient que son id (RGPD) et
`notes_ajouter` est refusé.

**Remasquage** (passage de `complet` à `masquer`, ou personne devenue présumée vivante) : toutes les propriétés et
sections produites par l'outil sont retirées, y compris celles qui n'existent plus dans la fiche masquée, et le
titre est remplacé. Une fiche portant son nom généré est **renommée** au nom masqué (`I9 - personne vivante.md`,
#247), liens entrants compris, sans copie sous l'ancien nom ; `notes_generer` renvoie des `alertes` :

- nom de fichier personnalisé pouvant identifier la personne : le renommer à la main dans Obsidian, qui met les
  liens à jour ;
- texte libre ou propriétés saisis à la main : conservés, mais signalés pour vérification.
Si le répertoire est dans un dépôt Git qui a un dépôt distant, `notes_generer` avertit : vérifier qu'il est
**privé**.

## Billets du blog de Gramps Web

Une source étiquetée `Blog` est un billet du blog de Gramps Web (#261), pas une source de preuve : elle n'a pas
de fiche dans `sources/`, ne figure ni dans l'index ni dans les sources d'une fiche de personne ou de famille,
et la régénération après `arbre_appliquer` l'ignore. `notes_generer` sur l'identifiant d'un billet est refusé.
Une fiche existante d'une source devenue billet n'est ni modifiée ni supprimée.

Même règle pour une tâche de Gramps Web (source étiquetée `ToDo`, #263, avec `GENEALOGISTE_GRAMPS_TACHES=true`) :
pas de fiche, ni dans l'index ni dans les sources des fiches ; `notes_generer` sur son identifiant est refusé.

## Liens de pièces

Les images des fiches et des nouvelles notes compagnons utilisent `![](chemin-encode)`. Les liens vers
les notes de pièces emploient aussi le Markdown encodé, relativement au fichier qui les contient.
Cela préserve crochets, espaces, parenthèses, accents et `#` sans les interpréter comme syntaxe de lien.
Le [format Markdown encodé est documenté par Obsidian](https://obsidian.md/help/links).

Régénérer les fiches pour actualiser leurs sections « Pièces ». Les notes compagnons déjà présentes
ne sont pas réécrites : leur texte peut avoir été modifié manuellement. Corriger leurs anciennes
incorporations dans Obsidian au besoin. La validation automatique vérifie l’analyse Markdown et la
résolution vers les fichiers synthétiques ; elle ne remplace pas un contrôle visuel dans Obsidian.

## Médias confidentiels connus (0.14.1)

Avant de lister ou d’incorporer une pièce, les fiches de personnes et de patronymes consultent la
provenance du modèle : marques privées, liens directs ou citations d’un porteur masqué, ressources
partagées avec un défunt, citations et événements privés, citations des associations désignant un
porteur masqué (par identifiant ou par nom). Une règle commune avec les exports détermine
les ressources exclues ; le filtrage des noms de fichiers reste un complément, avec prise en charge
des noms et prénoms d’un seul caractère.

Les chemins des médias sont résolus par la règle commune (`docs/operations.md`, « Résolution d'un chemin de
média ») : données, répertoire des médias puis arborescence des pièces ; une référence relative et une
référence absolue vers le même fichier sont exclues ensemble. Une référence relative ambiguë (fichiers
différents sous deux racines) n'affiche aucune image (ligne « chemin ambigu ») et, pour un média privé, tous
ses candidats restent exclus. Les fichiers physiques ne sont ni
supprimés ni modifiés. En mode `complet`, les médias des vivants peuvent être affichés, mais les marques
privées explicites restent appliquées. Une pièce non enregistrée dans le modèle et sans nom
identifiant ne peut pas être classée confidentielle par ces seuls contrôles.

Après mise à jour ou changement de politique de visibilité, lancer `notes_generer("tout")` pour nettoyer
toutes les sections générées existantes. Les textes libres et propriétés manuelles restent conservés
et doivent être relus avant tout partage. Les notes demeurent un espace de travail privé.
