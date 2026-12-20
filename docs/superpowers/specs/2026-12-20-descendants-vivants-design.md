# Recherche de descendants et contact de personnes vivantes : conception

Date : 2026-12-20. Statut : recommandations de l'assistant acceptées en bloc par le mainteneur le 2026-12-20.

## Intention

Permettre la généalogie descendante jusqu'aux personnes vivantes : retrouver les descendants actuels d'un
ancêtre (actes, successions, presse, annuaires, web), les contacter, et recueillir auprès d'eux documents écrits
et photographies.

Pourquoi : l'arbre du mainteneur est privé et le restera. Chercher un vivant pour constituer un arbre privé ne
pose pas le même problème que le publier. La règle actuelle « rien sur les vivants vers l'extérieur » confond
les deux ; elle bloque exactement la période visée (1925 à aujourd'hui).

Niveau visé (mainteneur, 2026-12-20) : le travail complet d'un généalogiste professionnel, y compris celui d'un
généalogiste successoral qui recherche des héritiers. Le plugin doit pouvoir servir à un tel professionnel, pas
seulement à un amateur sur sa propre famille.

## Buts

1. Deux réglages, coupés par défaut, ouvrent la recherche de vivants puis le contact de vivants.
2. Chaque usage ouvert par ces réglages porte une mise en garde lisible et laisse une trace au journal.
3. Une commande mène la recherche descendante branche par branche et rend un état par branche.
4. Le répertoire et le courrier servent aussi pour des particuliers : courriel et lettre papier.
5. La publication reste sans vivant, réglages ouverts ou non, et des tests le prouvent.
6. Un dossier de recherche d'héritiers peut être mené de bout en bout : dévolution, degrés de parenté, preuve de
   chaque lien, tableau généalogique et rapport remis au mandant.

## Hors périmètre

- Interroger par robot un site dont les conditions d'usage l'interdisent (annuaires de particuliers, sites
  d'avis de décès, réseaux sociaux, Geneanet). Le plugin construit des liens ; l'utilisateur les ouvre et colle
  le résultat (`source_collee`).
- Un moteur de recherche web dans le serveur MCP. La recherche web est faite par l'agent avec ses propres
  outils, selon les consignes de l'agent chercheur.
- Messagerie par un site tiers (messagerie Geneanet, réseaux sociaux).
- Envoi postal automatisé. Le plugin produit la lettre ; l'utilisateur l'imprime et la poste.

## Ce qui ferait de ce travail un échec

- Un vivant, ou ses coordonnées, sort dans un export public, un billet, une note publiée ou sur Gramps Web
  pour un compte Invité.
- Un réglage absent ou mal écrit ouvre la recherche (le défaut doit rester fermé, une valeur inconnue est une
  erreur de configuration).
- Un envoi à un particulier part sans accord explicite, ou à une adresse devinée.
- Une campagne sans surveillance cherche ou contacte des vivants.

## Contraintes existantes

- `privacy.external_guard` est la politique unique des sorties réseau ; `server._garde` l'appelle pour tout
  outil inscrit dans `outils.GARDE_VIVANTS` ; `tests/test_vivants.py` et `tests/test_garanties.py` vérifient
  qu'aucun appel réseau ne part pour un vivant.
- `privacy.publication` (exports, billets, `masquer_vivants`) est un mécanisme distinct : il n'est pas touché.
- `outils.py` est le catalogue unique ; `hooks/hooks.json` est généré (`make hooks`).
- Règles du courrier (2026-12-18) : boîte dédiée, lecture et validation toujours du fait de l'utilisateur, pas
  d'envoi sans accord, un courrier à la fois, une adresse n'est jamais devinée, contact appris d'un message
  « à vérifier ».
- Les identifiants `GENEALOGISTE_SMTP_*` ne sont lus que par `courrier/smtp.py`.
- Distribution Codex et hooks Claude conservés ; documentation et commits en français.

## Approches considérées

**A. Un réglage unique** `GENEALOGISTE_VIVANTS=oui` ouvre tout (recherche et contact). Simple, mais lie deux
risques différents : envoyer un nom à matchID ou Gallica, et écrire à un inconnu.

**B. Deux réglages, recherche et contact (retenue).** La recherche peut être ouverte sans le contact. Chacun a
sa mise en garde. Le contact exige la recherche. Coût : deux variables au lieu d'une.

**C. Autorisation personne par personne** (marqueur posé sur chaque fiche avant toute recherche). Plus fin,
mais une recherche descendante découvre des personnes qui ne sont pas encore dans l'arbre : le marqueur
arriverait toujours trop tard. Écartée ; un marqueur d'exclusion (« ne pas chercher, ne pas contacter ») est
gardé en revanche, voir plus bas.

Choix : B, par l'assistant, le mainteneur ayant demandé des « options activables ou désactivables avec une mise
en garde » sans fixer leur nombre.

## Conception

### 1. Réglages

| Variable | Valeurs | Défaut | Effet |
|---|---|---|---|
| `GENEALOGISTE_VIVANTS_RECHERCHE` | `non` \| `oui` | `non` | les outils de `GARDE_VIVANTS` acceptent une personne présumée vivante |
| `GENEALOGISTE_VIVANTS_CONTACT` | `non` \| `oui` | `non` | répertoire et courrier acceptent un particulier vivant |

- Valeur inconnue : erreur de configuration au démarrage, comme `GENEALOGISTE_NOTES_VIVANTS`.
- `CONTACT=oui` avec `RECHERCHE=non` : erreur de configuration (on ne contacte pas sans avoir cherché).
- `make check` et `diagnostic` affichent l'état des deux réglages et le texte de mise en garde.
- `README.md`, `.env.example`, `docs/securite.md` mis à jour.

### 2. Garde des recherches

`external_guard` reçoit le réglage. Avec `RECHERCHE=oui` :

- un identifiant **inconnu** de l'arbre reste refusé (c'est une erreur de saisie, pas une question de vie) ;
- une personne marquée **exclue** reste refusée (voir 6) ;
- sinon la requête part **avec tous les éléments d'identification utiles** (nom, prénoms, date et lieu de
  naissance, domicile, texte libre) : décision du mainteneur, le réglage lève la garde entièrement pour la
  recherche, sans version dégradée ni champ retiré ;
