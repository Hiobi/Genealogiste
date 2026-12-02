# Archives belges : Archives de l'État et AGATHA

État au 2 décembre 2026 (#420) : **recherche de registres prise en charge, images en voie manuelle**. Pour un
lieu belge, `archives_service`, `communicabilite`, `liens_recherche`, `cotes_a_consulter` et `prochaine_source`
répondent avec les Archives de l'État et les délais belges ; `archives_registres(service="AGATHA", …)` interroge
le moteur Sources généalogiques sans compte. Le téléchargement des images n'est **pas** automatisé (visionneuse
Mirador non qualifiée, aucun compte disponible pour la qualifier) : voir [Ce que fait le plugin](#ce-que-fait-le-plugin)
et [Ce qui reste](#ce-qui-reste). Les autres pays gardent le renvoi générique (#283).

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
| Sources généalogiques | `/fr/search/genealogie/` | registres paroissiaux et état civil, recherche **par commune, paroisse, type d'acte et période**, sans nom | obligatoire pour voir les images |
| Analyses d'actes | `/fr/search/analyses/` | plus de 13 millions d'actes, 42 millions de noms indexés (notaires, milice, étrangers, permis de bâtir…), **recherche nominative** ; jokers `*` et `?` | recherche libre |
| Inventaires d'archives | `/fr/search/ead/` | descriptions plein texte, export PDF ou EAD-XML, articles partiellement numérisés | obligatoire pour les images |
| Producteurs d'archives | — | en développement | — |

Langues : `/fr/`, `/nl/`, `/en/`, `/de/`. Mises à jour : sources généalogiques trimestrielles, inventaires
mensuelles. Les fiches ont des URL permanentes.

### API publique : aucune

Aucune API, aucun point OAI-PMH, aucun service IIIF public ni licence de données ouvertes n'est documenté
(aide AGATHA, pages « Ressources en ligne » et « Archives en ligne » d'arch.be, recherche web du 2 décembre
2026). Sondes directes : `agatha.arch.be/api/`, `/iiif/`, `/oai` redirigent vers une page 404 ; `iiif.arch.be`
et `api.arch.be` ne répondent pas ; `dataverse.arch.be` redirige vers SODHA (données de recherche, pas les
registres). Seule exportation documentée : inventaires en PDF ou EAD-XML, fiche par fiche. L'adaptateur de
recherche repose donc sur les points d'accès internes ci-dessous, susceptibles de changer sans préavis : toute
réponse inattendue est une erreur explicite (« relevé à refaire »), jamais un résultat vide. Un accès machine
officiel (et l'IIIF de Mirador) reste à demander aux AE.

### Points d'accès relevés et qualifiés (sans connexion, 2 décembre 2026)

Relevés dans le code des pages, non garantis par l'institution ; aucun n'est documenté comme API. Qualification
réelle du 2 décembre 2026 : onze requêtes au total, espacées de trois secondes au moins, sans compte, avec le
`User-Agent` du plugin (`genealogiste-mcp/0.33.0`), sur la commune de Tournai.

| Usage | Requête | Constat réel |
|---|---|---|
| Page du moteur | `GET /fr/search/genealogie/` | HTTP 200 ; pose le cookie de session `PHPSESSID` ; formulaires `PR_FORM` (bornes 1500 à 1796) et `CS_FORM` (1796 à 1949) |
| Autocomplétion des communes | `POST /fr/search/genealogie/ajax.php` `method=getMunicipalities&term=Tournai&type=CS` (`CS` état civil, `PR` paroissiaux) | HTTP 200, JSON servi en `text/html` : `[{label, value, CURRENT_NAME, PLACEPOINT_ID, PARISHES_ID}]` ; communes d'avant la fusion de 1977, « Barry (Tournai) » ; `PARISHES_ID` = -1 : commune sans paroisse (désactivée dans l'onglet paroissial) |
| Paroisses d'une commune | `POST …/ajax.php` `method=getParishFromMunicipality&PLACEPOINT_ID=1817` | HTTP 200 : `[{PARISH_ID, PLACE_NAME}]` (12 paroisses pour Tournai) |
| Recherche | `POST /fr/search/genealogie/results/` : `PLACE_CS`, `PLACEPOINT_ID_CS`, `CURRENT_NAME_CS`, `WHICH_TAB=CS`, `TYPEACTES_CS[]` (1 naissances, 2 mariages, 3 décès) et/ou `TYPEINDEX_CS[]` (index), `CHOOSE_DATE_PERIODE` (0 en, 1 entre, 2 avant, 3 après), `exactYear`, `SHOW_PERIODE` ; onglet paroissial : suffixe `_PR` et `PARISH_ID[]` | HTTP 200 (page HTML) : la recherche est inscrite dans la session |
| Résultats | `POST …/ajax.php` `method=getResults`, `SORT_ON[]=SORT_SHOW_ORDER`, `SORT_ON[]=SORT_START_YEAR`, `ORDER[]=asc` (deux fois), `ZINDEX[]=3`, `ZINDEX[]=4`, `pageNumber`, `pageSize` (10, 25 ou 50) | HTTP 200 : `{response: {docs: [{BOOKPART_ID, DESCRIPTION, START_YEAR, END_YEAR, OLD_MUNICIPALITIES, FULL_PARISH_NAME, ISINDEX, AVAILABLE, NOTES…}], numFound}, countTypes}`. Sans `pageNumber` ni `pageSize` : HTTP 500. Tournai, naissances, 1850 : 1 registre (1846-1850) ; index 1843-1852 : 5 (« Index annuel… », « Index décennal… ») ; baptêmes 1700-1710, 12 paroisses : 10 résultats, page 2 vide |
| Fiche d'un registre | `GET /fr/search/genealogie/{BOOKPART_ID}` | HTTP 302 vers `/fr/data/images/…` : page « Mirador Viewer » (HTTP 200) qui affiche « Veuillez vous connecter afin de visualiser les images » et nomme un manifeste JSON (`manifest_path`), **non interrogé** |
| Visionneuse | Mirador 3 (`/mirador3/`, exclu par `robots.txt`) | images probablement servies en IIIF, **non vérifié** sans compte |
| Connexion | `POST /library/login.php` `username`, `password`, `app` (`/fr/search/genealogie`) ; le script de la page attend la réponse `1` en cas de succès, sinon un message d'erreur | **non qualifiée en réel** (aucun compte) ; pas de captcha à la connexion (reCAPTCHA à l'inscription et au mot de passe oublié) ; déconnexion `/library/logout.php` |

`robots.txt` exclut `/include/`, `/library/`, `/mirador3/`, `/old/`, `/maintenance/`, `/data/`. Les points
d'accès de connexion et de visionneuse sont donc hors du périmètre autorisé aux robots d'indexation ; un
client agissant pour un utilisateur connecté, à faible débit, reste à qualifier (voir conditions ci-dessous).

### Compte et conditions

- Inscription **gratuite** sur AGATHA (adresse électronique, identifiant d'au moins 4 caractères, mot de passe
  d'au moins 8 caractères avec minuscule, majuscule, chiffre et caractère spécial, reCAPTCHA, confirmation par
  courriel). L'inscription reste manuelle : le plugin ne crée jamais de compte.
- Téléchargement depuis la visionneuse, **au plus 100 actes par jour** ; documents iconographiques (cartes,
  plans, photos) non téléchargeables.
- Téléchargement réservé à un **usage personnel** ; une reproduction dans une publication est soumise à
  redevance ([tarifs](https://www.arch.be/news/files/docs/Archives-de-l-Etat_Tarifs.pdf)). À rappeler avant
  tout `/genealogiste:billet` ou récit publié qui reproduit une image AGATHA.
- Aucune page de conditions d'utilisation ni règle explicite sur l'accès automatisé trouvée : à demander aux AE
  avant d'activer un adaptateur (voir [accès machine](acces-machine-archives.md)).

## Ce que fait le plugin

Référentiel : `mcp/src/genealogiste_mcp/referentiels/archives_be.json`, séparé du référentiel français et de même
format, avec en plus `pays`, `communicabilite` (délais sourcés), `plafond_actes_jour`, `telechargement_manuel`,
`liens` et `depots` ; validé par `archives.validate()`. Service : code `AGATHA`.

| Outil | Pour un lieu belge (« Tournai, Hainaut, Belgique ») |
|---|---|
| `archives_service(lieu, document, annee)` ou `code="AGATHA"` | fiche des Archives de l'État : inscription obligatoire, couverture en ligne déclarée (paroissiaux jusqu'à 1796, état civil et tables 1796-1920, registres de population partiels), `telechargement.etat = "manuel"`, `politique_acces`, `piste_francaise` |
| `communicabilite(document, date, lieu)` | délais belges : `deces` 50 ans, `mariage` 75, `naissance` 100, `registre_population` 120 (`droit`, `reference`) ; autre type : `communicable` null, aucun délai français transposé ; `communicable_si_transcrit_en_france` garde la règle française pour une transcription |
| `liens_recherche` | liens des moteurs Sources généalogiques, Analyses d'actes (nominatif, à saisir dans le navigateur) et Inventaires ; aucun lien d'AD française |
| `cotes_a_consulter`, `prochaine_source` | pistes belges sans cote (état civil dès 1796, registres paroissiaux avant, tables décennales et index, registres de population, analyses d'actes) et piste de transcription en France |
| `archives_registres(service="AGATHA", commune, annee, type_acte, annee_fin, page)` | registres de la commune (vocabulaire du site : libellé exact ou nom d'avant la fusion ; ambiguïté : erreur qui liste les libellés). Avant 1796 : registres paroissiaux de toutes les paroisses de la commune ; ensuite : état civil. `type_acte` : N, M, D, NMD ou vide, TD (tables décennales et index annuels). Dix résultats par page ; chaque résultat porte `type_document`, `bornes`, `paroisse`, `disponible`, `id_externe` et l'URL permanente de la fiche |
| `archives_naviguer("https://agatha.arch.be/fr/search/genealogie/<id>")` ou `"AGATHA:<id>"` | état de la fiche : `connexion_requise`, `compte` (session ouverte ou non), voie manuelle ; aucune vue listée ; ne se connecte jamais |
| `agatha_connexion()` | ouvre une session avec le compte facultatif ; classe « écriture » (usage d'identifiants) : accord demandé |

Garanties :

- **aucun nom de personne** n'est envoyé (recherche par commune, type et période) ; la garde des vivants
  (`_garde`) s'applique au champ `commune` et à `personne`, qui ne quitte jamais le poste ;
- chaque appel, y compris négatif, en erreur ou servi par le cache, est **tracé au journal** (source `agatha`) ;
- **débit** : 3 s entre deux requêtes et **100 requêtes par jour** vers `agatha.arch.be`
  ([politique d'accès](securite.md#politique-daccès-par-service)) ; l'aide ne publie qu'une limite de
  téléchargement (100 actes par jour), la valeur appliquée est un choix prudent du plugin. Une recherche coûte deux
  à quatre requêtes ; la même demande est servie par le cache pendant un jour ;
- aucune reprise automatique ; les résultats, liés à la session, ne sont mis en cache que sous la demande complète.

## Compte facultatif

La recherche ne demande aucun compte et ne se connecte jamais. Un compte personnel, créé à la main sur
agatha.arch.be, peut être déclaré dans `.env`, jamais versionné :

```bash
# Archives de l'État en Belgique (AGATHA) : compte personnel gratuit, créé à la main sur agatha.arch.be.
GENEALOGISTE_ARCH_BE_USER=
GENEALOGISTE_ARCH_BE_PASSWORD=
```

Il n'est utilisé que par l'outil `agatha_connexion`, de classe « écriture » comme tout usage d'identifiants
([securite.md](securite.md)) : l'accord de l'utilisateur est demandé, et l'outil est refusé en campagne sans
surveillance. Une seule tentative de connexion par session du serveur, réussie ou non (jamais d'essai répété de
mot de passe) ; l'identifiant et le mot de passe ne partent que vers `agatha.arch.be/library/login.php` et ne
sont **ni journalisés, ni mis en cache, ni renvoyés** (le journal note « compte : configuré », `diagnostic`
« défini » ou « absent ») ; le cookie de session reste en mémoire. La connexion n'a été testée que sur des
réponses simulées : sans compte, elle n'a pas pu être qualifiée en réel. Connecté ou non, le plugin ne
télécharge aucune image : la session ne sert aujourd'hui qu'à vérifier le compte et l'état d'une fiche.

## Voie manuelle pour les images

1. `archives_registres(service="AGATHA", …)` (ou `liens_recherche`) pour trouver le registre et l'URL de sa fiche.
2. Ouverture de la fiche dans le navigateur, connexion, téléchargement de la vue depuis la visionneuse (au plus
   100 actes par jour, usage personnel).
3. `piece_archiver` ou `media_enregistrer` avec le fichier local et la référence (dépôt, registre, vue, URL
   permanente de la fiche).

## Ce qui reste

- **Images** : manifeste et service d'images de Mirador à qualifier avec un compte (format IIIF, droits, décompte
  des 100 actes par jour) avant tout téléchargement automatisé ; rien n'est interrogé d'ici là.
- **Accord des Archives de l'État** : aucune condition d'utilisation ni règle sur l'accès automatisé n'a été
  trouvée ; demander un accès machine officiel et la confirmation du débit acceptable.
- **Connexion** : à éprouver en réel avec un compte de l'utilisateur.
- **Analyses d'actes** (recherche nominative) et **inventaires** : liens seulement ; un adaptateur nominatif
  passerait par la garde des vivants.
- Ressort de chaque dépôt, archives communales (FelixArchief, Ville de Bruxelles) : non relevés.
- Recherche limitée à une paroisse, autres types d'actes (divorces, naturalisations, registres supplémentaires) :
  non exposés.
