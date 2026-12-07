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
| `gallica_notice(ark)` | OAIRecord | Titre, date, éditeur, lieu d'édition, fonds de conservation, provenance, droits, qualité de l'OCR, `ark_periodique`, `mention_source` |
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
3. `gallica_notice(ark)` : titre du périodique, date du fascicule, lieu d'édition, fonds de conservation ;
   `ark_periodique` pour `gallica_fascicules(ark_periodique, annee)` (numéros voisins).
4. `gallica_texte` / `gallica_alto` : OCR de la vue ; `gallica_iiif` : image.
5. `ark_resoudre` puis `piece_archiver` avec l'ARK de la vue (`ark:/12148/bpt6k…/fN`) : identifiant pérenne et
   pièce archivée. Jamais une URL de recherche ou de session comme identifiant.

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
| OAI-PMH (OAI-NUM) | `https://oai.bnf.fr/oai2/OAIHandler` | verbes OAI-PMH | notices Dublin Core | — | [OAI-NUM](https://www.bnf.fr/fr/recuperer-des-notices-descriptives-de-documents-numerises-en-dublin-core-oai-num) ; non utilisé par le plugin |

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
| `oai.bnf.fr/oai2/OAIHandler?verb=Identify` | — | 20 s | aucune réponse (délai dépassé) |
| `catalogue.bnf.fr/api/SRU` | 200 | 0,21 s | XML (catalogue général, déjà utilisé par `contexte_bibliographie`) |
| `api.bnf.fr` (documentation) | 200 | 0,55 s | HTML |

Tout `gallica.bnf.fr` est refusé à l'adresse du serveur, `robots.txt` compris : c'est un blocage de l'adresse
(page « Sorry, you have been blocked », `server: cloudflare`), pas un défi à résoudre, et il ne dépend ni du
service ni de l'agent utilisateur. Constats antérieurs identiques : 2026-11-17 (manifeste IIIF), 2026-11-21 et
2026-11-23 (SRU). Le relevé depuis un poste résidentiel reste à faire (`make capture-gallica`, ci-dessous).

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

Reste après la capture : lever l'exception `GALLICA` de `tests/test_contexte_reponses.py` (« aucun analyseur
sans réponse réelle enregistrée ») et mettre à jour le référentiel de contexte.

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

(lot B)