- la garde rend une `mise_en_garde` au lieu d'un refus : l'outil l'ajoute à sa réponse (identifiant du vivant,
  service destinataire, rappel de la règle de publication) ;
- le journal note la recherche avec une marque `vivant` (identifiant seulement).

Avec `RECHERCHE=non`, comportement actuel à l'identique : les tests existants ne changent pas.

Le traitement par lot matchID suit la même règle (lignes de vivants gardées, comptées dans la mise en garde).

Les classes de permission des outils de collecte ne changent pas (pas de demande d'accord à chaque recherche) :
l'accord est donné une fois, par le réglage. C'est un choix de l'assistant ; l'alternative, une demande
d'accord par appel, rend une enquête descendante impraticable.

### 3. Sources contemporaines

`liens_recherche` gagne un groupe `contemporain`, présent seulement avec `RECHERCHE=oui` et pour une personne
qui peut être vivante ou morte depuis 1970 : annuaires de particuliers, sites d'avis de décès, presse régionale
récente, registre du commerce (dirigeants), bases de thèses et de publications. Liens construits localement,
aucune requête. La liste exacte des sites et la forme de leurs adresses sont relevées par le constructeur, avec
date de relevé, dans le référentiel des sites tiers.

`matchid_recherche` sert déjà à établir un décès depuis 1970 : la commande l'utilise en premier pour chaque
personne dont la vie est incertaine.

`fr_sources` / `prochaine_source` : ajout des mentions marginales comme fil descendant (mariage, divorce, décès
en marge de l'acte de naissance) et de la demande d'acte de moins de 75 ans par un descendant ou avec
dérogation (renvoi au skill `droit-communicabilite`).

### 4. Commande `/genealogiste:descendants`

`/genealogiste:descendants <id> [générations]`, distincte de `/descendance` (qui reste un affichage).

1. Lit `arbre_descendance`, ouvre une enquête (`enquete_ouvrir`) pour rendre la recherche reprenable.
2. Pour chaque branche, descend d'une génération à la fois : acte de naissance et mentions marginales, mariage,
   tables des successions, recensements, matchID, presse ; puis, avec `RECHERCHE=oui`, liens contemporains et
   recherche web par l'agent.
3. Tient un tableau des branches : `éteinte` (preuve), `ouverte` (dernier porteur connu, dernier domicile,
   prochaine source), `vivant identifié` (source, niveau de preuve), `contacté`, `a répondu`.
4. Propose les ajouts à l'arbre par `arbre_proposer` (règle `EXIGER_SOURCE` inchangée : une page d'annuaire ou
   un avis de décès collés sont des sources citées).
5. Avec `RECHERCHE=non`, s'arrête au dernier décédé de chaque branche et le dit.

`commands/descendance.md` : la ligne « ne jamais chercher à les identifier » devient conditionnelle au réglage.
`agents/chercheur.md` : section « descendance », avec les limites (pas de robot sur les sites qui l'interdisent,
pas de création de compte, pas de message envoyé par un site). Mode autonome (`MODE AUTONOME`, `/campagne`) : voir « Précisions après relecture », point 1.

### 5. Répertoire et courrier pour des particuliers

Avec `CONTACT=oui` :

- **Répertoire** : nouvelle catégorie `particulier`, fiches dans `<notes>/repertoire/particuliers/`, `type:
  "particulier"`. Champs : nom, lien `personne` vers l'arbre, adresse postale, courriel, téléphone, **origine
  de chaque coordonnée** (source citée, date), état `à vérifier` / `validé`, et suivi (`contacté le`, `a
  répondu`, `refuse tout contact`). Une coordonnée n'est jamais devinée ; elle n'est destinataire qu'une fois
  validée par l'utilisateur (règle actuelle des contacts appris).
- Les coordonnées vivent **seulement** dans le répertoire (coffre local), jamais dans l'arbre : elles ne
  partent donc ni vers Gramps Web ni dans un export.
- **Courriel** : `courrier_proposer` accepte un destinataire particulier et une `personne` vivante.
  `courrier_envoyer` garde son accord par appel et affiche la mise en garde. Relève, rattachement et réponses :
  inchangés.
- **Lettre papier** : `courrier_proposer(..., canal="papier")` crée la même note et produit un fichier
  imprimable (adresse, date, objet, corps, signature) dans le dossier du courrier. Rien n'est envoyé ;
  l'utilisateur renseigne la date d'envoi. Format du fichier laissé au constructeur (PDF si une dépendance
  déjà présente le permet, sinon document imprimable simple).
- **Premier contact** : un modèle de texte fourni, que l'utilisateur relit et modifie. Il dit qui écrit,
  pourquoi, d'où vient l'adresse, et offre de ne plus être contacté (information de la personne, RGPD art. 14).
  Une seule relance au plus ; le serveur refuse un troisième courrier sans réponse au même particulier.
- **Refus** : `refuse tout contact` sur la fiche pose l'exclusion (voir 6).

Avec `CONTACT=non` : comportement actuel, voir « Précisions après relecture ».

### 6. Exclusion d'une personne

Marqueur par personne « ne pas chercher, ne pas contacter », prioritaire sur les deux réglages. Posé par
proposition (`arbre_proposer`, opération dédiée) ou par le refus d'un particulier. Sert à respecter une
opposition et à protéger un proche. Nom et forme du marqueur : au constructeur, dans la convention des
marqueurs existants (`_VIVANT`, `GENEALOGISTE_MARQUEURS`).

### 7. Publication : inchangée et prouvée

Aucun changement dans `privacy.publication`, `arbre_exporter`, billets, protection Gramps. Tests nouveaux, les
deux réglages à `oui` :

- export public GEDCOM, Gramps, GeneWeb, SVG : aucun vivant, aucune coordonnée ;
- billet : refus d'un vivant inchangé ;
- notes générées : `GENEALOGISTE_NOTES_VIVANTS` respecté ; les fiches `particuliers/` et les courriers à des
  particuliers ne sont liés depuis aucune note publiable ;
- mode gramps : `diagnostic(vivants=true)` signale des réglages ouverts avec des vivants non privés sur une
  instance à comptes Invité.

### 8. Mise en garde

Texte unique, dans un module, repris par `diagnostic`, `make check`, les réponses d'outils et la
documentation. Contenu : ce que le réglage ouvre ; le nom d'un vivant part chez des tiers (lesquels) ; l'usage
personnel sur un arbre privé, ou l'usage professionnel dans le cadre d'un mandat, sont les deux cadres prévus ;
dans le second le RGPD s'applique en entier (base légale, information des personnes, durée de conservation,
registre des traitements) et le professionnel en répond ; rien ne doit être publié ; droit d'opposition de la
personne contactée ; l'utilisateur reste responsable de ses envois. Le texte ne donne pas d'avis juridique : il
renvoie au skill `droit-communicabilite`, complété d'une section « rechercher et contacter un vivant ».

