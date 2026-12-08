# Presse ancienne : Gallica et RetroNews

Note d'étude et de référence de l'issue #430 : ce que le plugin interroge pour retrouver un patronyme dans la
presse ancienne (journaux, annuaires, bulletins), lire l'article, archiver la page et la citer. Elle complète
[contexte-historique.md](contexte-historique.md) (`presse_recherche`, #288) et
[acces-machine-archives.md](acces-machine-archives.md) (limites de débit, #119).

Règles communes : aucune protection anti-robot n'est contournée (pas d'usurpation d'agent utilisateur, pas de
résolution de défi, pas de navigateur sans tête, pas de rotation d'adresse) ; chaque requête est tracée au
journal, y compris négative ou bloquée ; un texte OCR reste une « lecture OCR non vérifiée » jusqu'à relecture de
l'image ; rien n'est envoyé pour une personne vivante (garde `_garde`, [securite.md](securite.md)).

## Gallica

Un seul client : `mcp/src/genealogiste_mcp/sources/gallica.py`, derrière le client HTTP commun (limite de débit
de 1 s pour `gallica.bnf.fr`, cache, coupe-circuit anti-robot, plafond journalier, budget d'enquête).

### Outils

| Outil | Service Gallica | Ce qu'il rend |
|---|---|---|
| `gallica_recherche(texte, type_doc, titre, debut, fin, exact, nombre, depart, personne, lieu)` | SRU | Documents (ARK, titre, date, type, éditeur, manifeste IIIF) ; `pagination {depart, nombre, total, suivant}` |
| `gallica_recherche_document(ark, texte)` | ContentSearch, puis Pagination | Vues contenant le texte : `vue` (fN), `page_imprimee`, extrait OCR, URL de la vue et de l'image |
| `gallica_fascicules(ark, annee)` | Issues | Années de parution d'un périodique, ou fascicules d'une année (ARK, date, précision) |
| `gallica_pagination(ark)` | Pagination | Pour chaque vue : `page_imprimee`, type de pagination, légende ; nombre de vues, cote numérique |
| `gallica_notice(ark)` | OAIRecord ; en repli, entrepôt OAI-PMH de la BnF (`oai.bnf.fr`) | Titre, date, `numero` du fascicule, éditeur, lieu d'édition, `conservation` (institution et cote), provenance, droits, qualité de l'OCR, `ark_periodique`, `mention_source` ; `service` (`oairecord` ou `oai-pmh`) |
| `gallica_texte(ark, page)` | texteBrut | Texte OCR d'un document ou d'une vue |
| `gallica_alto(ark, page)` | RequestDigitalElement (ALTO) | Lignes OCR avec position et confiance |
| `gallica_iiif(ark, page, region, taille)` | aucune requête | URL IIIF (manifeste, image, `info.json`) |
| `presse_recherche(texte, lieu, periode, services)` | SRU, ContentSearch, Pagination | Références de presse multi-services (#288), avec `vue` et `page_imprimee` |

Tous sont de classe « collecte » (réseau, cache et journal ; `gallica_iiif` : lecture) et acceptent
`enquete=<id>` pour compter dans le budget d'une enquête. `gallica_fascicules`, `gallica_pagination` et
`gallica_notice` ne reçoivent qu'un ARK : aucun paramètre de personne, pas de garde.

### Patronyme, lieu et période en une requête

`gallica_recherche` suffit : son `texte` est déjà une expression exacte (`exact=true`), ses bornes `debut`/`fin`,
son `type_doc` et sa pagination (`nombre`, `depart`) existaient. #430 lui ajoute le paramètre `lieu` plutôt qu'un
outil dédié : un seul paramètre manquait, l'outil est déjà gardé (« vivants »), budgété et connu des commandes ;
un second outil de recherche SRU aurait doublé le catalogue sans rien apporter. L'ajout est rétrocompatible
(`lieu` vide : requête inchangée).

```
gallica_recherche(texte="Jaurès", lieu="Carmaux", type_doc="presse", debut="1892", fin="1893", nombre=20)
→ gallica adj "Jaurès" and gallica all "Carmaux" and dc.type all "fascicule"
  and gallicapublication_date>="1892" and gallicapublication_date<="1893"
```

- `texte` : patronyme en expression exacte (`gallica adj`). L'opérateur `adj` désactive les élargissements du
  moteur pour toute la requête (documentation SRU) : chercher les variantes une à une (`variantes_noms`).
- `lieu` : tous les mots (`gallica all`), dans toutes les informations du document : texte OCR, titre du
  périodique, notice. Un fascicule du *Journal de Roubaix* répond donc à `lieu="Roubaix"` même si la commune
  n'est pas dans le texte ; `titre` restreint en plus au titre (`dc.title all`).
- `lieu` passe par la garde des vivants comme `texte` (texte libre envoyé au service).
- Pagination : `nombre` borné à 50 (maximum du service), `depart` à partir de 1 ; la réponse donne
  `pagination.suivant` (valeur de `depart` pour la page suivante, `null` à la dernière).
- Le SRU agrège par défaut les fascicules d'un même périodique (`collapsing=true` côté service) : un résultat
  peut désigner un fascicule ou un titre. Parcourir un titre : `gallica_fascicules`.

### Vue et page imprimée

Gallica numérote les images d'un document (`fN`, « vue ») ; la page imprimée est la foliotation du document
original. Les deux diffèrent dès qu'il y a une couverture, un supplément ou une pagination continue sur l'année.

- `vue` : numéro d'ordre de l'image, celui de l'URL (`…/f3.item`) et du champ `ordre` de Pagination. Le champ
  historique `page` de `gallica_recherche_document` porte la même valeur et reste rendu (compatibilité).
- `page_imprimee` : champ `numero` de Pagination, tel que Gallica le rend (chiffres arabes ou romains). `null`
  quand la vue n'est pas paginée (`pagination_type` N, numéro « NP » ou vide), quand la vue est absente de la
  réponse, ou quand Pagination n'a pas répondu. Elle n'est **jamais déduite de la vue**.
- `gallica_recherche_document` appelle Pagination une fois par document, seulement s'il y a des occurrences ; sa
  réponse dit `pagination_document: {statut: lue | indisponible, motif}`. `presse_recherche` reprend la valeur
  et note un échec dans l'état du service (`services[].pagination`).
- Avant de citer : confirmer la page sur l'image (`gallica_iiif`, `piece_archiver`).

### Parcours type

1. `gallica_recherche` (patronyme, lieu, période, `type_doc="presse"`) : fascicules candidats.
2. `gallica_recherche_document(ark, patronyme)` : vue, page imprimée, extrait OCR.
3. `gallica_notice(ark)` : titre du périodique, date et numéro du fascicule, lieu d'édition, institution de
   conservation ; `ark_periodique` pour `gallica_fascicules(ark_periodique, annee)` (numéros voisins).
4. `gallica_texte` / `gallica_alto` : OCR de la vue ; `gallica_iiif` : image.
5. `ark_resoudre` puis `piece_archiver` avec l'ARK de la vue (`ark:/12148/bpt6k…/fN`) : identifiant pérenne et
   pièce archivée. Jamais une URL de recherche ou de session comme identifiant.

### Notice : ce que les réponses réelles établissent

L'analyseur de notice (`_notice_dc`, commun à OAIRecord et à l'OAI-PMH) est écrit d'après cinq réponses réelles
de l'entrepôt OAI-PMH enregistrées le 2026-12-07 (`mcp/tests/fixtures/gallica-oai/`, `MANIFESTE.json` : URL, date,
code HTTP, « réponse réelle ») : trois fascicules de périodiques, une monographie, une notice inconnue. Elles
tranchent les questions laissées ouvertes par la forme documentée :

| Question | Constat sur les réponses réelles | Dans `gallica_notice` |
|---|---|---|
| Forme de `dc:publisher` | « Garnier frères (Paris) » (monographie) ; « [s.n.] » seul, ou « [s.n.] (Paris) » (presse) ; plusieurs `dc:publisher` possibles, lieu parfois écrit « (A Niort) » | `editeur` : tel quel (« [s.n.] » = sans nom, jamais remplacé) ; `lieu_edition` : ce qui est entre parenthèses à la fin, tel quel ; `null` sans parenthèses |
| « Notice d'ensemble » dans `dc:relation` | **Absente pour la presse.** Le périodique est donné par une relation `http://gallica.bnf.fr/ark:/12148/cb…/date`, à côté de « Notice du catalogue : … ». « Notice d'ensemble » existe pour une monographie en plusieurs volumes et désigne l'ensemble des volumes | `ark_periodique` : relation `…/cb…/date` ; à défaut « Notice d'ensemble », sauf pour une monographie ; `notice_ensemble` rend l'ARK à part |
| Numéro du fascicule | Dans un `dc:description` : « 1918/03/20 (N142). », « 1922/01/01 (A2,N13)-1922/01/31. » (année 2, numéro 13), « 1811 (A1812). » (pas de numéro) ; un autre `dc:description` porte la date en clair (« 20 mars 1918 ») | `numero` : mention N entre parenthèses, telle qu'écrite ; `null` sans mention N, **jamais déduit** ; `numerotation` : la description entière |
| Institution de conservation | `dc:source` : « Bibliothèque nationale et universitaire de Strasbourg, D12107 », « CIRAD, 2016-120610 », « Médiathèque Jacques-Chirac, Troyes Champagne Métropole » (sans cote) ; « Bibliothèque nationale de France, département Littérature et art, YF-3270 » | `conservation` : `dc:source` tel quel (institution et cote) ; une bibliothèque partenaire n'est jamais remplacée par « BnF » |
| Nombre de vues | `dc:format` « Nombre total de vues :  674 » (presse) ; description matérielle pour une monographie | `nb_vues` (`null` si absent) ; `format` tel quel |
| `dc:identifier` | `http://gallica.bnf.fr/ark:/12148/…` (http) | `url` : forme `https://gallica.bnf.fr/ark:/12148/…` construite de l'ARK |
| Éléments vides | un `<dc:description/>` vide dans chaque notice de fascicule | ignoré |

Les mêmes champs sont lus dans la notice SRU par `presse_recherche` : institution (`dc:source`) et numéro
(`dc:description`) passent dans la référence et dans la citation (« n° 142 », institution).

Écart avec la forme documentée du lot précédent : le test `test_notice_fascicule_ark_du_periodique_et_champs_absents`
(données fictives, « Notice d'ensemble » pour un fascicule) reste vrai, mais ne correspond à aucune notice de
presse relevée ; les notices réelles sont testées dans `tests/test_gallica_oai.py`. La forme de la réponse
`services/OAIRecord` elle-même (enveloppe `<results>`, `nqamoyen`, `typedoc`) reste « forme documentée » : ce
service répond 403 depuis le serveur.

### Repli OAI-PMH de gallica_notice

`gallica_notice` interroge d'abord `services/OAIRecord`. S'il échoue pour une raison d'accès (blocage anti-robot,
coupe-circuit, erreur réseau, 429 ou 5xx), l'outil interroge l'**entrepôt OAI-PMH de la BnF** :

```
GET http://oai.bnf.fr/oai2/OAIHandler?verb=GetRecord&metadataPrefix=oai_dc
    &identifier=oai:bnf.fr:gallica/ark:/12148/<ark>
```

- **Ce n'est pas un contournement.** L'entrepôt « OAI-NUM » est le canal de moissonnage que la BnF publie pour
  récupérer les notices Dublin Core de ses documents numérisés
  ([documentation](https://www.bnf.fr/fr/recuperer-des-notices-descriptives-de-documents-numerises-en-dublin-core-oai-num)) ;
  c'est un autre service, sur un autre hôte, sans protection anti-robot. Le blocage de `gallica.bnf.fr` reste
  rendu tel quel pour tout le reste (recherche, pagination, texte, images) et n'est jamais retenté : après un
  blocage, le coupe-circuit répond pour `gallica.bnf.fr` sans nouvelle requête.
- **Source dite dans la réponse** : `service: "oairecord"` ou `"oai-pmh"`. En repli, `repli` donne le motif de
  l'échec d'OAIRecord et son entrée de journal ; `entrepot` l'adresse interrogée ; `date_reponse` la date de
  récupération (`responseDate`, que la Licence Ouverte des métadonnées demande de conserver) ; `date_notice` la
  date de la notice dans l'entrepôt.
- **Ce que l'OAI-PMH ne donne pas** : `nqamoyen` (`qualite_ocr`), `mode_indexation`, `ocr_indexe` et `provenance`
  sont `null` (inconnus), listés dans `champs_indisponibles`. `typedoc` vient du `setSpec`
  (`periodiques:fascicules`, `monographies`).
- **Journal** : une entrée par requête, y compris l'échec du premier service (`oairecord` : `bloque_antirobot` ou
  `erreur` ; `oai-pmh` : `positif`, `negatif` ou `erreur`). Notice inconnue de l'entrepôt (`idDoesNotExist`,
  HTTP 200) : recherche négative. Si le repli échoue aussi, la réponse est celle du premier service (statut
  `bloque_antirobot`, tâche manuelle) complétée de `repli.motif`.
- **Pas de repli** quand OAIRecord a répondu : 400, 404 (document non indexé), réponse illisible ; ni sur un
  refus du plugin (budget d'enquête, plafond journalier).
- **HTTP en clair, choix documenté.** Relevé du 2026-12-07 : `http://oai.bnf.fr/oai2/OAIHandler` répond 200 ; en
  HTTPS, aucune réponse (délai dépassé, 30 s) ; `verb=Identify` déclare `baseURL =
  http://oai.bnf.fr/oai2/OAIHandler`. Essayer HTTPS d'abord coûterait 30 s à chaque appel : le plugin interroge
  donc directement l'adresse HTTP déclarée par l'entrepôt. Ce sont des métadonnées publiques en lecture seule ;
  la requête ne porte que l'ARK du document, aucune donnée de personne ni secret. Sans chiffrement, la réponse
  n'est pas authentifiée : une notice se confirme sur la page Gallica du document avant d'être citée. Dès que
  le serveur répond en HTTPS, passer la constante `OAI_PMH` de `sources/gallica.py` en `https`.
- **Débit** : aucune limite publiée ; 2 s entre deux requêtes vers `oai.bnf.fr` ([securite.md](securite.md)),
  une requête `GetRecord` par notice, cache de 90 jours. Aucun moissonnage (`ListRecords`, `ListIdentifiers`)
  n'est fait par le plugin.

### API relevées

Documentation officielle lue le 2026-12-07 sur `api.bnf.fr` (HTTP 200).

| Service | URL | Paramètres | Réponse | Limites documentées | Documentation |
|---|---|---|---|---|---|
| Recherche SRU 1.2 | `https://gallica.bnf.fr/SRU` | `version=1.2`, `operation=searchRetrieve`, `query` (CQL) ; `startRecord` (≥ 1), `maximumRecords`, `collapsing` (`true` par défaut : agrège multivolumes et périodiques) | XML `srw:searchRetrieveResponse` : `srw:numberOfRecords`, notices Dublin Core (`oai_dc:dc`) | `maximumRecords` entre 0 et 50 (50 imposé au-delà), 15 par défaut | [API de recherche](https://api.bnf.fr/fr/api-gallica-de-recherche) |
| Catégories (affinage) | `https://gallica.bnf.fr/services/Categories` | `SRU` (requête CQL) | JSON : facettes (provenance, langue, siècle, type, date…) | 20 valeurs par critère, effectifs approchés | idem ; non utilisé par le plugin |
| Issues | `https://gallica.bnf.fr/services/Issues` | `ark` = `ark:/12148/cb…/date` (notice de titre) ; `date` = année (facultatif) | XML `<issues>` : `<year>` (sans `date`) ou `<issue ark dayOfYear>précision</issue>` | — | [API Document](https://api.bnf.fr/fr/api-document-de-gallica) |
| OAIRecord | `https://gallica.bnf.fr/services/OAIRecord` | `ark` du document | XML `<results>` : notice OAI Dublin Core, `mode_indexation`, `nqamoyen`, `provenance`, `source`, `typedoc`, `date`, `title` | 400 sans `ark`, 404 document non indexé, 500 | idem |
| Pagination | `https://gallica.bnf.fr/services/Pagination` | `ark` du document | XML `<livre>` : `<structure>` (`firstDisplayedPage`, `hasToc`, `hasContent`, `idUPN`, `nbVueImages`), `<pages><page>` (`numero`, `ordre`, `pagination_type` N / A / R, `legend`) | 500 en cas d'erreur | idem |
| ContentSearch | `https://gallica.bnf.fr/services/ContentSearch` | `ark`, `query` ; `page` (ordre, pour la position du mot), `startResult` | XML `<results countResults>` : `<item>` (`p_id` = `PAG_<vue>`, `content` = extrait HTML) | 10 éléments par réponse ; recherche plein texte si `nqamoyen` ≥ 50 | idem |
| Toc | `https://gallica.bnf.fr/services/Toc` | `ark` | HTML (numérisations anciennes) ou XML TEI | seulement si `hasToc=true` | idem ; non utilisé par le plugin |
| Texte brut | `https://gallica.bnf.fr/ark:/12148/<ark>[/fN].texteBrut` | — | HTML du texte OCR | — | idem |
| ALTO | `https://gallica.bnf.fr/RequestDigitalElement` | `O` (ark), `E=ALTO`, `Deb` (vue) | XML ALTO (mots, positions, confiance) | — | idem |
| Vignettes | `https://gallica.bnf.fr/ark:/12148/<ark>[/fN].thumbnail`, `.lowres`, `.medres`, `.highres` | — | image | 128 × 192 à 1024 × 1536 px | idem ; le plugin passe par IIIF |
| IIIF Image | `https://gallica.bnf.fr/iiif/ark:/12148/<ark>/fN/<région>/<taille>/<rotation>/native.jpg`, `…/fN/info.json` | syntaxe IIIF Image | image, JSON | — (version 2 de l'API) | [API IIIF](https://api.bnf.fr/fr/api-iiif-de-recuperation-des-images-de-gallica) |
| IIIF Presentation | `https://gallica.bnf.fr/iiif/ark:/12148/<ark>/manifest.json` | — | manifeste JSON | — | idem |
| OAI-PMH (OAI-NUM) | `http://oai.bnf.fr/oai2/OAIHandler` (HTTP en clair : pas de réponse en HTTPS) | verbes OAI-PMH ; `GetRecord` : `metadataPrefix` (`oai_dc`, `didl`, `tel_ap`), `identifier` = `oai:bnf.fr:gallica/ark:/12148/<ark>` | XML `<OAI-PMH>` : `responseDate`, `<record>` (`header` : `datestamp`, `setSpec` ; `metadata` : `oai_dc:dc`), ou `<error code="idDoesNotExist">` (HTTP 200) | aucune limite publiée ; `ListIdentifiers` : 100 identifiants par page (`resumptionToken`) | [OAI-NUM](https://www.bnf.fr/fr/recuperer-des-notices-descriptives-de-documents-numerises-en-dublin-core-oai-num) ; repli de `gallica_notice` (`GetRecord` seulement) |

Index CQL utiles : `gallica` (toutes les informations : notice, texte, table), `text` (texte OCR seul),
`dc.title`, `dc.creator`, `dc.publisher`, `dc.type` (`monographie`, `carte`, `image`, `fascicule`, `manuscrit`,
`partition`, `sonore`, `objet`, `vidéo`), `dc.date`, `dc.source`, `provenance`, `access` (`fayes` libre,
`fano` sous conditions), `ocrquality`. Opérateurs : `all` (tous les mots), `any` (l'un des mots), `adj`
(expression exacte, sans élargissement), `prox/unit=word/distance=N` (proximité, sur `text`) ; `<`, `<=`, `>`,
`>=` sur les dates ; `and`, `or`, `not`. Tri : `sortby dc.date/sort.ascending` (ou `descending`),
`dc.title/sort.ascending`, `ocr.quality/sort.descending`, `indexationdate/sort.descending`. Aucune limite de
débit chiffrée n'est publiée : le plugin garde 1 s entre deux requêtes (provenance « historique »).

Écart à lever à la capture réelle : le client borne les dates avec l'index `gallicapublication_date`, en place depuis
l'origine du client et cité par l'issue #430 ; la documentation de l'API ne cite que `dc.date` pour les
comparaisons de dates. La requête du manifeste (`sru-patronyme-lieu-periode.xml`) tranche : si le service la
refuse, passer à `dc.date`.

### Accessibilité depuis le serveur (relevé du 2026-12-07)

Relevé du 2026-12-07 à 08:18 UTC depuis le VPS (OVH, IPv4), une requête GET par point d'accès, 1,5 s entre deux
requêtes, agent utilisateur du projet, sans cookie ni clé.

| Point d'accès | HTTP | Délai | Constat |
|---|---|---|---|
| `gallica.bnf.fr/robots.txt` | 403 | 0,11 s | Cloudflare, page « Attention Required » |
| `gallica.bnf.fr/SRU` | 403 | 0,10 s | idem (IPv6 : 403 aussi) |
| `gallica.bnf.fr/services/Issues` | 403 | 0,10 s | idem |
| `gallica.bnf.fr/services/Pagination` | 403 | 0,08 s | idem |
| `gallica.bnf.fr/services/OAIRecord` | 403 | 0,07 s | idem |
| `gallica.bnf.fr/services/ContentSearch` | 403 | 0,06 s | idem |
| `gallica.bnf.fr/services/Toc` | 403 | 0,08 s | idem |
| `gallica.bnf.fr/ark:/12148/….texteBrut` | 403 | 0,20 s | idem |
| `gallica.bnf.fr/RequestDigitalElement` (ALTO) | 403 | 0,06 s | idem |
| `gallica.bnf.fr/iiif/…/manifest.json` | 403 | 0,06 s | idem |
| `gallica.bnf.fr/iiif/…/fN/info.json` | 403 | 0,06 s | idem |
| `https://oai.bnf.fr/oai2/OAIHandler?verb=Identify` (HTTPS) | — | 20 s | aucune réponse (délai dépassé) ; en HTTP : 200, voir ci-dessous |
| `catalogue.bnf.fr/api/SRU` | 200 | 0,21 s | XML (catalogue général, déjà utilisé par `contexte_bibliographie`) |
| `api.bnf.fr` (documentation) | 200 | 0,55 s | HTML |

Tout `gallica.bnf.fr` est refusé à l'adresse du serveur, `robots.txt` compris : c'est un blocage de l'adresse
(page « Sorry, you have been blocked », `server: cloudflare`), pas un défi à résoudre, et il ne dépend ni du
service ni de l'agent utilisateur. Constats antérieurs identiques : 2026-11-17 (manifeste IIIF), 2026-11-21 et
2026-11-23 (SRU).

### Accessibilité depuis le poste du mainteneur (relevé du 2026-12-08)

Relevé du 2026-12-08 entre 07:26 et 07:27 UTC depuis le poste de travail du mainteneur : une requête GET `curl` par
point d'accès, sans en-tête modifié (agent utilisateur par défaut de `curl`), sans cookie ni identifiant, 2 s entre
deux requêtes, aucune relance. Adresse non consignée. `robots.txt` de Gallica : 403 (page Cloudflare), donc illisible ;
aucune requête supplémentaire n'a été faite pour en contourner le refus.

| Point d'accès | HTTP | `cf-mitigated` | Content-Type | Constat |
|---|---|---|---|---|
| `gallica.bnf.fr/robots.txt` | 403 | absent | `text/html; charset=UTF-8` | Cloudflare, « Sorry, you have been blocked » |
| `gallica.bnf.fr/SRU` | 403 | absent | `text/html; charset=UTF-8` | idem |
| `gallica.bnf.fr/services/Issues` | 403 | absent | `text/html; charset=UTF-8` | idem |
| `gallica.bnf.fr/services/Pagination` | 403 | absent | `text/html; charset=UTF-8` | idem |
| `gallica.bnf.fr/services/OAIRecord` | 403 | absent | `text/html; charset=UTF-8` | idem |
| `gallica.bnf.fr/services/ContentSearch` | 403 | absent | `text/html; charset=UTF-8` | idem |
| `gallica.bnf.fr/services/Toc` | 403 | absent | `text/html; charset=UTF-8` | idem |
| `gallica.bnf.fr/ark:/12148/….texteBrut` | 403 | absent | `text/html; charset=UTF-8` | idem |
| `gallica.bnf.fr/RequestDigitalElement` (ALTO) | 403 | absent | `text/html; charset=UTF-8` | idem |
| `gallica.bnf.fr/iiif/…/fN/info.json` | 403 | absent | `text/html; charset=UTF-8` | idem |
| `http://oai.bnf.fr/oai2/OAIHandler?verb=Identify` (HTTP) | 200 | absent | `text/xml;charset=UTF-8` | 2,6 s |
| `https://oai.bnf.fr/oai2/OAIHandler?verb=Identify` (HTTPS) | — | — | — | connexion réinitialisée (curl 35) en 1,8 s ; le 2026-12-07 depuis le serveur : délai dépassé |
| `api.bnf.fr/fr/api-gallica-de-recherche` | — | — | — | délai dépassé (30 s), une seule tentative ; HTTP 200 le 2026-12-07 depuis le serveur |

`make capture-gallica` : code de sortie 2, « BLOQUE issues-annees.xml : HTTP 403 (Cloudflare) », première URL, capture
arrêtée sans écriture de réponse. Le blocage de `gallica.bnf.fr` est donc **le même depuis ce poste que depuis le
VPS** : l'adresse de sortie de ce poste est filtrée par Cloudflare (le relevé ne dit pas si elle est résidentielle ;
aucun mandataire ni changement de réseau n'a été tenté). La capture reste à faire depuis une connexion qui n'est pas
bloquée.

Entrepôt OAI-PMH, relevé du 2026-12-07 à 21:00 UTC depuis le même serveur : six requêtes GET en lecture seule,
3 s entre deux requêtes, agent utilisateur `Genealogiste/<version> (+https://github.com/Hiobi/Genealogiste)`,
sans cookie ni clé.

| Point d'accès | HTTP | Délai | Constat |
|---|---|---|---|
| `http://oai.bnf.fr/oai2/OAIHandler?verb=GetRecord&metadataPrefix=oai_dc&identifier=…` (quatre notices) | 200 | 0,03 s | XML `text/xml;charset=UTF-8`, `Server: Apache`, notice Dublin Core |
| idem, identifiant inexistant | 200 | 0,03 s | `<error code="idDoesNotExist">` |
| `http://oai.bnf.fr/oai2/OAIHandler?verb=ListIdentifiers&set=gallica:typedoc:periodiques:fascicules&from=2026-11-01` | 200 | 27 s | 100 identifiants, `resumptionToken` (liste complète : 1 028 614) ; verbe lent, non utilisé par le plugin |
| `https://oai.bnf.fr/oai2/OAIHandler` (HTTPS) | — | 30 s | aucune réponse (délai dépassé), constat du même jour |

L'entrepôt OAI-PMH est donc le seul point d'accès aux notices de Gallica joignable depuis le serveur : il sert
de repli à `gallica_notice` (ci-dessus). Recherche, pagination, texte et images restent bloqués.

Conséquences dans le plugin, sans contournement :

- chaque outil rend le blocage au statut structuré de #150 : `statut: bloque_antirobot`, `protection`,
  `date_detection`, `tache_manuelle`, `consigne`, `suite` (`relancer: false`, `navigateur_serveur: false`) ; le
  coupe-circuit répond ensuite à la place du service, sans nouvelle requête ;
- la suite est manuelle : l'utilisateur ouvre le lien depuis son poste, puis `source_collee`, `piece_archiver`
  ou `media_enregistrer` reprennent son relevé ou son fichier ;
- le plugin installé sur le poste de l'utilisateur (connexion résidentielle) n'est pas concerné par ce blocage
  d'adresse d'hébergeur, mais reste soumis aux mêmes règles.

### Réponses de test : forme documentée, puis capture réelle

Les analyseurs de SRU, Issues, Pagination, OAIRecord et ContentSearch sont testés sur
`mcp/tests/fixtures/gallica/`. Tant que Gallica refuse l'adresse du poste de développement, chaque fichier
reprend un exemple de la documentation officielle et le `MANIFESTE.json` le dit, réponse par réponse :
`origine: « forme documentée, non rejouée »`, lien vers la documentation, description de l'exemple, dernière
tentative (date, statut, motif). Les vues paginées, que la documentation ne montre pas, sont testées sur des
réponses fictives au format documenté, écrites dans les tests.

```bash
make capture-gallica                      # 6 requêtes GET espacées de 2 s, depuis une connexion non bloquée
make capture-gallica OPTIONS=--lister     # affiche les URL, n'interroge rien
make capture-gallica FICHIER=issues-1937.xml
```

`scripts/capturer_gallica.py` rejoue les URL du manifeste : lecture seule, une tentative par URL, au moins 1 s
entre deux requêtes, agent utilisateur du projet. Une réponse 200 dont la racine XML est celle attendue remplace
le fichier, et le manifeste passe à `origine: « capture réelle »` avec la date, le statut, le type et
l'empreinte. Un 403, un 429 ou une page anti-robot arrête la capture : rien n'est écrit, la tentative est
consignée. Relancer ensuite `make test` : un test qui échoue signale un écart entre la documentation et le
service, à corriger dans l'analyseur.

**État au 2026-12-08** : 0 réponse sur 6 est réelle. Une tentative depuis le poste du mainteneur s'est arrêtée au
premier 403 (voir le relevé ci-dessus) ; le manifeste garde `origine: « forme documentée, non rejouée »` pour
chaque fichier et ne note que la dernière tentative. Aucun analyseur n'a été modifié.

Le blocage touche aussi la connexion résidentielle du mainteneur, dès `robots.txt` : il semble viser les clients
non navigateurs plutôt qu'une adresse. Changer de réseau n'y fait rien et ne doit pas être tenté pour le
contourner. Deux voies restent ouvertes :

1. **Demande d'accès à la BnF** (contact d'api.bnf.fr) : savoir si les API Gallica restent ouvertes à un client
   automatisé identifié, et à quelles conditions.
2. **Import manuel** (`--depuis`), au choix du mainteneur après lecture des conditions d'utilisation de Gallica :
   il ouvre lui-même chaque URL de `--lister` dans son navigateur et enregistre le XML affiché sous le nom du
   manifeste, dans un dossier à lui. Le script ne fait alors aucune requête : il refuse une page HTML ou
   anti-robot et une racine XML inattendue, copie le reste et marque `origine: « capture manuelle »` (statut
   200, date, empreinte). Les fichiers absents sont ignorés ; un import vide renvoie le code 2.

```bash
make capture-gallica OPTIONS="--depuis ~/gallica-enregistre"
```

Le fichier enregistré doit être la réponse XML brute (« Enregistrer sous », type « page complète » exclu) ; ne
pas y laisser de cookie, de jeton ni de donnée personnelle.

Reste après la capture : lever l'exception `GALLICA` de `tests/test_contexte_reponses.py` (« aucun analyseur
sans réponse réelle enregistrée ») et mettre à jour le référentiel de contexte.

Les réponses **réelles** de l'entrepôt OAI-PMH sont à part, dans `mcp/tests/fixtures/gallica-oai/` (cinq
`GetRecord` du 2026-12-07, corps non modifiés ; `MANIFESTE.json` : URL, date, code HTTP, type, empreinte,
« réponse réelle »), testées par `tests/test_gallica_oai.py`. Elles ne sont ni dans `fixtures/gallica/`, que
`make capture-gallica` rejoue sur `gallica.bnf.fr`, ni dans `fixtures/contexte/reponses/GALLICA/` : l'exception
ci-dessus porte sur le SRU et ContentSearch, qui n'ont toujours aucune réponse réelle.

`Toc` (table des matières) n'est pas implémenté : bloqué comme le reste de `gallica.bnf.fr`, et peu utile à
la recherche d'un patronyme dans un fascicule de presse.

### Conditions d'utilisation

Page de référence : [conditions d'utilisation des contenus de Gallica](https://gallica.bnf.fr/edit/und/conditions-dutilisation-des-contenus-de-gallica).
Elle répond 403 depuis le serveur (relevé ci-dessus) et n'a pas pu être relue le 2026-12-07 : ce qui suit reprend
l'issue #430 et [acces-machine-archives.md](acces-machine-archives.md), à confirmer en lisant la page depuis un
navigateur.

- Réutilisation non commerciale des documents du domaine public : libre, avec mention de la source. Le plugin
  rend cette mention avec chaque notice (`mention_source` : « Source gallica.bnf.fr / BnF »).
- Réutilisation commerciale : soumise à licence.
- Documents encore protégés par le droit d'auteur, ou provenant de bibliothèques partenaires : conditions
  propres, accès parfois restreint. `gallica_notice` rend `droits` (`dc:rights`), `provenance` et `conservation`
  (`dc:source`) : les lire avant toute publication.
- Métadonnées : Licence Ouverte (depuis le 2014-01-01, d'après `acces-machine-archives.md`).
- Le plugin cite et archive pour un usage personnel de recherche. Une publication (récit, billet) rappelle ces
  conditions et la mention de source ; la presse nomme des personnes, parfois encore vivantes (règle
  « vivants », skill `droit-communicabilite`).

## RetroNews

RetroNews (BnF / RetroNews) est un service commercial sur abonnement, sans API publique connue (bilan de #288).
**Le plugin ne lui adresse aucune requête** : ni page, ni API, ni métadonnées. Il reste en lien seulement dans
`presse_recherche` (recherche avancée pré-remplie, ouverte par l'utilisateur dans son navigateur), complété par
l'import manuel `presse_importer` : l'utilisateur colle l'adresse de la page qu'il a lue et ce qu'il y a relevé.
La citation produite (sept éléments, ISO 690 et *Evidence Explained*, `[Non renseigné : …]` pour ce qui manque,
mention `Source gallica.bnf.fr / BnF` pour Gallica) est décrite dans
[contexte-historique.md, « Citation normée »](contexte-historique.md#citation-normée-citationciter) ; le registre
des références consultées et son exception d'import manuel dans
[« Registre des références consultées »](contexte-historique.md#registre-des-références-consultées-registreregistrereferences).

### presse_importer

`presse_importer(url, titre_journal="", date="", page="", titre_article="", extrait="", institution="",
personne="", vue=0, numero="")` (classe **écriture** : aucune requête, mais l'outil **demande l'accord de
l'utilisateur à chaque appel** : en confirmant, l'utilisateur atteste avoir consulté la page et voit les paramètres
inscrits ; refusé avec `GENEALOGISTE_ECRITURE=interdite` et en campagne sans surveillance) importe une page de presse **que l'utilisateur a lue lui-même** : il colle
l'adresse et ce qu'il a relevé. Code : `contexte/import_presse.py`, qui ne reçoit aucun client HTTP.

- **Aucune requête réseau**, vers aucun hôte : ni la page, ni ses métadonnées, ni une API. L'adresse est analysée
  comme une chaîne de caractères (`analyse_url`). Vérifié par les tests sous un routeur `respx` sans route.
- **RetroNews** : la forme des adresses de pages de journaux **n'a pas été relevée sur le site** (aucune requête,
  voir « Contraintes juridiques » ci-dessous). L'analyse est donc tolérante et ne reprend que ce que l'adresse écrit en
  clair : une date dans un segment du chemin (`11-mars-1906`, `1906-03-11`) devient `date`, signalée dans
  `champs_deduits_url` et `a_verifier`. Le segment qui suit `journal` est rendu comme indice
  (`indices.libelle_adresse` : libellé d'adresse sans accents ni majuscules, **pas** un titre) ; les segments
  numériques sont rendus tels quels (`indices.segments_numeriques`), sans interprétation : identifiant, page ou
  vue, rien n'est établi. Paramètres et ancre de l'adresse (termes cherchés, navigation) sont retirés de
  l'identifiant cité. Une adresse de recherche (`/search`) ou la page d'accueil est refusée.
- **Gallica** : ARK du fascicule (identifiant) et vue `fN` lus dans l'adresse par `ark.parse`, hors réseau ; une
  adresse sans ARK (recherche, session) est refusée. **Autre site** : ARK s'il y en a un, sinon l'URL.
- **Complément libre** : `titre_journal`, `date` (`1906-03-11`, `11 mars 1906`, `11/03/1906` ou `1906` ; elle
  prime sur l'adresse), `page` (page imprimée), `titre_article`, `extrait`, `institution`, `numero`, `vue`. Ce que
  l'utilisateur ne donne pas reste `[Non renseigné : …]` dans la citation.
- **Résultat** : `reference` (`Reference`, `nature: primaire`, `type_document: presse`, `lu: oui` avec un
  extrait, `requete` = marque d'import manuel), `citations` (`iso690` et `evidence_explained`), `au_registre`,
  `journal` (source `retronews`, `gallica` ou l'hôte ; opération `import_presse` ; statut `manuel`, comme
  `source_collee` ; extrait en résumé ; `personne` si donnée), `requetes_emises: 0`, `conditions` du service et,
  avec un extrait, `mention: « transcription utilisateur, non vérifiée »`.
- **Renvoi vers Gallica** (`renvoi_gallica`, hors Gallica) : le fascicule peut exister sur Gallica, source
  conservée librement consultable ; rien n'est affirmé ni vérifié. Lien construit localement : recherche des
  fascicules du titre pour l'année (`dc.title`, `dc.type all "fascicule"`, `gallicapublication_date`, index de
  l'API SRU ; forme non vérifiée par une requête) quand le titre et l'année sont connus, sinon page d'accueil et
  ce qu'il faut saisir. Si le fascicule y est, réimporter son adresse `…/ark:/12148/…/fN` : la citation portera
  l'ARK.
- **Capture** : l'image que l'utilisateur a faite lui-même s'enregistre avec `media_enregistrer` (fichier local,
  accord demandé) ; une vue Gallica s'archive avec `piece_archiver`.
- **Vivants** : rien ne part vers l'extérieur, donc pas de garde réseau (`GARDE_VIVANTS` concerne les outils
  réseau). Un fascicule sans date ou de moins de 100 ans rend `avertissement_vivants` : l'article peut nommer des
  personnes vivantes (`arbre_vivant`, `communicabilite`, skill `droit-communicabilite`) avant toute publication.

### Contraintes juridiques

Relevé du 2026-12-07 ; rien n'est conclu au-delà des textes cités.

- **RetroNews, API** : pas d'API publique connue (bilan de #288). L'existence d'un programme partenaire ou
  de recherche (BnF Partenariats) n'a pas été examinée ici, faute de pouvoir lire le site : à demander à
  l'éditeur. Le service reste en lien seulement, complété par l'import manuel.
- **RetroNews, `robots.txt`** (`https://www.retronews.fr/robots.txt`, 2026-12-07) : pour tous les robots,
  `Disallow` sur `/embed-journal/`, `/user/`, `/api/`, `/search?` et `/node/` ; pour les robots d'IA (ClaudeBot,
  anthropic-ai, ChatGPT-User, GPTBot, CCBot, PerplexityBot…), `Disallow: /`, le site entier. **Le plugin n'émet
  donc aucune requête vers `retronews.fr`** : ni page, ni API, ni métadonnées. Le lien de recherche pré-rempli est
  ouvert par l'utilisateur dans son navigateur.
- **RetroNews, CGU et CGV** : service commercial sur abonnement (BnF / RetroNews). Les conditions n'ont pas été
  lues par le plugin (aucune requête) : **à consulter par l'utilisateur sur le site** avant toute réutilisation
  ou redistribution d'un texte ou d'une image, en particulier d'un contenu réservé aux abonnés ou enrichi par
  RetroNews. Aucune extraction automatisée, aucune réutilisation d'identifiants ou de session de l'utilisateur.
- **Gallica** ([conditions d'utilisation des contenus](https://gallica.bnf.fr/edit/und/conditions-dutilisation-des-contenus-de-gallica)) :
  réutilisation non commerciale libre et gratuite avec la mention de source `Source gallica.bnf.fr / BnF` (portée
  par la citation) ; réutilisation commerciale soumise à licence ; documents encore protégés par le droit
  d'auteur exclus ou en accès restreint. Le plugin cite et archive pour un usage personnel de recherche ; une
  publication (récit, billet) doit garder la mention et respecter ces conditions.
- **Fouille de textes et de données** (Code de la propriété intellectuelle, art. L122-5-3) : **point ouvert**.
  Ni l'applicabilité de l'exception à cet usage, ni l'existence d'une réserve (opt-out) exprimée par chaque
  service n'ont été établies sur texte ; le `robots.txt` de RetroNews est relevé ci-dessus sans être qualifié
  juridiquement. Rien n'est conclu, et le plugin ne s'appuie pas sur cette exception.
- **Données personnelles** : la presse nomme des personnes ; un article récent peut concerner des vivants (règle
  « vivants », `communicabilite`, skill `droit-communicabilite`).
- **Aucun contournement** : pas d'imitation de navigateur, pas de résolution de défi, pas de contournement d'une
  mesure technique de protection (#150).
