# Mettre à jour Genealogiste

Lire les [notes de version](https://github.com/Hiobi/Genealogiste/releases) et faire une
[sauvegarde](Sauvegardes.md) avant une migration ou une modification de votre hébergement.

## Plugin installé depuis la marketplace

Dans un terminal :

```bash
claude plugin marketplace update genealogiste
claude plugin update genealogiste@genealogiste
```

**Reconnecter le serveur MCP** : une session déjà ouverte garde le serveur de l’ancienne version (outils
manquants, commandes qui citent des outils absents). Ouvrir une nouvelle session, ou `/mcp` puis reconnecter
`genealogiste`, dans **chaque** session ouverte. Vérifier ensuite `arbre_info` : `version_serveur` doit être
celle du plugin, et un avertissement « reconnecter le serveur MCP » signale un écart (aussi dans
`/genealogiste:diagnostic`). Les chemins et le backend doivent être ceux de votre installation précédente.

**Anciennes versions** : chaque version reste dans le cache des plugins avec son environnement Python
(environ 100 Mo), sous `~/.claude/plugins/cache/genealogiste/genealogiste/<version>/`. Une fois toutes les
sessions reconnectées, et aucun processus `genealogiste-mcp` d’une ancienne version encore actif
(`pgrep -af genealogiste-mcp`), les dossiers des versions antérieures peuvent être supprimés. Ne jamais
supprimer le dossier de la version en cours ni le répertoire de données.

## Chargement local du code

Mettre à jour le checkout du **plugin**, puis relancer la session qui utilise `--plugin-dir`.
Ne pas exécuter cette opération dans le dépôt Git privé de l’arbre en pensant mettre à jour le plugin.
`uv` suit le verrou des dépendances fourni par la version du plugin.

## Docker et Portainer

Conserver les variables, les chemins et les volumes existants, mettre à jour le code puis reconstruire
l’image et recréer les services selon le [guide d’hébergement](Docker-et-Portainer.md).
Ne pas supprimer les volumes. Une image Gramps épinglée ne doit être remplacée qu’après lecture de ses
notes de migration et validation d’une restauration.

## Repères de compatibilité

- Depuis 0.23.0 : les marqueurs écrits dans les notes et dans Gramps Web suivent la forme `genealogiste`.
  Les formes antérieures (`<!-- sosa:debut … -->`, `Sosa-*`, `Sosa:auto`) restent lues ; voir les marqueurs historiques
  des [notes](../docs/notes.md#marqueurs-historiques-sosa) et de [Gramps Web](../docs/gramps-web.md#marqueurs-historiques-sosa--sosaauto).
- Depuis 0.17.0 : SDK MCP 2, exécution des outils toujours séquentielle et corps de requêtes HTTP limités à 4 Mio ;
  [détails de migration](../docs/migration-mcp-2.md).

## Ce qui a changé depuis 0.22.0

Après chaque mise à jour : reconnecter le serveur MCP dans chaque session, puis vérifier `version_serveur`.
Le détail est dans chaque note de version.

- [0.23.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.23.0) : **recherche autonome**. État d’enquête reprenable, budget d’enquête (requêtes par
  site, images), mode `--autonome` et `/genealogiste:campagne` ; file de propositions et `/genealogiste:valide`.
  Classes de permission (lecture, collecte, proposition, écriture). Débit partagé entre sessions, plafond
  journalier par site, contact facultatif (`GENEALOGISTE_CONTACT`), `GENEALOGISTE_ECRITURE=interdite`.
  Types de pièces `NOT`, `CNI`, `PM`, `COUR` ; kit Obsidian ; marqueurs `genealogiste:` (anciens lus).
  **Changement** : `GENEALOGISTE_BUDGET_DUREE_MIN` et `GENEALOGISTE_BUDGET_COUT_TOKENS` sont retirées ;
  plafonner le coût côté client (`--max-budget-usd`).
- [0.24.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.24.0) : `sources_catalogue` (archives, sites tiers, API) et
  [sites tiers](../docs/sites-tiers.md) ; parcours [Seconde Guerre mondiale](../docs/seconde-guerre-mondiale.md)
  et `variantes_noms` ; guide [organiser un fonds](Organiser-un-fonds.md) ; sondage guidé d’un registre ;
  exclusion durable d’un site après un défi anti-robot. **Changement** : les nouvelles références aux médias
  sont enregistrées en chemin relatif ; les arbres existants gardent leurs chemins.
- [0.25.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.25.0) : `archives_registres` couvre dix services (AD59 et neuf services Mnesys) ; registres
  matricules (`RM`) et tables des successions (`SUCC`) ; planche-contact sur toute visionneuse Naoned qualifiée.
- [0.26.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.26.0) : cinq services de plus (AD25, AD37, AD39, AD80, AD91) ; images d’une citation liées à
  ce qu’elles prouvent ; nouvelles opérations `supprimer_citation`, `supprimer_source`, `fusionner_sources`.
- [0.26.1](https://github.com/Hiobi/Genealogiste/releases/tag/v0.26.1) : notes accentuées reconnues sur macOS et Nextcloud ; blocages anti-robot de l’AD15 et
  de WikiTree signalés comme tels.
- [0.27.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.27.0) : codes de pièces `TSA` et `MPD` (bureaux de l’enregistrement). **Changement** : une
  déclaration de succession est proposée dans `documents/Enregistrement/` ; les pièces déjà rangées ne sont
  pas déplacées.
- [0.28.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.28.0) : alignement sur Gramps Desktop (5.2 à 6.1) et Gramps Web (API 3.13.0 à 3.26.0) :
  export et import Gramps XML et `.gpkg`, étiquettes, dates et types, noms de lieux datés, texte enrichi,
  billets du blog (`/genealogiste:billet`), tâches, groupes de noms, drapeau privé des vivants, marqueurs en
  double après une fusion (`dedoublonner_marqueurs`). **Changement** : dans Gramps, les rôles sont écrits sous
  leur nom anglais standard (affichés traduits) et `Date.text` reste vide quand il est la forme canonique ;
  seuls les objets modifiés sont réécrits.
- [0.29.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.29.0) : contexte historique sourcé (`/genealogiste:contexte`) : littérature
  savante citée (`contexte_bibliographie`), géographie historique (`lieu_historique`), presse ancienne
  (`presse_recherche`), éléments de contexte bornés au lieu et à la période de vie (`contexte_local`), pistes
  réfutables (`pistes_contexte`), contrôle des textes (`contexte_verifier`) ; parcours émigration et fenêtre de
  départ ; pays du lieu résolu avant toute piste. **Changement** : un lieu hors de France ne reçoit plus de
  série d’archives départementales, et un lieu sans pays ni département les reçoit avec « si le lieu est en
  France » ; un billet dont le texte a une section « Contexte » n’est proposé que s’il est conforme et porte
  le champ `personne`.
- [0.30.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.30.0) : base Cassini des lieux d’avant 1943,
  installée à part par chaque utilisateur avec acceptation de sa licence (`cassini_preparer`,
  `cassini_installer`, `cassini_desinstaller`), jamais fournie avec le plugin ; presse Europeana avec une clé
  personnelle (`GENEALOGISTE_CLE_EUROPEANA`, envoyée en en-tête) ; gabarit Wikidata départemental pour
  `contexte_local`. **Changement** : `contexte_verifier` (listes v3) refuse un billet dont le récit nomme un
  événement de sa liste sans source individuelle, et n’émet qu’un avertissement quand la phrase porte une
  source individuelle ; nouvelle variable `GENEALOGISTE_REFERENTIELS_DIR` (dossier de la base Cassini).
- [0.30.1](https://github.com/Hiobi/Genealogiste/releases/tag/v0.30.1) : correctifs. `arbre_appliquer`,
  `pieces_appliquer`, `marqueurs_migrer_appliquer`, `gramps_bascule_appliquer` et `cassini_installer`
  refusent un jeton émis par un autre outil avec un message qui nomme le bon outil, sans le consommer (#364) ;
  `citation.qualite` limitée à un entier de 0 à 3, une valeur illisible déjà présente dans `arbre.ged` ou
  Gramps Web n’empêche plus le chargement de l’arbre et apparaît dans `arbre_coherence`
  (`qualite_invalide`) (#371).
- [0.31.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.31.0) : **fonds numérisés des AD59**.
  `archives_registres(service="AD59")` accepte `REC` (recensements), `RM` (matricules, tables et fiches),
  `SUCC` (successions et absences), `FD` (fiches décès), `HYP` (hypothèques, aussi `HYPI`, `HYPT`, `HYPR`)
  et `CAD` (cadastre consulaire et napoléonien) (#375 à #379). Le **classeur 3 E** indique, pour un registre
  d’état civil du XXe siècle absent en ligne, sa cote et l’année de mise en ligne prévue (#374) ; la couverture
  des recensements distingue ce qui est en ligne de ce qui n’est consultable qu’en salle de lecture (#375).
  `make veille-ad59` contrôle la dérive des formulaires AD59, lit les fils d’ajouts du forum et signale un
  nouveau classeur 3 E ; `diagnostic` signale un référentiel AD59 de plus d’un an (#380). Nouvel hôte dans la
  politique d’accès : le forum des AD59 (10 s, 20 requêtes par jour). Aucun nouvel outil MCP, signatures et
  clés existantes inchangées (champs ajoutés dans les réponses) ; reconnecter le serveur MCP. Pas encore
  éprouvé : images et planches-contacts sur ces fonds ; fiches décès, délai de communicabilité fondé sur la
  seule page du service.
- [0.32.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.32.0) : **recensements hors du Nord**.
  `archives_registres(type_acte="REC")` vaut aussi pour AD14, AD19, AD25, AD27, AD37, AD39, AD51, AD55, AD58,
  AD69, AD80, AD90 et AD91 (formulaires relevés le 28 novembre 2026 ; localisation seule, sans état de la
  collection) ; AD972 reste refusé (pas de formulaire), AD73 n’est pas interrogé (son `robots.txt` interdit la
  recherche) (#392). Cadastre AD59 : plus aucun plan écarté sur sa date, lots triés et situés par
  `position_periode` (antérieur, contemporain, postérieur) (#391). Nouvelle page [Claude Desktop](Claude-Desktop.md)
  (onglet Code pris en charge, chat non). Aucun nouvel outil MCP, signatures et clés existantes inchangées
  (champs ajoutés) ; reconnecter le serveur MCP. Pas encore éprouvé : veille de dérive des nouveaux formulaires ;
  Claude Desktop sans recette.
- [0.35.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.35.0) : **images AGATHA**.
  Nouvel outil `agatha_image(source, page…)` (classe écriture, accord demandé à chaque appel) : télécharge une
  vue IIIF des Archives de l'État après `agatha_connexion`, compteur local plafonné à 100 images par jour.
  `archives_naviguer` liste les vues du manifeste ; `archive_image` et `piece_archiver` reprennent les images
  déjà en cache. Mention « AGR Copyright » dans la réponse et la fiche de la pièce : publication soumise à
  redevance. Le client HTTP espace aussi la requête qui suit une redirection (#422) ; reconnecter le serveur MCP.
- [0.40.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.40.0) : **visages, un dossier ou une liste en un seul accord**. Nouvel outil `visages_comparer_dossier` : un dossier entier (200 images au plus, sous-dossiers en option), réponse bornée aux paires les plus proches et aux plus proches voisins de chaque visage, copies d'une même image écartées, aucun regroupement ni seuil. `visages_suggerer` accepte une liste de 1 à 200 photographies. Scores toujours bruts et non étalonnés ; voir `docs/visages-experimental.md`.
- [0.39.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.39.0) : **visages, reconnaissance à la demande
  de l'assistant** (PR #465), toujours expérimental. Deux outils MCP : `visages_comparer` (similarités brutes
  entre les visages de 2 à 12 photographies locales) et `visages_suggerer` (personnes de l'arbre les plus proches
  parmi les portraits déjà identifiés, backend fichier). Calcul local sans réseau, rien d'enregistré ; les scores,
  cadres et noms de fichiers sont en revanche transmis au modèle de langage, d'où l'accord demandé à chaque appel
  et la confirmation des droits. Modèles à fournir par `GENEALOGISTE_VISAGES_*`, bibliothèques du moteur à ajouter
  à l'environnement du serveur (voir `docs/visages-experimental.md`). Indexation, décisions d'identité et
  rattachement restent en terminal. Scores non étalonnés. Reconnecter le serveur MCP.
- [0.38.1](https://github.com/Hiobi/Genealogiste/releases/tag/v0.38.1) : **visages, grands visages détectés**
  (PR #463). Le détecteur ne voyait pas les visages larges de plus de 400 points environ, donc les portraits
  serrés numérisés en haute définition. La détection est refaite sur des copies réduites et les doublons sont
  fusionnés. Les vecteurs déjà indexés avec les moteurs `opencv` et `arcface` sont à recalculer. Seuil de
  confiance du détecteur inchangé ; aucune mesure de qualité publiée. Reconnecter le serveur MCP.
- [0.38.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.38.0) : **visages, suites d'un premier essai
  réel** (#458, PR #459 et #460), toujours expérimental et hors MCP. `genealogiste-visages-comparer` affiche les
  similarités brutes entre les visages de quelques photographies, sans registre ni rien d'enregistré, dans un
  terminal interactif seulement. Le banc refuse les copies d'une même image annotées comme deux prises de vue.
  Troisième moteur, ArcFace sous ONNX Runtime (option `visages-arcface`, poids à fournir, réservés à la recherche
  non commerciale). Les seuils publiés avec les modèles ne valent pas pour les tirages anciens ; aucune mesure de
  qualité n'est publiée. La recette des services d'archives ne tourne plus sur GitHub (PR #461). Aucun outil MCP
  ajouté ; reconnecter le serveur MCP.
- [0.37.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.37.0) : **reconnaissance faciale assistée,
  expérimentale et locale** (#453, PR #456). Lanceurs en ligne de commande, hors MCP, à installer à part (voir
  `docs/visages-experimental.md`) : calcul dans un processus sans réseau, registre et index chiffrés, chaque
  visage revu par vous avant toute proposition de rattachement (fichier ou Gramps Web). Aucune mesure de qualité
  sur photographies anciennes n'est encore publiée. Correctif GEDCOM : la région d'un média lié (`CROP`, `TITL`)
  n'est plus perdue à la réécriture. Aucun outil MCP ajouté ; reconnecter le serveur MCP.
- [0.36.2](https://github.com/Hiobi/Genealogiste/releases/tag/v0.36.2) : **`arbre_proposer` plus rapide** (#447,
  PR #451). Statuts de preuve et contrôles de cohérence repris pour les personnes inchangées, plus de copies
  complètes de l'arbre pour comparer. Banc (2 100 personnes) : `arbre_proposer` 7,4 → 4,9 s,
  `propositions_reprendre` 8,8 → 5,3 s. Reconnecter le serveur MCP.
- [0.36.1](https://github.com/Hiobi/Genealogiste/releases/tag/v0.36.1) : **écritures Gramps plus rapides** (#447,
  PR #448). Les outils réseau (archives, Gallica, recherches) ont leur propre verrou et ne bloquent plus
  `arbre_proposer` ni `arbre_appliquer` ; plus de copie complète de la base à chaque rafraîchissement ;
  journal des transactions relu de façon incrémentale. Banc (2 100 personnes) : `arbre_appliquer` 3,0 → 0,5 s,
  `propositions_reprendre` 15,4 → 9,4 s. Reconnecter le serveur MCP.
- [0.36.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.36.0) : **presse ancienne, ANOM, sépultures**.
  Gallica : `gallica_fascicules`, `gallica_pagination` (page imprimée à côté de la vue), `gallica_notice` avec
  repli sur l'entrepôt OAI-PMH de la BnF, `lieu` dans `gallica_recherche`, `make capture-gallica` (#430).
  `presse_importer` (classe écriture) : import manuel d'une page de presse (RetroNews…) sans requête ; citation
  de presse à sept éléments. ANOM : `anom_recherche` (état civil, moteur Ligeo) et `anom_migrer_urls` (anciennes
  URL `caomec2`, proposition) (#429). `contexte_bibliographie` : OpenAlex, Persée (SPARQL), IdRef sur demande
  (#344). Sépultures dans `liens_recherche` et `prochaine_source` (#354) ; archives judiciaires et FranceArchives
  (#426, #427) ; import Gramps : pertes détaillées objet par objet (#269) ; Mnesys : fonds AD91, AD51, AD37, AD80
  et `make veille-mnesys` (#392) ; `lieu_historique` motive une population non lue (#346). Reconnecter le
  serveur MCP.
- [0.34.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.34.0) : **archives belges (AGATHA)**.
  Pour un lieu en Belgique, `archives_service`, `communicabilite` (délais belges : décès 50 ans, mariages 75,
  naissances 100, registres de population 120), `liens_recherche`, `cotes_a_consulter` et `prochaine_source`
  répondent avec les Archives de l'État au lieu du renvoi générique ; `archives_registres(service="AGATHA",
  commune, annee…)` liste registres paroissiaux, état civil et tables sans compte ni nom envoyé (#420). Nouvel
  outil `agatha_connexion` (classe écriture, accord demandé) et variables `GENEALOGISTE_ARCH_BE_USER` /
  `GENEALOGISTE_ARCH_BE_PASSWORD`. AGATHA n'a pas d'API publique : points d'accès internes, 3 s entre requêtes,
  100 par jour. Images en voie manuelle (#422) ; reconnecter le serveur MCP.
- [0.33.0](https://github.com/Hiobi/Genealogiste/releases/tag/v0.33.0) : **cadastre hors du Nord**.
  `archives_registres(type_acte="CAD")` vaut aussi pour AD14, AD19, AD25, AD39, AD55, AD58, AD69, AD90 et AD91
  (formulaires relevés le 28 novembre 2026) : plans seulement, aucun plan écarté sur sa date, lots triés et
  situés par `position_periode` ; matrices et états de section signalés (`cadastre.autres_documents`), non
  interrogés (#392). Clé de référentiel `champs_lieu` (champ de lieu déclaré par formulaire). Le **COG** par
  défaut passe au millésime 2026 : `geo_historique` et `lieu_historique` voient les mouvements de communes de
  2024 et 2025 (#350). Dépendances : setup-uv 10.4.0, httpx2 2.16.2, ruff 0.17.6. Aucun nouvel outil MCP,
  signatures et clés existantes inchangées (champs ajoutés) ; reconnecter le serveur MCP. Pas encore éprouvé :
  cadastre d'AD27 (plans sans média image) ; veille de dérive des nouveaux formulaires.

Pour la version publiée actuellement, se référer à la page Releases et au numéro du pied de page du wiki.
