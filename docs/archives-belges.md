# Archives belges : Archives de l'État et AGATHA

État au 2 décembre 2026 : **non pris en charge par le plugin**. Hors de France, `archives_service`,
`communicabilite` et `cotes_a_consulter` renvoient un renvoi générique (#283) ; AGATHA n'apparaît que dans la
[matrice de téléchargement international](telechargement-international.md) comme voie manuelle. Ce document
prépare l'adaptateur suivi dans l'issue « Archives de l'État en Belgique (AGATHA) ».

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
registres). Seule exportation documentée : inventaires en PDF ou EAD-XML, fiche par fiche. Un adaptateur
reposerait donc sur les points d'accès internes ci-dessous, susceptibles de changer sans préavis : à demander
aux AE (accès machine, IIIF de Mirador) avant toute implémentation.

### Points d'accès relevés (sans connexion, 2 décembre 2026)

Relevés dans le code des pages, non garantis par l'institution ; aucun n'est documenté comme API.

| Usage | Requête |
|---|---|
| Autocomplétion des communes | `POST /fr/search/genealogie/ajax.php` `method=getMunicipalities&term=Tournai&type=CS` (`CS` état civil, `PR` paroissiaux) → JSON `[{label, CURRENT_NAME, PLACEPOINT_ID, PARISHES_ID}]` ; communes fusionnées sous la forme « Barry (Tournai) » |
| Paroisses d'une commune | `POST …/ajax.php` `method=getParishFromMunicipality&PLACEPOINT_ID=…` |
| Recherche | `POST /fr/search/genealogie/results/` (formulaire `CS_FORM` / `PR_FORM` : `PLACEPOINT_ID_CS`, `TYPEACTES_CS[]`, `TYPEINDEX_CS[]`, `CHOOSE_DATE_PERIODE`…) puis pagination `method=getResults` (moteur Solr, `numFound`), liée à la session |
| Fiche d'un registre | `/fr/search/genealogie/{BOOKPART_ID}` |
| Visionneuse | Mirador 3 (`/mirador3/`, exclu par `robots.txt`) : images probablement servies en IIIF, **non vérifié** sans compte |
| Connexion | `POST /library/login.php` `username`, `password`, `app` ; pas de captcha à la connexion (reCAPTCHA à l'inscription et au mot de passe oublié) ; déconnexion `/library/logout.php` |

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

## Configuration prévue

L'adaptateur lira un compte personnel dans `.env`, jamais versionné :

```bash
# Archives de l'État en Belgique (AGATHA) : compte personnel gratuit, créé à la main sur agatha.arch.be.
GENEALOGISTE_ARCH_BE_USER=
GENEALOGISTE_ARCH_BE_PASSWORD=
```

Le préfixe `GENEALOGISTE_` suit les autres variables (`GENEALOGISTE_GRAMPS_USER`…). Tant que l'adaptateur n'existe
pas, ces variables ne sont lues par aucun outil. Règles prévues, alignées sur [securite.md](securite.md) : mot de
passe jamais journalisé ni renvoyé, cookie de session gardé en mémoire, plafond local sous les 100 actes par jour
(plafond journalier par service, #157), garde des vivants (`_garde`) avant toute recherche nominative.

## Voie actuelle

1. `liens_recherche` ou consultation manuelle d'AGATHA (moteur Sources généalogiques, commune, type, période).
2. Téléchargement de l'image depuis la visionneuse, connecté.
3. `piece_archiver` ou `media_enregistrer` avec le fichier local et la référence (dépôt, registre, vue, URL
   permanente de la fiche).
