# Archives belges : Archives de l'État et AGATHA

État au 2 décembre 2026 (#420, #422) : **recherche de registres prise en charge, vues listées, images
téléchargées une à une sur accord**. Pour un lieu belge, `archives_service`, `communicabilite`, `liens_recherche`,
`cotes_a_consulter` et `prochaine_source` répondent avec les Archives de l'État et les délais belges ;
`archives_registres(service="AGATHA", …)` interroge le moteur Sources généalogiques sans compte ;
`archives_naviguer` liste les vues d'un registre (manifeste IIIF public) ; `agatha_image` télécharge une vue dans
une session ouverte par `agatha_connexion`, au plus 100 images par jour, avec l'accord de l'utilisateur à chaque
appel : voir [Images](#images--téléchargement-encadré). **L'accord des Archives de l'État pour cet accès machine
n'est pas encore obtenu** ([Ce qui reste](#ce-qui-reste)). Les autres pays gardent le renvoi générique (#283).

Sources lues le 2 décembre 2026 : [AGATHA](https://agatha.arch.be/), [aide](https://agatha.arch.be/fr/help/),
[« par où commencer ? »](https://agatha.arch.be/fr/help/beginning/),
[salles de lecture](https://www.arch.be/index.php?l=fr&m=en-pratique&r=nos-salles-de-lecture),
[page généalogiste](https://www.arch.be/index.php?l=fr&m=genealogiste) (mise à jour 2023, partiellement obsolète).

## Organisation

Les **Archives de l'État** (AE, *Rijksarchief*, *Staatsarchiv*) sont un établissement scientifique fédéral :
plus de 385 km d'archives réparties dans **20 dépôts**, chacun avec sa salle de lecture. Siège : **Archives
générales du Royaume** (AGR), rue de Ruysbroeck 2, Bruxelles.

| Région | Dépôts |
|---|---|
| Bruxelles (6) | Archives générales du Royaume ; Archives de l'État à Bruxelles ; AGR 2 (dépôt Joseph Cuvelier) ; Archives du Palais royal ; CegeSoma ; Service Archives des Victimes de la Guerre |
| Wallonie (7) | Arlon ; Eupen ; Liège ; Louvain-la-Neuve ; Mons ; Namur ; Tournai |
| Flandre (7) | Anvers ; Beveren ; Bruges ; Courtrai ; Gand ; Hasselt ; Louvain |

Réservation de place en salle au moins deux jours ouvrables à l'avance, sauf aux AGR. Le ressort exact de
chaque dépôt (provinces, arrondissements judiciaires) n'est pas encore relevé.

Hors AE (non vérifié, à relever séparément) : archives communales et municipales (ex. FelixArchief à Anvers,
archives de la Ville de Bruxelles), qui conservent l'exemplaire communal de l'état civil et les registres de
population.

## Fonds utiles au généalogiste

| Fonds | Période | En ligne | Remarque |
|---|---|---|---|
| Registres paroissiaux | jusqu'à 1796 | oui, plus de 28 000 registres | quasi tous numérisés, y compris ceux conservés hors AE |
| État civil | 1796 à 1920 en ligne | oui, plus de 36 000 registres | double exemplaire : commune et tribunal de première instance ; les AE numérisent l'exemplaire du tribunal. Annexes de mariage non numérisées |
| Tables décennales et index annuels | dès 1796 | oui | rattachés aux registres d'état civil |
| Registres de population | dès 1846 | partiel | publics après 120 ans |
| Recensements, milice, déclarations de succession, notariat, inventaires après décès, bourgeoisie | variable | partiel, via inventaires et analyses | sources de complément de l'état civil |

**Communicabilité de l'état civil** (aide AGATHA) : décès après 50 ans, mariages après 75 ans, naissances après
100 ans. Ces délais diffèrent du droit français : la règle `communicabilite` actuelle ne doit pas s'appliquer à
un lieu belge.

## AGATHA

AGATHA (*Archival, Genealogical, Analytical, Thematical, Historical, Academical*) remplace l'ancien moteur
`search.arch.be`, désormais redirigé : les anciens liens ne fonctionnent plus, les anciens comptes restent
valables. `genealogie.arch.be` redirige aussi vers AGATHA. Quatre moteurs :

| Moteur | URL | Contenu | Compte |
|---|---|---|---|
| Sources généalogiques | `/fr/search/genealogie/` | registres paroissiaux et état civil, recherche **par commune, paroisse, type d'acte et période**, sans nom | obligatoire pour voir les images (règle du site, appliquée par son interface : voir [Images](#images--téléchargement-encadré)) |
| Analyses d'actes | `/fr/search/analyses/` | plus de 13 millions d'actes, 42 millions de noms indexés (notaires, milice, étrangers, permis de bâtir…), **recherche nominative** ; jokers `*` et `?` | recherche libre |
| Inventaires d'archives | `/fr/search/ead/` | descriptions plein texte, export PDF ou EAD-XML, articles partiellement numérisés | obligatoire pour les images |
| Producteurs d'archives | — | en développement | — |

Langues : `/fr/`, `/nl/`, `/en/`, `/de/`. Mises à jour : sources généalogiques trimestrielles, inventaires
mensuelles. Les fiches ont des URL permanentes.

### API publique : aucune

Aucune API, aucun point OAI-PMH, aucun service IIIF ni licence de données ouvertes n'est documenté
(aide AGATHA, pages « Ressources en ligne » et « Archives en ligne » d'arch.be, recherche web du 2 décembre
2026). Sondes directes : `agatha.arch.be/api/`, `/iiif/`, `/oai` redirigent vers une page 404 ; `iiif.arch.be`
et `api.arch.be` ne répondent pas ; `dataverse.arch.be` redirige vers SODHA (données de recherche, pas les
registres). Seule exportation documentée : inventaires en PDF ou EAD-XML, fiche par fiche. L'adaptateur de
recherche repose donc sur les points d'accès internes ci-dessous, susceptibles de changer sans préavis : toute
réponse inattendue est une erreur explicite (« relevé à refaire »), jamais un résultat vide. Les manifestes et le
service d'images IIIF de la visionneuse existent (relevés ci-dessous) mais ne sont pas documentés : un accès
machine officiel reste à demander aux AE.

### Points d'accès relevés et qualifiés (2 décembre 2026)

Relevés dans le code des pages, non garantis par l'institution ; aucun n'est documenté comme API. Qualifications
réelles du 2 décembre 2026, avec le `User-Agent` du plugin, sur la commune de Tournai : recherche sans compte
(onze requêtes, `genealogiste-mcp/0.33.0`) ; connexion, fiche, manifeste et image avec un compte réel
(`genealogiste-mcp/0.34.0`, registre des naissances 1846-1850, `BOOKPART_ID` 213893, #422), puis l'adaptateur
lui-même (six requêtes : connexion, fiche et sa redirection, manifeste, `info.json`, une image de 200 px,
supprimée ensuite).

| Usage | Requête | Constat réel |
|---|---|---|
| Page du moteur | `GET /fr/search/genealogie/` | HTTP 200 ; pose le cookie de session `PHPSESSID` ; formulaires `PR_FORM` (bornes 1500 à 1796) et `CS_FORM` (1796 à 1949) |
| Autocomplétion des communes | `POST /fr/search/genealogie/ajax.php` `method=getMunicipalities&term=Tournai&type=CS` (`CS` état civil, `PR` paroissiaux) | HTTP 200, JSON servi en `text/html` : `[{label, value, CURRENT_NAME, PLACEPOINT_ID, PARISHES_ID}]` ; communes d'avant la fusion de 1977, « Barry (Tournai) » ; `PARISHES_ID` = -1 : commune sans paroisse (désactivée dans l'onglet paroissial) |
| Paroisses d'une commune | `POST …/ajax.php` `method=getParishFromMunicipality&PLACEPOINT_ID=1817` | HTTP 200 : `[{PARISH_ID, PLACE_NAME}]` (12 paroisses pour Tournai) |
| Recherche | `POST /fr/search/genealogie/results/` : `PLACE_CS`, `PLACEPOINT_ID_CS`, `CURRENT_NAME_CS`, `WHICH_TAB=CS`, `TYPEACTES_CS[]` (1 naissances, 2 mariages, 3 décès) et/ou `TYPEINDEX_CS[]` (index), `CHOOSE_DATE_PERIODE` (0 en, 1 entre, 2 avant, 3 après), `exactYear`, `SHOW_PERIODE` ; onglet paroissial : suffixe `_PR` et `PARISH_ID[]` | HTTP 200 (page HTML) : la recherche est inscrite dans la session |
| Résultats | `POST …/ajax.php` `method=getResults`, `SORT_ON[]=SORT_SHOW_ORDER`, `SORT_ON[]=SORT_START_YEAR`, `ORDER[]=asc` (deux fois), `ZINDEX[]=3`, `ZINDEX[]=4`, `pageNumber`, `pageSize` (10, 25 ou 50) | HTTP 200 : `{response: {docs: [{BOOKPART_ID, DESCRIPTION, START_YEAR, END_YEAR, OLD_MUNICIPALITIES, FULL_PARISH_NAME, ISINDEX, AVAILABLE, NOTES…}], numFound}, countTypes}`. Sans `pageNumber` ni `pageSize` : HTTP 500. Tournai, naissances, 1850 : 1 registre (1846-1850) ; index 1843-1852 : 5 (« Index annuel… », « Index décennal… ») ; baptêmes 1700-1710, 12 paroisses : 10 résultats, page 2 vide |
| Fiche d'un registre | `GET /fr/search/genealogie/{BOOKPART_ID}` | HTTP 302 vers `/fr/data/images/{dépôt}/{numérisation}/0_0005` : page « Mirador Viewer » (HTTP 200, iframe `https://agatha.arch.be/viewer`) ; sans session elle affiche « Veuillez vous connecter afin de visualiser les images » ; avec ou sans session elle nomme le manifeste (`manifest_path`) |
| Manifeste | `GET https://agatha.arch.be/fr//data/json/{dépôt}/…/{numérisation}.json` | HTTP 200 **sans session** : IIIF Presentation 2, 1102 canvas pour le registre 213893, `attribution: AGR Copyright`, libellés « p. N », sans titre ; une image par canvas, service Image API 2 `level2` (IIPImage) sur `i3f.arch.be` |
| Image | `GET https://i3f.arch.be/iiif/…/{numérisation}_0_NNNN.jp2/{région}/{taille}/0/{default,gray}.jpg`, `…/info.json` | **403 sans en-tête `Referer`**, avec ou sans session ; **200 avec `Referer: https://agatha.arch.be/viewer`**, avec ou sans session (3596 × 2524 px pour la vue 5). Le service d'images ne vérifie donc ni le compte ni le nombre de téléchargements |
| Connexion | `POST /library/login.php` `username`, `password`, `app` (`/fr/search/genealogie`) | réponse `1`, session ouverte (cookie `PHPSESSID`) ; pas de captcha à la connexion (reCAPTCHA à l'inscription et au mot de passe oublié) ; déconnexion `/library/logout.php` |

`robots.txt` exclut `/include/`, `/library/`, `/mirador3/`, `/old/`, `/maintenance/`, `/data/`. Les points
d'accès de connexion et de visionneuse sont donc hors du périmètre autorisé aux robots d'indexation. Le plugin
n'indexe rien : il agit pour un utilisateur connecté, une vue à la fois, à faible débit et sur son accord ; cela
ne vaut pas autorisation des AE, qui reste à demander.

### Compte et conditions

- Inscription **gratuite** sur AGATHA (adresse électronique, identifiant d'au moins 4 caractères, mot de passe
  d'au moins 8 caractères avec minuscule, majuscule, chiffre et caractère spécial, reCAPTCHA, confirmation par
  courriel). L'inscription reste manuelle : le plugin ne crée jamais de compte.
- Compte **obligatoire** pour voir les images et téléchargement depuis la visionneuse, **au plus 100 actes par
  jour** ; documents iconographiques (cartes, plans, photos) non téléchargeables. Ces deux règles sont appliquées
  par l'interface (compteur `nbDownload` transmis à la visionneuse), pas par le service d'images : le plugin les
  applique lui-même.
- Téléchargement réservé à un **usage personnel** ; une reproduction dans une publication est soumise à
  redevance ([tarifs](https://www.arch.be/news/files/docs/Archives-de-l-Etat_Tarifs.pdf)). La mention est
  conservée dans la note de la pièce archivée et rappelée par `/genealogiste:billet` et le rédacteur avant toute
  publication qui reproduit une image AGATHA.
- Aucune page de conditions d'utilisation ni règle explicite sur l'accès automatisé trouvée : l'accord des AE
  reste à demander (voir [accès machine](acces-machine-archives.md)) ; d'ici là l'adaptateur d'images reste
  encadré comme décrit plus bas.

## Ce que fait le plugin

Référentiel : `mcp/src/genealogiste_mcp/referentiels/archives_be.json`, séparé du référentiel français et de même
format, avec en plus `pays`, `communicabilite` (délais sourcés), `plafond_actes_jour`, `telechargement_encadre`,
`telechargement_manuel`, `liens` et `depots` ; validé par `archives.validate()`. Service : code `AGATHA`.

| Outil | Pour un lieu belge (« Tournai, Hainaut, Belgique ») |
|---|---|
| `archives_service(lieu, document, annee)` ou `code="AGATHA"` | fiche des Archives de l'État : inscription obligatoire, couverture en ligne déclarée (paroissiaux jusqu'à 1796, état civil et tables 1796-1920, registres de population partiels), `telechargement.etat = "sur_accord"` (marche à suivre et voie manuelle en note), `politique_acces`, `piste_francaise` |
| `communicabilite(document, date, lieu)` | délais belges : `deces` 50 ans, `mariage` 75, `naissance` 100, `registre_population` 120 (`droit`, `reference`) ; autre type : `communicable` null, aucun délai français transposé ; `communicable_si_transcrit_en_france` garde la règle française pour une transcription |
| `liens_recherche` | liens des moteurs Sources généalogiques, Analyses d'actes (nominatif, à saisir dans le navigateur) et Inventaires ; aucun lien d'AD française |
| `cotes_a_consulter`, `prochaine_source` | pistes belges sans cote (état civil dès 1796, registres paroissiaux avant, tables décennales et index, registres de population, analyses d'actes) et piste de transcription en France |
| `archives_registres(service="AGATHA", commune, annee, type_acte, annee_fin, page)` | registres de la commune (vocabulaire du site : libellé exact ou nom d'avant la fusion ; ambiguïté : erreur qui liste les libellés). Avant 1796 : registres paroissiaux de toutes les paroisses de la commune ; ensuite : état civil. `type_acte` : N, M, D, NMD ou vide, TD (tables décennales et index annuels). Dix résultats par page ; chaque résultat porte `type_document`, `bornes`, `paroisse`, `disponible`, `id_externe` et l'URL permanente de la fiche |
| `archives_naviguer("https://agatha.arch.be/fr/search/genealogie/<id>")` ou `"AGATHA:<id>"`, `page`, `pas` | vues du registre comme pour un manifeste IIIF : `vues` (`vue`, `libelle`, `canvas`, `service_iiif`), `nb_vues`, `fenetre`, `fin_de_registre`, `vue_suivante`, `registre` (`titre`, `attribution`, `licence`, `manifeste`, URL permanente), `compte`, `images_du_jour` ; deux à trois requêtes vers `agatha.arch.be` la première fois, aucune pendant 30 jours ensuite ; aucune image demandée, aucune connexion |
| `agatha_connexion()` | ouvre une session avec le compte de l'utilisateur ; classe « écriture » (usage d'identifiants) : accord demandé |
| `agatha_image(source, page, region, largeur, gris, originale)` | télécharge **une** vue et renvoie l'aperçu à lire ; classe « écriture » : accord demandé à chaque appel ; conditions ci-dessous |
| `archive_image`, `piece_archiver` sur `"AGATHA:<id>"` ou la fiche, `page=N` | ne téléchargent **jamais** une image AGATHA : recadrage et archivage de la vue déjà téléchargée par `agatha_image` (archivage : après `originale=true`), sinon refus qui renvoie à `agatha_image` |

Garanties :

- **aucun nom de personne** n'est envoyé (recherche par commune, type et période) ; la garde des vivants
  (`_garde`) s'applique au champ `commune` et à `personne`, qui ne quitte jamais le poste ;
- chaque appel, y compris négatif, refusé, en erreur ou servi par le cache, est **tracé au journal** (source
  `agatha`) ; l'identifiant et le mot de passe n'y figurent jamais ;
- **débit** : 3 s entre deux requêtes vers `agatha.arch.be` comme vers `i3f.arch.be`, redirections comprises ;
  **100 requêtes par jour** vers `agatha.arch.be` (recherche, fiches, manifestes) et 200 vers `i3f.arch.be`
  (au plus 100 images et leurs `info.json`)
  ([politique d'accès](securite.md#politique-daccès-par-service)) ; l'aide ne publie qu'une limite de
  téléchargement (100 actes par jour), les autres valeurs sont un choix prudent du plugin. Une recherche coûte deux
  à quatre requêtes ; la même demande est servie par le cache pendant un jour ;
- aucune reprise automatique ; les résultats, liés à la session, ne sont mis en cache que sous la demande complète.

## Compte

La recherche et la liste des vues ne demandent aucun compte et ne se connectent jamais ; le téléchargement d'une
image demande une session. Un compte personnel, créé à la main sur
agatha.arch.be, peut être déclaré dans `.env`, jamais versionné :

```bash
# Archives de l'État en Belgique (AGATHA) : compte personnel gratuit, créé à la main sur agatha.arch.be.
GENEALOGISTE_ARCH_BE_USER=
GENEALOGISTE_ARCH_BE_PASSWORD=
```

Il n'est envoyé que par l'outil `agatha_connexion`, de classe « écriture » comme tout usage d'identifiants
([securite.md](securite.md)) : l'accord de l'utilisateur est demandé, et l'outil est refusé en campagne sans
surveillance. Une seule tentative de connexion par session du serveur, réussie ou non (jamais d'essai répété de
mot de passe) ; l'identifiant et le mot de passe ne partent que vers `agatha.arch.be/library/login.php` et ne
sont **ni journalisés, ni mis en cache, ni renvoyés** (le journal note « compte : configuré », `diagnostic`
« défini » ou « absent ») ; le cookie de session reste en mémoire et n'est envoyé qu'à `agatha.arch.be`. Connexion
qualifiée avec un compte réel le 2 décembre 2026 (réponse `1`). La session ne vit que le temps du serveur : après
un redémarrage, `agatha_connexion` est à relancer avant tout téléchargement.

## Images : téléchargement encadré

Constat (#422) : le service d'images `i3f.arch.be` ne vérifie que l'en-tête `Referer` de la visionneuse. Le
compte obligatoire et le plafond de 100 actes par jour, publiés par les Archives de l'État, ne sont appliqués
que par l'interface du site. Le plugin n'en profite pas : il envoie ce qu'envoie la visionneuse d'un utilisateur
connecté, et applique lui-même les deux règles. **Ce n'est pas un accord des Archives de l'État** : celui-ci
reste à demander, et l'adaptateur sera retiré ou adapté selon leur réponse.

Marche à suivre :

1. `archives_registres(service="AGATHA", …)` pour trouver le registre ; `archives_naviguer("AGATHA:<id>")` pour
   ses vues (`nb_vues`, fenêtre `page`/`pas`).
2. `agatha_connexion()` (accord demandé), une fois par session du serveur.
3. `agatha_image("AGATHA:<id>", page=N)` (accord demandé) : aperçu de la vue, 800 px en gris par défaut ;
   `region="pct:x,y,l,h"` pour l'acte seul. `originale=true` télécharge une fois la pleine résolution dans le
   cache : les recadrages suivants (`archive_image`) se font alors en local.
4. `piece_archiver("AGATHA:<id>", page=N, …)` après `agatha_image(…, originale=true)` : archivage normal (nom selon
   la convention, note compagnon), sans nouvelle requête.

Garde-fous, chacun vérifié par `mcp/tests/test_agatha_images.py` :

| Garde-fou | Mise en œuvre |
|---|---|
| Session obligatoire | aucune requête vers `i3f.arch.be` sans session ouverte par `agatha_connexion` dans cette session du serveur ; sinon refus **avant toute requête**, qui renvoie à `agatha_connexion` puis à la voie manuelle |
| 100 images par jour | compteur local `agatha:images` par jour civil, dans la table `compteurs_jour` du cache (persistant, partagé entre serveurs, jamais vidé par `cache_purger`) ; au-delà, refus avant requête jusqu'à minuit. **Compte** : toute requête d'image émise vers `i3f.arch.be` (aperçu réduit, recadrage, vignette, pleine résolution), même si le service la refuse. **Ne compte pas** : une image relue dans le cache local (aucune requête) et `info.json` (dimensions, sans image, en cache 30 jours), qui reste soumis à la session et au plafond de 200 requêtes par jour de l'hôte |
| `Referer` réservé | `Referer: https://agatha.arch.be/viewer` n'est ajouté qu'à la requête qui a franchi la garde de l'hôte `i3f.arch.be`, dans le flux d'`agatha_image` ; il n'est envoyé à aucun autre hôte (pas même `agatha.arch.be`) et ne suit pas une redirection. C'est l'en-tête qu'envoie la visionneuse du site à un utilisateur connecté |
| Accord à chaque téléchargement | `agatha_image` est de classe « écriture » : confirmation demandée à chaque appel, refus en campagne sans surveillance. `archive_image`, `piece_archiver` et `archives_planche` restent de classe « collecte » parce qu'ils ne peuvent pas télécharger une image AGATHA : la garde refuse toute requête vers `i3f.arch.be` hors du flux d'`agatha_image`, lien direct compris |
| Usage personnel | `licence` (« AGR Copyright — usage personnel seulement ; toute reproduction dans une publication… redevance ») est renvoyée par `agatha_image` et `piece_archiver`, écrite dans la note compagnon de la pièce (`reutilisation`, `licence`, URL permanente de la fiche, vue, manifeste) et rappelée par `/genealogiste:billet` et le rédacteur |
| Débit et journal | 3 s entre deux requêtes vers chaque hôte, aucune reprise automatique ; chaque appel d'`agatha_image` (réussi, refusé, en erreur) est tracé au journal sous la source `agatha`, sans identifiant ni mot de passe |

La garde est posée dans le client HTTP (`gardes_hote`, `sources/agatha.py`) : elle s'applique à toute requête
vers `i3f.arch.be`, quel que soit l'outil ou le lien qui y mène. Une vue est désignée par son rang dans le
manifeste (`vue`, libellé « p. N »), qui n'est pas le numéro du fichier image.

### Voie manuelle

Sans compte déclaré, au-delà du plafond ou si le service change :

1. `archives_registres(service="AGATHA", …)` (ou `liens_recherche`) pour trouver le registre et l'URL de sa fiche.
2. Ouverture de la fiche dans le navigateur, connexion, téléchargement de la vue depuis la visionneuse (au plus
   100 actes par jour, usage personnel).
3. `piece_archiver` ou `media_enregistrer` avec le fichier local et la référence (dépôt, registre, vue, URL
   permanente de la fiche).

## Ce qui reste

- **Accord des Archives de l'État** : aucune condition d'utilisation ni règle sur l'accès automatisé n'a été
  trouvée. À demander : un accès machine officiel, la confirmation du débit acceptable, et leur avis sur l'envoi
  du `Referer` de la visionneuse par un client connecté ; leur signaler que le service d'images ne vérifie que
  cet en-tête. Tant que l'accord manque, l'adaptateur d'images reste encadré (session, 100 images par jour,
  accord à chaque téléchargement) et sera retiré s'ils le demandent.
- **Images** : titre du registre absent du manifeste (reprendre celui d'`archives_registres`) ; dépôt de
  conservation (Tournai, Mons…) non déduit : la pièce porte `AGATHA` comme dépôt, à préciser par `depot=` ;
  planche-contact (`archives_planche`) non prise en charge.
- **Analyses d'actes** (recherche nominative) et **inventaires** : liens seulement ; un adaptateur nominatif
  passerait par la garde des vivants.
- Ressort de chaque dépôt, archives communales (FelixArchief, Ville de Bruxelles) : non relevés.
- Recherche limitée à une paroisse, autres types d'actes (divorces, naturalisations, registres supplémentaires) :
  non exposés.
