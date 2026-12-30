# Genealogiste

**Un assistant de recherche familiale dans Claude Code et Codex.**

Partez d’une personne ou d’un acte, croisez les sources et construisez un arbre documenté.
Genealogiste vous aide à distinguer les faits étayés, les hypothèses et les homonymes.

[Premiers pas](https://github.com/Hiobi/Genealogiste/wiki/Demarrage) · [Documentation](https://github.com/Hiobi/Genealogiste/wiki) · [Commandes](https://github.com/Hiobi/Genealogiste/wiki/Commandes) · [Dépannage](https://github.com/Hiobi/Genealogiste/wiki/Depannage)

## Ce que vous pouvez faire

| Votre besoin | Ce que le plugin apporte |
|---|---|
| Retrouver une personne | Recherche dans plusieurs sources, variantes de noms et comparaison des candidats |
| Vérifier une filiation | Citations, analyse des contradictions et vérification indépendante |
| Trouver un acte | Registre retrouvé par commune et année (AD59, quatorze services Mnesys et, pour la Belgique, les Archives de l'État : [AGATHA](docs/archives-belges.md), images téléchargées une à une sur accord ; état civil des Archives nationales d'outre-mer par `anom_recherche`), vue repérée, pièce archivée. Depuis décembre 2026, AD59 et dix services Mnesys vérifient le navigateur avant de répondre : le plugin ne franchit pas cette vérification et prépare la consultation manuelle ([ADR 0001](docs/adr/0001-defis-anti-robot.md)) |
| Exploiter un acte | Aide à la transcription, relevé des témoins et classement des pièces |
| Organiser votre travail | Fiches Markdown/Obsidian, journal et prochaines recherches prioritaires |
| Mener une enquête longue | État d’enquête reprenable, budget, mode autonome et campagne sans surveillance ; propositions validées une à une |
| Construire et partager un arbre | GEDCOM versionné en Git ou connexion à Gramps Web ; échange Gramps XML et `.gpkg` avec Gramps Desktop ; exports masqués par défaut |

Les sources sont principalement françaises. Certains sites sont consultés par API ; d’autres nécessitent
une consultation manuelle. Pour les actes, vous pouvez fournir un lien IIIF international, un lien de
visionneuse AD59 ou un fichier : [lecture et archivage des pièces](https://github.com/Hiobi/Genealogiste/wiki/Pieces-et-medias).
[Services d’archives : fonctions et limites](https://github.com/Hiobi/Genealogiste/wiki/Services-archives).
**Une correspondance trouvée n’est pas une preuve.**

## Installer et démarrer

Il vous faut **Claude Code**, **Git** et **[uv](https://docs.astral.sh/uv/getting-started/installation/)**.
Le serveur utilise Python **3.11 ou plus** ; uv peut installer une version compatible au premier lancement.
Facultatif : **Tesseract** avec le français (`tesseract-ocr-fra`) pour convertir les PDF scannés en texte
(`pdf_markdown`, voir [pièces](docs/pieces.md#pdf-dactylographiés-ou-imprimés--markdown)).

Dans un terminal, installez le plugin pour votre compte :

```bash
claude plugin marketplace add Hiobi/Genealogiste
claude plugin install genealogiste@genealogiste --scope user
```

Ouvrez une nouvelle session Claude Code depuis un **dossier de travail privé**, distinct du dépôt du plugin.
Au premier lancement, uv installe les dépendances ; le premier accès à l’arbre crée un GEDCOM vide local. Aucun compte de source externe
n’est nécessaire pour commencer à consulter un arbre local.

Demandez ensuite :

> Utilise l’outil arbre_info de Genealogiste et indique le backend et le nombre de personnes.

Un arbre neuf doit indiquer le mode `fichier` et **0 personne**. Dans `/mcp`, vérifiez que le serveur
`genealogiste` est connecté. Si une erreur apparaît, lancez `/genealogiste:diagnostic` (contrôle, état, remède) puis suivez le [dépannage](https://github.com/Hiobi/Genealogiste/wiki/Depannage).

Pour un autre dossier de données, Gramps Web ou Docker : [installation détaillée](https://github.com/Hiobi/Genealogiste/wiki/Installation). Sur un serveur sans interface (VPS) : [installation sur un serveur](https://github.com/Hiobi/Genealogiste/wiki/Serveur).

## Un premier parcours

Avec un **GEDCOM fictif ou une copie privée** de votre arbre, dans Claude Code :

```text
/genealogiste:import /chemin/prive/exemple.ged
/genealogiste:fiche I1
/genealogiste:lacunes I1
```

Relisez le bilan et le diff de l’import avant de l’approuver. Utilisez ensuite les identifiants réellement
présents dans votre arbre. Le [tutoriel avec les données fictives du projet](https://github.com/Hiobi/Genealogiste/wiki/Demarrage)
détaille ce parcours et le résultat attendu.

Toutes les commandes : `cherche`, `enquete`, `campagne`, `acte`, `transcris`, `fiche`, `lacunes`, `verifie`,
`recoupe`, `preuve`, `recit`, `contexte`, `ascendance`, `descendance`, `ajoute`, `modifie`, `fusionne`, `valide`, `import`,
`export`, `organise`, `billet`, `journal` et `diagnostic`, chacune préfixée de `/genealogiste:`
([rôle et arguments de chaque commande, outils du serveur](https://github.com/Hiobi/Genealogiste/wiki/Commandes)).

Vous avez déjà un dossier de scans, de photos d’archives ou de PDF d’actes, éventuellement avec des notes
Markdown ? Demandez simplement « organise ce dossier de scans » ou lancez `/genealogiste:organise <dossier>` :
un plan vous est présenté avant tout déplacement, et tout s’annule. Le guide
[organiser un fonds](https://github.com/Hiobi/Genealogiste/wiki/Organiser-un-fonds) décrit trois départs :
dossier existant, base depuis zéro, arbre GEDCOM ou Gramps Web. Obsidian n’est pas nécessaire.

## Vos données et vos décisions

- Arbres, actes, notes et identifiants restent dans des emplacements privés **hors du dépôt du plugin**.
  Par défaut : `~/.local/share/genealogiste` (ou le dossier XDG configuré).
- Les éditions de l’arbre passent par une proposition et un diff, puis par l’application après accord.
  Les hooks Claude ajoutent la confirmation ; un autre client MCP doit avoir sa propre politique d’approbation.
- Lecture, collecte (sources, aperçus, archivage d’une pièce nouvelle) et propositions se font sans demande ;
  toute écriture (arbre, Gramps Web, vos fichiers), suppression ou usage d’identifiants demande votre accord
  ([classes de permission](docs/securite.md#confirmations-hooks)).
- Une enquête a un budget (requêtes par site, images lues), compté sur tous les outils de collecte, et
  s’arrête proprement à l’épuisement ; le coût réel se plafonne côté client (`--max-budget-usd`) ; chaque
  service d’archives, et chaque API, reçoit au plus 1000 requêtes par jour
  ([politique d’accès par service](docs/securite.md#politique-daccès-par-service)). Réglages :
  `GENEALOGISTE_BUDGET_*`, `GENEALOGISTE_PLAFOND_JOUR_ARCHIVES`, `GENEALOGISTE_PLAFOND_JOUR_DEFAUT` et
  `GENEALOGISTE_PLAFONDS_JOUR` (`.env.example`).
- Aucun contact personnel n’est envoyé aux sites par défaut ; `GENEALOGISTE_CONTACT` (facultatif) ajoute
  l’adresse ou l’URL de votre choix au User-Agent de chaque requête externe
  ([identification](docs/securite.md#identification--user-agent-et-contact-facultatif)).
- Contexte historique : `/genealogiste:contexte <personne ou lieu>` situe un individu dans son époque à partir des
  seules références consultées par le plugin (rien n’est affirmé de mémoire ; « contexte non documenté » quand rien
  n’est trouvé) et propose des pistes de recherche ; le contexte oriente, il ne conclut pas. Six outils :
  `contexte_local`, `pistes_contexte`, `contexte_bibliographie`, `presse_recherche`, `lieu_historique`,
  `contexte_verifier` ([parcours d’usage](docs/contexte-historique.md#parcours-dusage)).
- **Presse ancienne (Gallica)** : `gallica_recherche` cherche un patronyme (expression exacte), un lieu et une
  période en une requête, résultats paginés ; `gallica_recherche_document` rend la vue et la **page imprimée** ;
  `gallica_notice` la notice du fascicule (titre, date, numéro, lieu d’édition, institution de conservation,
  mention de source ; repli sur l’entrepôt OAI-PMH officiel de la BnF si le service est bloqué),
  `gallica_fascicules` les numéros d’un périodique par année, `gallica_pagination` la correspondance vue ↔ page.
  Un blocage anti-robot est rendu tel quel, jamais contourné ([API, accessibilité, conditions](docs/presse-ancienne.md)).
- Presse lue par vous-même (RetroNews, Gallica, autre site) : `presse_importer` prend l’adresse que vous collez et
  ce que vous avez relevé (titre du journal, date, page, titre de l’article, extrait) et rend la référence, la
  citation (ISO 690 et *Evidence Explained* ; un élément absent est écrit « [Non renseigné : …] », jamais deviné)
  et la trace au journal ; l’extrait porte « transcription utilisateur, non vérifiée ». Votre accord est demandé à
  chaque appel : vous attestez avoir consulté la page. Aucune requête n’est
  émise : RetroNews est un service sur abonnement dont le `robots.txt` interdit les robots d’IA, ses CGU et CGV
  sont à lire sur le site ; une citation Gallica porte la mention « Source gallica.bnf.fr / BnF »
  ([détail et contraintes juridiques](docs/presse-ancienne.md#retronews)).
- Base Cassini locale (facultative) : avant 1943, `lieu_historique` répond « inconnu ». Si vous le demandez,
  `cassini_preparer` présente la base Cassini de l’EHESS redéposée sur Nakala (25 Mo, licence CC BY-NC-SA 4.0 : pas
  d’usage commercial, attribution, partage dans les mêmes conditions ; licence d’origine non vérifiée), puis
  `cassini_installer` la télécharge après votre accord, hors du plugin et de tout dépôt Git
  (`GENEALOGISTE_REFERENTIELS_DIR`). Le plugin ne contient ni ne redistribue ce fichier ; `cassini_desinstaller`
  le retire ([détail](docs/contexte-historique.md#base-cassini-locale-facultative)).
- Services de contexte historique (HAL, Sudoc, Persée, Crossref…) : `GENEALOGISTE_CONTEXTE_SERVICES` choisit
  ceux qui sont interrogés ; clés personnelles `GENEALOGISTE_CLE_EUROPEANA`, `GENEALOGISTE_CLE_OPENALEX`,
  `GENEALOGISTE_CLE_NARA`, `GENEALOGISTE_CLE_APE`, jamais affichées ; `GENEALOGISTE_CROSSREF_MAILTO` vide par défaut ;
  `GENEALOGISTE_CONTEXTE_STYLE_CITATION` (`iso690` ou `evidence_explained`) pour le style des références
  ([services de contexte](docs/contexte-historique.md#services-de-contexte)).
- Clé Europeana : gratuite et **personnelle**, à demander par chaque utilisateur depuis son compte europeana.eu
  (menu du compte, « Manage API keys », accepter les conditions d’usage de la clé, « Request a Personal API key »),
  puis à écrire dans `<données>/.env` (`GENEALOGISTE_CLE_EUROPEANA=…` et
  `GENEALOGISTE_CONTEXTE_SERVICES=defaut,EUROPEANA`) ou dans le fichier d’environnement du conteneur Docker. Elle
  ne se partage pas et le plugin n’en fournit aucune. Sans elle, Europeana est écarté sans erreur. Avec elle,
  `presse_recherche` interroge Europeana (notices de documents patrimoniaux, pas le texte des journaux) ; la clé
  part dans un en-tête, jamais dans une URL, un journal ni le cache
  ([démarche, emplacements et limites](docs/contexte-historique.md#clé-personnelle-europeana)).
- Courrier aux mairies et aux archives : `courrier_proposer` prépare le brouillon d’une demande dans une note
  Obsidian (`courriers/`), `courrier_envoyer` l’envoie depuis votre boîte par SMTP, un courrier à la fois et après
  votre accord, puis note la date d’envoi. Réglages `GENEALOGISTE_SMTP_*` dans votre `.env` local : le mot de passe
  n’est jamais transmis au modèle, affiché ni journalisé ; aucun courrier au sujet d’une personne présumée vivante
  Sur option, `courrier_releve` et `courrier_reponse_enregistrer` lisent en lecture seule les réponses reçues
  et les rangent dans la note, pièces jointes comprises ; `courrier_non_rattaches` et `courrier_rattacher`
  retrouvent celles qui arrivent d’une autre adresse ou hors du fil, et `courrier_repondre` prépare une réponse
  ou une relance dans la même conversation (un brouillon : l’envoi reste soumis à votre accord). Si la boîte est
  dédiée à la généalogie (`GENEALOGISTE_SMTP_BOITE_DEDIEE=oui`), `courrier_synchroniser` en garde une copie dans
  le coffre, une note par message, que `courrier_boite` lit sans connexion : un petit client de messagerie, où la
  lecture et la validation restent de votre fait et où les signes d’hameçonnage sont signalés. Un répertoire des services contactés (une fiche Markdown
  par mairie ou service d’archives dans `repertoire/`, avec ses contacts, ses formulaires et la source de chaque
  adresse) se construit par l’usage : `repertoire_rechercher` relève les coordonnées officielles dans l’Annuaire
  de l’administration, les envois et les réponses le tiennent à jour, et `courrier_proposer` signale les courriers
  déjà adressés au même service
  ([usage et réglages](docs/courrier.md), [garanties](docs/securite.md#courrier-smtp--identifiants-hors-du-modèle)).
- Pour une recherche sans surveillance (`/genealogiste:campagne`, tâche planifiée), `GENEALOGISTE_ECRITURE=interdite`
  fait refuser par le serveur lui-même toute écriture, quel que soit le mode de permission du client ; les
  conclusions attendent dans la file de propositions ([campagne sans surveillance](docs/campagne.md)).
- Des gardes limitent les recherches externes sur les personnes présumées vivantes ; les exports masquent
  les vivants et les objets privés par défaut. Relisez toujours ce que vous comptez partager.
  Deux réglages, fermés par défaut, lèvent ces gardes
  ([personnes vivantes](docs/securite.md#recherche-de-personnes-vivantes--deux-réglages)) :

  | Variable | Valeurs | Défaut | Effet |
  |---|---|---|---|
  | `GENEALOGISTE_VIVANTS_RECHERCHE` | `non` \| `oui` \| `oui+autonome` | `non` | recherche externe sur une personne présumée vivante ; `oui+autonome` l’autorise aussi sans surveillance |
  | `GENEALOGISTE_SIGNATAIRE` | identifiant de l'arbre | vide | vous-même, si vous figurez dans votre arbre : votre signature ne fait pas refuser un [courrier sans personne](docs/courrier.md#courrier-institutionnel-sans-personne) ; aucun autre effet |
  | `GENEALOGISTE_VIVANTS_CONTACT` | `non` \| `oui` | `non` | courrier à un particulier au sujet d'un vivant (`non` : vers une mairie, des archives ou une paroisse du répertoire seulement) ; `oui` exige `GENEALOGISTE_VIVANTS_RECHERCHE` ouvert |

[Confidentialité et limites](https://github.com/Hiobi/Genealogiste/wiki/Confidentialite) · [Sauvegarder et restaurer](https://github.com/Hiobi/Genealogiste/wiki/Sauvegardes)

## Pour aller plus loin

[Wiki : tous les guides](https://github.com/Hiobi/Genealogiste/wiki) · [Signaler un problème](https://github.com/Hiobi/Genealogiste/issues) · [Proposer une amélioration](https://github.com/Hiobi/Genealogiste/issues/new) · [Signaler une vulnérabilité en privé](https://github.com/Hiobi/Genealogiste/security/advisories/new)

Dans l’application **Claude Desktop**, utiliser l’onglet Code (le chat n’est pas pris en charge) : [guide Claude Desktop](https://github.com/Hiobi/Genealogiste/wiki/Claude-Desktop).
Pour **Codex CLI**, suivre le [guide d’installation et d’approbation](https://github.com/Hiobi/Genealogiste/wiki/Codex) :
le paquet fournit les skills ; un profil séparé active le MCP avec confirmation native de chaque outil.
Les notes utilisent un coffre local par défaut. Un [coffre distant SimpleSync](docs/notes.md#coffre-distant-simplesync-493)
est disponible sur option, avec accord de transfert et suivi explicite des conflits ; pièces et médias restent locaux.

Le mode fichier fonctionne sans Gramps Web ni Obsidian. L’ancien exporteur FamilySearch est désactivé ;
un GEDCOM obtenu séparément peut être importé.
Versions testées en continu : Gramps Web (API 3.13.0 à 3.26.0) et Gramps Desktop 5.2, 6.0 et 6.1 pour les fichiers
Gramps XML ([Gramps Web](docs/gramps-web.md#compatibilité-des-versions), [Gramps Desktop](docs/gramps.md#versions)).
Avec Gramps Web, la mise en forme de vos notes est préservée ; `GENEALOGISTE_GRAMPS_NOTES_LIENS=true` (désactivé par
défaut) ajoute des liens cliquables aux notes de preuve, après un recalcul que vous validez
([texte enrichi](docs/gramps-web.md#texte-enrichi-et-liens-internes-279)).
`GENEALOGISTE_GRAMPS_TACHES=true` (désactivé par défaut) rend le plan de recherche visible dans la vue Tâches
de Gramps Web, une proposition validée à la fois ([tâches](docs/gramps-web.md#tâches-263)).
Gramps Web ne masque pas les personnes vivantes aux comptes Invité : `gramps_proteger_vivants` propose de les marquer
privées avec leurs données, et `GENEALOGISTE_GRAMPS_PRIVE_VIVANTS=propose` (désactivé par défaut) ajoute ce marquage
aux propositions qui les touchent ; toujours après votre accord ([vivants et privé](docs/gramps-web.md#vivants-et-privé-264)).

Pour contribuer : [CONTRIBUTING.md](CONTRIBUTING.md), [architecture et conventions](CLAUDE.md),
[tests et CI](docs/integration-continue.md). Licence : [GPL-3.0](LICENSE).