### 9. Dossier successoral

Usage professionnel : rechercher les héritiers d'un défunt pour un mandant (notaire, héritier, administration).

- **Dossier** : une enquête d'un type `succession`, avec le défunt (`de cujus`), le mandant, la référence du
  mandat et sa date. S'appuie sur l'état d'enquête reprenable existant (`enquetes.py`).
- **Dévolution** : calcul local, sans réseau, des héritiers présomptifs d'après l'arbre : ordres et degrés,
  représentation, fente entre lignes paternelle et maternelle, limite du degré successible en ligne collatérale,
  conjoint survivant. Chaque règle porte sa référence au Code civil, vérifiée et datée par le constructeur ; le
  résultat est une aide, présentée comme telle, jamais une attestation.
- **Preuve** : pour chaque lien de la chaîne défunt → héritier, le statut de preuve existant (`evidence.py`) et
  les actes qui l'établissent ; un lien « probable » ou « hypothèse » bloque la mention « établi » de
  l'héritier et donne la prochaine source.
- **Exhaustivité** : chaque branche doit finir `éteinte` (preuve) ou sur des héritiers identifiés ; le dossier
  liste les branches encore ouvertes. C'est le tableau de la commande `/descendants`, appliqué à toutes les
  lignes successibles, pas seulement à la descendance d'un ancêtre.
