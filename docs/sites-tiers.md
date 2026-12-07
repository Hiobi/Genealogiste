# Sites tiers de généalogie

Fichier : `mcp/src/genealogiste_mcp/referentiels/sites_tiers.json` (#181), chargé par `sites_tiers.py`.

Le [référentiel des archives](archives.md) décrit les **archives publiques**. Celui-ci décrit tout le reste :
cercles et associations, réseaux de relevés bénévoles, bases thématiques (protestants, déportés, émigrants…),
annuaires, outils de lieux, monuments et cimetières, arbres collaboratifs. Beaucoup sont consultables
librement ou sur simple inscription et comblent les lacunes des AD (contrats de mariage, notaires, BMS
relevés, inscription maritime).

**Un relevé est une source dérivée.** Il donne une piste (date, commune, numéro d'acte) ; il faut ensuite
remonter à l'acte original avant de conclure (méthode GPS). Le plugin ne fait **aucune requête** vers ces sites :
il propose des liens à ouvrir dans le navigateur de l'utilisateur, qui colle ensuite le résultat avec
`source_collee`. Un site protégé (captcha, Cloudflare, adhésion) reste un simple lien, sans contournement.

## Utilisation

| Outil | Apport |
|---|---|
| `sources_catalogue(departement, type, acces, theme)` | tout ce que le plugin connaît : archives publiques, sites tiers, services interrogés par API ; sans argument, le catalogue complet |
| `liens_recherche(…, lieu)` | `sites_tiers` : cercles et relevés couvrant le département du lieu, puis réseaux nationaux de relevés (GeneaBank, FranceGenWeb) |
| `liens_recherche(…, lieu, decede_vers)` | `sepultures` : sites de sépultures pour une personne **décédée** seulement ([détail](#sépultures-354)) |
| `cotes_a_consulter(fait, date, lieu)` | `sites_tiers` : mêmes pistes avant le dépouillement des registres |

Exemples : `sources_catalogue(departement="29")`, `sources_catalogue(theme="ww2")`,
`sources_catalogue(type="lieux")`, `sources_catalogue(acces="libre", type="base_thematique")`.

## Format d'une entrée

```json
{"code": "GENEABANK", "nom": "GeneaBank", "url": "https://www.geneabank.org/frenind.php",
 "type": "releves_benevoles", "zone": ["FR"], "acces": "mixte", "nature": "index",
 "actes": ["BMS", "NMD"],
 "recherche": "https://gbkcouples.geneabank.org?nom={nom}&nomconjoint=&prenom={prenom}&prenomconjoint=",
 "protection": "aucune", "site_repond_le": "2026-11-16", "verifie_le": "",
 "origine": "relevé curl/WebFetch du 2026-11-16 (#181)", "notes": "…"}
```

| Champ | Valeurs |
|---|---|
| `type` | `releves_benevoles`, `annuaire`, `cercle_departemental`, `base_thematique`, `lieux`, `cimetieres_monuments`, `arbre_collaboratif` |
| `zone` | codes de département (`59`, `2A`, `974`) ou `FR` (France entière), `CA` (Canada), `INT` |
| `acces` | `libre`, `inscription_gratuite`, `adhesion`, `points`, `mixte`, `a_determiner` |
| `nature` | `releve_derive`, `index`, `image`, `notice`, `outil` |
| `protection` | `aucune`, `captcha`, `cloudflare`, `connexion`, `defi_js` (défi JavaScript d'un pare-feu autre que Cloudflare), `robots` (site refusé aux clients automatisés : `robots.txt` excluant les agents, ou HTTP 403 sans défi) ; vaut pour un client automatisé à la date du relevé |
| `periode` | `{"de": 1940, "a": 1945}` (bornes facultatives) : filtre sur la vie de la personne |
| `themes` | libres : `ww1`, `ww2`, `deportes`, `protestants`, `juifs`, `emigration`, `mariniers`… |
| `recherche` | modèle d'URL **https** avec `{nom}` / `{prenom}`, seulement pour un site sans protection |
| `verifie_le` | date de **contrôle humain** de l'entrée ; vide après tout peuplement automatique |

Les URL acceptent `http` quand le site n'a pas de version https (petits cercles hébergés chez Free, Blogspot…).
`sites_tiers.validate()` contrôle ce schéma ; `tests/test_sites_tiers.py` l'exécute.

## Peuplement

- **Relevé initial du 2026-11-16** (issue #181) : réseaux de relevés, échantillon de cercles, bases
  thématiques et outils de lieux, observés avec `curl`/WebFetch sans contournement.
- **Annuaire de la FFG** (relevé du 2026-11-18) : cercles régionaux et départementaux, extraits des données
  de la carte de <https://www.genefede.eu/associations-federees-par-departements/> par
  `scripts/importer_sites_tiers.py`. La zone est le **département du siège** : la couverture réelle peut être
  plus large (cercle régional) ou plus étroite (cercle local). L'accès est `a_determiner` tant que personne
  n'a lu le site. Sans site propre dans l'annuaire, le lien pointe vers la fiche FFG.
- Couverture : au moins un cercle pour 73 départements. Pour les autres, `sources_catalogue` renvoie les
  annuaires FFG, RFG et Geneawiki. Ne pas deviner de domaines : plusieurs domaines devinés de cercles ne se
  résolvaient pas ou étaient parqués.

- **Émigration** (relevé HTTP du 2026-11-23, #284) : guides de NARA (`NARA-IMMIGRATION`,
  `NARA-NATURALISATION`, `NARA-WW1-DRAFT`, `NARA-RECENSEMENTS`) et recherche d'arrivées de la Statue of Liberty &
  Ellis Island Foundation (`ELLIS-ISLAND`, accès aux images non relevé : `a_determiner`), zone `INT`. Non ajoutés
  faute de réponse pendant le relevé : Bibliothèque et Archives Canada (délai dépassé), à vérifier.

Écartés au relevé : domaines parqués (egmp.fr, cgma.fr, mariniers.fr), sites commerciaux (geopatronyme.com,
genealogiequebec.com), Bigenet (hors service), geneafrance.com (reprend l'INSEE et Mémoire des hommes),
cimetieres-de-france.fr (certificat invalide), jewishgen.org (indisponible le 2026-11-16 ; son registre des
sépultures est entré au relevé du 2026-12-07, voir « Sépultures »).

## Sépultures (#354)

Relevé du **2026-12-07**, depuis le VPS, avec `curl` sans en-tête de navigateur : `robots.txt`, page d'accueil
et page du formulaire de recherche quand `robots.txt` l'autorise. Aucune recherche nominative n'a été envoyée,
sauf une recherche du mot « Chopin » sur le site de l'APPL (personnalité inhumée au Père-Lachaise) pour
vérifier la forme `?s=`. Aucun contournement : un défi, un refus ou une exclusion par `robots.txt` arrête le
relevé et laisse un lien d'accueil. Aucune API publique documentée n'a été trouvée sur les pages lues : aucun
connecteur, liens seulement.

| Code | Site | Réponse au client automatisé | `robots.txt` | Recherche | Référentiel |
|---|---|---|---|---|---|
| `GENEANET-CIMETIERES` | [Geneanet cimetières](https://www.geneanet.org/cimetieres/) | HTTP 403, défi Cloudflare (accueil de la rubrique et `robots.txt`) | illisible (défi) | non relevée | `cloudflare`, lien |
| `FINDAGRAVE` | [Find a Grave](https://www.findagrave.com/) | seul `robots.txt` lu (200) | `Disallow: /` pour les agents d'IA (`Claude-User`, `ChatGPT-User`…) et les robots d'entraînement ; `ai-train=no` | non relevée (pages non lues) | `robots`, lien |
| `BILLIONGRAVES` | [BillionGraves](https://billiongraves.com/) | seul `robots.txt` lu (200) | identique à celui de Find a Grave | non relevée (pages non lues) | `robots`, lien |
| `MEMORIALGENWEB` | [MemorialGenWeb](https://www.memorialgenweb.org/) | accueil 200 ; entrée de la base `/memorial3/html/fr/` : captcha | `Crawl-delay: 5` ; robots d'entraînement d'IA exclus ; `/memorial3/sep/` (SépulturesGenWeb) exclu | derrière le captcha | `captcha`, lien |
| `MDH-SEPULTURES` | [Mémoire des hommes, Sépultures de guerre](https://www.memoiredeshommes.defense.gouv.fr/conflits-operations/sepultures-de-guerre) | 200 | `Disallow: /_arkotheque/`, `/tags/` | moteur JavaScript, aucun formulaire GET | `aucune`, lien vers la page de recherche |
| `CWGC` | [CWGC, Find War Dead](https://www.cwgc.org/find-records/find-war-dead/) | accueil 200 ; page de recherche HTTP 403, défi JavaScript (Azure WAF) | URL de résultats (`search-results?…`) et exports exclus | non relevée (défi) | `defi_js`, lien |
| `VOLKSBUND` | [Volksbund, Gräbersuche](https://www.volksbund.de/erinnern-gedenken/graebersuche-online) | 200 | `Disallow: /*?id=*`, `/typo3/` | formulaire POST avec jeton de page | `aucune`, lien vers le formulaire |
| `ABMC` | [ABMC, Burial Search](https://weremember.abmc.gov/) | 200 (application JavaScript) | absent (404) | aucun formulaire GET | `aucune`, lien |
| `JOWBR` | [JewishGen JOWBR](https://www.jewishgen.org/databases/Cemetery/) | 200 | `Crawl-delay: 2` ; `/ViewMate/`, `/family/g19*`, `/family/g20*` exclus | formulaire POST ; connexion JewishGen proposée | `aucune`, lien, accès `a_determiner` |
| `LANDRU` | [Landru Cimetières](https://www.landrucimetieres.fr/) | HTTP 403 (accueil, `/spip/`, `robots.txt`), sans défi ; répondait le 2026-11-16 | illisible (403) | modèle du 2026-11-16 **retiré** | `robots`, lien |
| `APPL` | [APPL, Père-Lachaise](https://www.appl-lachaise.net/) | 200 | aucune restriction | formulaire GET `?s=` (WordPress), essayé une fois | `aucune`, modèle `?s={nom}` |

Aussi relevés : `memoiredeshommes.sga.defense.gouv.fr` (ancien domaine de Mémoire des hommes) présente un
certificat expiré, le portail répond sur `www.memoiredeshommes.defense.gouv.fr` (lien de `liens_recherche`
corrigé ; l'entrée `MDH` du référentiel des archives garde l'ancien domaine, à revoir) ; `cimetieres-de-france.fr`
reste écarté (certificat invalide) ; `archives.paris.fr` répond (200, `robots.txt` : `/_arkotheque/` et `/tags/`
exclus) : la page « Cimetières » des Archives de Paris annonce les registres d'inhumations de 19 des 20
cimetières parisiens en ligne « pour la période 1804 à 1975 (partiellement) », recherche en deux étapes
(répertoires annuels, puis registres journaliers).

**Dans `liens_recherche`.** La clé `sepultures` n'existe que pour une personne tenue pour décédée
(`decede_vers` lisible, ou naissance d'au moins 100 ans) ; sinon `sepultures_omises` en donne le motif. Sites
retenus : thème `sepultures`, zone couvrant le lieu (département, puis France entière, puis international ;
hors de France, sites internationaux seulement), période chevauchant l'année du décès (sépultures de guerre).
Paris : registres d'inhumation des Archives de Paris en tête, pour un décès de 1804 à 1975. Les bases propres à
une confession (`JOWBR`, thème `juifs`) ne sont jamais proposées d'office : `sources_catalogue(theme="juifs")`.
Libra Memoria (avis de décès récents) n'en fait pas partie. Chaque entrée porte l'avertissement « piste :
remonter à l'acte de décès » ; le classement d'une tombe comme source est décrit dans
[gedcom-extensions.md](gedcom-extensions.md#sépultures--classer-une-tombe-un-relevé-un-registre-354).

**Registres d'inhumation et de concessions** : ce ne sont pas des sites tiers. `prochaine_source` et
`cotes_a_consulter` (faits `DEAT`, `BURI`) donnent la piste : mairie d'abord, puis archives communales déposées
(E-dépôt), série O et trace à l'enregistrement (3 Q), d'après la fiche « Retrouver un acte de concession
funéraire de 1790 à nos jours » des AD de la Côte-d'Or (2025, lue le 2026-12-07).

## Vérification

`make verifier-archives` sonde aussi chaque site tiers (HEAD, repli GET sans lecture du corps) : `OK`,
`AVERT` (site présent mais protection relevée ou anti-robots) ou `KO`. Le rapport ne modifie jamais le
référentiel ; `verifie_le` se renseigne à la main après lecture du site dans un navigateur.

Pour ajouter un site : une entrée par site, `origine` et date de relevé obligatoires, `verifie_le` vide sauf
contrôle humain, et `make test`.