- **Actes non communicables** : les démarches propres aux professionnels (autorisation de consultation des
  actes récents, demande au notaire ou au procureur) sont décrites dans le skill `droit-communicabilite`, avec
  leurs textes, relevés et datés ; le plugin prépare les courriers, il n'obtient rien par lui-même.
- **Livrables** : tableau généalogique du dossier (export SVG existant, limité aux lignes utiles) et rapport au
  mandant (agent rédacteur, chaque affirmation sourcée). Ce sont des documents **privés remis au mandant** :
  ils nomment des vivants, sortent par un export privé explicite, et ne passent par aucun canal de publication.

Hors périmètre de ce lot : contrat de révélation, honoraires, comptabilité du dossier, signature électronique.

## Précisions après relecture

Constats du relecteur sur le code, et décisions de l'assistant (acceptées en bloc).

1. **Mode autonome.** Aujourd'hui `GENEALOGISTE_ECRITURE=interdite` ne refuse que la classe
   écriture (`server.py`, contrôle des classes) ; les outils de recherche sont en collecte et passent. Rien
   n'empêche donc une campagne de chercher des vivants une fois le réglage ouvert. Deux options : (a) règle
   serveur nouvelle, `RECHERCHE=oui` sans effet quand `ECRITURE=interdite`, plus consigne de l'agent en `MODE
   AUTONOME` ; (b) recherche de vivants permise en autonome, contact toujours exclu (l'envoi est en classe
   écriture, déjà refusé). Retenu : (a) par défaut, (b) par une troisième valeur du réglage
   (`GENEALOGISTE_VIVANTS_RECHERCHE=oui+autonome`).
2. **Courrier et `GARDE_VIVANTS`.** `courrier_proposer`, `courrier_envoyer`, `courrier_repondre` y figurent.
   Scission : un courrier à un **service** au sujet d'un vivant (demande d'acte récent à une mairie) est ouvert
   par `RECHERCHE=oui` ; tout ce qui vise un **particulier** est ouvert par `CONTACT=oui`.
3. **Sujet et destinataire.** Aujourd'hui `personne` est le sujet du courrier (doit être décédé) et
   `destinataire` une adresse libre non contrôlée : écrire à un cousin vivant au sujet d'un ancêtre mort passe
   déjà. Décision : aucun refus nouveau avec `CONTACT=non` (pas de régression). `CONTACT=oui` ajoute la
   catégorie `particulier` du répertoire, le lien facultatif du destinataire vers une personne de l'arbre
   (champ distinct de `personne`, qui reste le sujet), le canal papier, le modèle de premier contact et le
   plafond de relances.
4. **Exclusion.** Source de vérité unique : le marqueur dans l'arbre, seul lu par `external_guard` (signature
   inchangée, arbre seul). « Refuse tout contact » sur une fiche : le serveur refuse tout courrier vers cette
   fiche et, si elle est liée à une personne de l'arbre, dépose une proposition d'arbre posant le marqueur
   (accord en deux temps, comme toute écriture). Particulier absent de l'arbre : la fiche suffit à bloquer le
   courrier ; il n'y a rien à chercher par identifiant. En mode gramps le marqueur est écrit sur Gramps Web
   comme attribut privé, au même titre que `_VIVANT`.
5. **Nom ou texte libre.** Avec `RECHERCHE=oui`, une requête par nom ou texte qui désigne un vivant de l'arbre
   part, avec la mise en garde. Une personne exclue reconnue par la même règle de correspondance (nom et
   prénom, naissance compatible) est refusée ; même règle ligne par ligne pour le lot matchID.
6. **Journal.** Paramètres complets conservés (règle « toute requête est tracée »), plus une marque `vivant`.
   Le journal est versionné et peut être poussé vers un dépôt distant : la mise en garde le dit, et
   `diagnostic` signale un dépôt distant configuré avec la recherche de vivants ouverte.
7. **Publication, cibles des tests.** Exports publics, billets, notes et médias non privés de Gramps Web. Les
   notes du coffre sont un espace privé : avec `GENEALOGISTE_NOTES_VIVANTS=masquer`, une fiche `particuliers/`
   ou un courrier nomme en clair une personne masquée ailleurs ; accepté, signalé par `diagnostic`.

## Lots

1. Réglages, garde, mise en garde, journal, exclusion, tests de publication.
2. Sources contemporaines, commande `/descendants`, consignes du chercheur.
3. Répertoire des particuliers, courriel, lettre papier, modèle de premier contact.

4. Dossier successoral : type d'enquête, dévolution, exhaustivité des lignes, livrables.

Chaque lot : une demande de fusion, `make test`, `make lint`, `make hooks`, `make validate`, `make test-codex`
si le conditionnement change, puis une version.

## Laissé au constructeur

Noms internes, forme du marqueur d'exclusion, format de la lettre imprimable, liste et adresses des sites
contemporains (relevées et datées), découpage des tests, rédaction finale de la mise en garde (relue par le
mainteneur dans la demande de fusion du lot 1).
