# Protocole d'évaluation des rapprochements de visages sur corpus privé

**Aucune mesure n'a été réalisée sur des archives réelles.** Aucun corpus de photographies anciennes annotées et autorisées n'existe à ce jour pour ce projet. Ce document décrit la marche à suivre et l'outillage prêts pour le jour où un tel corpus existera. Les seuls nombres qu'il contient sont des **exemples de syntaxe** : ils ne sont ni des résultats, ni des seuils recommandés. Les essais automatisés du dépôt n'emploient que des données synthétiques et ne disent rien de la précision sur de vrais visages.

Le protocole applique la section « Protocole expérimental avant généralisation » de l'issue #453. Le socle expérimental lui-même est décrit dans [visages-experimental.md](visages-experimental.md).

## Ce que fait l'outillage, et ce qu'il ne fait pas

Le lanceur `visages_evaluation_cli` lit des fichiers **pseudonymisés** d'annotations et de scores, applique une règle de décision fixée à l'avance et écrit un rapport JSON agrégé. Il ne lit aucune photographie, ne calcule aucun vecteur, n'ouvre aucune connexion réseau et n'affiche que le rôle d'un fichier et un numéro de ligne en cas d'erreur.

Il ne lance pas les moteurs. Le banc `visages_banc` (commande `genealogiste-visages-banc`) produit les fichiers de scores : il lit les annotations, la répartition et une table privée reliant chaque pseudonyme de photographie à un fichier local, fait calculer les vecteurs par le processus isolé sans réseau (`visages_processus.executer`) et écrit un fichier de scores par moteur ou témoin. Les vecteurs restent en mémoire et ne sont jamais écrits. Le banc n'affiche aucun score, aucun chemin et aucun pseudonyme ; il n'étalonne rien et ne rend aucun verdict.

Le verdict du rapport porte sur les seules limites pré-enregistrées. Il ne vaut ni autorisation juridique, ni revue des licences des modèles, ni preuve d'identité.

## Étapes

### 1. Autorisations

Avant tout essai réel, obtenir et consigner par écrit, pour chaque album : l'accord des détenteurs, les droits sur les images, le périmètre des personnes (vivants présumés et mineurs potentiellement vivants exclus par défaut), la durée de conservation et les conditions de suppression. Vérifier le cadre décrit dans l'issue #453 (RGPD, article 9, défunts et proches, droit à l'image) et les licences des poids de chaque moteur. Sans ces éléments, ne pas commencer.

### 2. Constitution du corpus

Réunir des albums de **plusieurs familles**, avec portraits et scènes de groupe, noir et blanc, sépia, tirages abîmés et numérisations variées. Prévoir pour chaque personne plusieurs portraits datés à des âges différents, et des personnes qui n'auront aucun portrait de référence (identités absentes de la galerie).

Conserver photographies, annotations, scores, répartition et rapports dans un répertoire privé (mode 700), hors du dépôt du plugin, de l'arbre, des pièces, de tout dépôt Git, des dossiers synchronisés et des sauvegardes ordinaires. Les fichiers d'annotations et de scores doivent être en mode 600. Le lanceur refuse les autres emplacements.

Attribuer à chaque famille, personne, photographie, prise de vue et zone un **pseudonyme opaque** (par exemple un numéro tiré au sort). La table de correspondance reste privée et séparée. Ne jamais employer de nom, de date de naissance ou d'identifiant de l'arbre comme pseudonyme.

### 3. Double annotation à l'aveugle

Deux lecteurs annotent **indépendamment**, sans voir aucun score ni le travail de l'autre, d'après légendes, témoignages et documents. Chacun produit un fichier d'annotations (format ci-dessous) avec un cadre pour chaque zone. Les deux lecteurs emploient la même table de pseudonymes pour les familles, personnes, photographies et prises de vue ; leurs identifiants de zones sont libres.

Mesurer leur accord :

```sh
uv --directory mcp run python -m genealogiste_mcp.visages_evaluation_cli accord \
  --regle /chemin/prive/regle.json \
  --premier /chemin/prive/lecteur-1.jsonl --second /chemin/prive/lecteur-2.jsonl \
  --sortie /chemin/prive/accord.json
```

Les zones des deux lecteurs sont appariées par photographie quand leur intersection sur union atteint 0,5. Le rapport donne l'accord sur les zones (zones appariées rapportées à l'union des zones), l'accord sur les identités des zones appariées, le kappa de Cohen à titre descriptif et un verdict à trois états face aux planchers `annotation` de la règle.

Arbitrer ensuite les désaccords avec un troisième lecteur ou par discussion documentée. Les cas qui restent douteux sont marqués `"incertain": true` : ils sont écartés des taux d'erreur et réservés à l'étude de l'abstention. Le résultat est le fichier d'annotations arbitrées.

### 4. Pré-enregistrement de la règle de décision

**Avant** tout calcul de score sur le lot de test, écrire le fichier de règle (format ci-dessous) : plafonds de faux rapprochements par parenté, plafond de fausses suggestions quand la bonne personne est absente, rappels minimaux utiles, budget matériel, effectifs minimaux, graines. Puis relever son empreinte :

```sh
uv --directory mcp run python -m genealogiste_mcp.visages_evaluation_cli empreinte --regle /chemin/prive/regle.json
```

Consigner cette empreinte SHA-256 dans un endroit daté que l'on ne peut pas réécrire discrètement (commentaire de l'issue, courriel à un tiers). La règle ne contient aucune donnée personnelle et peut être publiée. Toute modification ultérieure du fichier, même d'une espace, change l'empreinte et fait échouer l'évaluation.

### 5. Séparation par familles entières

```sh
uv --directory mcp run python -m genealogiste_mcp.visages_evaluation_cli repartir \
  --regle /chemin/prive/regle.json --annotations /chemin/prive/annotations.jsonl \
  --sortie /chemin/prive/lots.json
```

La répartition en `developpement`, `etalonnage` et `test` est déterministe : elle ne dépend que de la graine de la règle et des pseudonymes de familles. Les familles qui partagent une prise de vue, ou dont deux membres ont une parenté déclarée, sont fusionnées en une **unité familiale** affectée en bloc à un seul lot. Chaque lot reçoit au moins une unité.

Le champ `capture` regroupe tout ce qui provient d'un même instant : copies, recadrages, retirages et clichés d'une même séance portent la même valeur. Le lanceur refuse ensuite toute paire au sein d'une même `capture`, toute paire à cheval sur deux lots, toute prise de vue servant à la fois de référence et de requête et tout candidat de galerie issu d'un autre lot.

Le banc contrôle cette annotation avant tout calcul : deux fichiers au contenu identique, ou quasi identique (copie réenregistrée dans un autre format, redimensionnée), annotés dans deux `capture` différentes sont refusés, avec les deux numéros de ligne de la correspondance. Leur donner la même `capture` ou retirer la copie, puis refaire la répartition. Ce contrôle compare une signature grossière de l'image entière (256 bits, écart toléré de 26 bits, valeur non étalonnée) : il ne repère ni les recadrages, ni les retouches marquées, ni deux clichés distincts d'une même séance, qui restent à la charge de l'annotateur. Deux images réellement différentes mais presque uniformes peuvent être rapprochées à tort.

Le fichier `lots.json` contient des pseudonymes de familles : il est privé et sert au banc pour savoir quelles zones comparer. Ajouter ou retirer une famille change la répartition : figer le corpus avant cette étape.

### 6. Développement et étalonnage

Le lot `developpement` sert librement à mettre au point le prétraitement et les paramètres. Ses scores sont ignorés par le lanceur ; le banc ne le traite que sur demande (`--avec-developpement`).

Le seuil est étalonné par le lanceur sur le **seul lot `etalonnage`** : c'est le plus petit seuil dont le taux de fausses correspondances ne dépasse pas `fmr_cible` sur la population choisie (`sans_lien` ou tous les `imposteurs`). La marge est soit fixée dans la règle, soit étalonnée sur les requêtes du lot `etalonnage` dont l'identité est absente de la galerie de référence. Seuil et marge sont ensuite appliqués tels quels au lot de test. Chaque moteur reçoit son propre seuil.

### 7. Test final unique

Produire, pour chaque moteur autorisé et chaque témoin (dlib, contexte seul, variante sur cadres annotés), un fichier de scores couvrant **exactement les mêmes paires, requêtes et photographies** des lots `etalonnage` et `test`. Le lanceur refuse un protocole non constant. Un visage non détecté ou non extrait reste dans le fichier avec `"score": null` ou `"candidats": []` : il compte comme un échec de bout en bout.

```sh
# Un moteur (opencv : YuNet et SFace ; dlib : repères et réseau ResNet ; arcface : YuNet et ArcFace), modèles fournis localement
uv --directory mcp run genealogiste-visages-banc moteur --moteur opencv \
  --regle /chemin/prive/regle.json --annotations /chemin/prive/annotations.jsonl --lots /chemin/prive/lots.json \
  --correspondance /chemin/prive/correspondance.jsonl --racine-photos /chemin/prive/photos \
  --detection /chemin/modeles/detection.onnx --reconnaissance /chemin/modeles/reconnaissance.onnx \
  --sortie /chemin/prive/scores-opencv.jsonl

# Le témoin « contexte seul », sans aucune photographie
uv --directory mcp run genealogiste-visages-banc contexte \
  --regle /chemin/prive/regle.json --annotations /chemin/prive/annotations.jsonl --lots /chemin/prive/lots.json \
  --sortie /chemin/prive/scores-contexte.jsonl
```

Ce que le banc produit, à l'identique pour tous les moteurs et témoins d'un même corpus :

- **Contrôles préalables.** `lots.json` doit porter les empreintes de la règle et des annotations fournies, et la répartition qu'elles donnent. La racine des photographies est un répertoire privé (mode 700) hors dépôt, arbre, pièces et dépôt Git ; chaque fichier de la correspondance y est confiné (ni URL, ni chemin absolu, ni « .. », ni lien symbolique sortant). Toutes les photographies des lots traités sont décodées avant le premier calcul : une photographie absente, altérée ou dont l'empreinte déclarée ne correspond pas arrête le banc, avec le numéro de sa ligne dans la correspondance. Ce n'est pas un échec du moteur et rien n'est écrit.
- **Vecteur d'une zone annotée.** Chaque photographie est analysée une fois. La zone annotée reçoit le vecteur de la détection automatique qui lui est associée par intersection sur union ≥ 0,5 (`visages_evaluation.associer_zones`, les détections étant prises dans l'ordre du moteur et écrites dans ce même ordre). Sans détection associée, ou si le vecteur est inexploitable, la zone n'a pas de vecteur : c'est l'échec de bout en bout que mesure le protocole. Un cadre est donc exigé pour chaque zone des lots traités, visages non identifiés compris.
- **Paires.** Toutes les zones identifiées et non incertaines d'un lot, deux à deux, hors d'une même `capture`. Score : similarité cosinus, `null` si l'une des deux zones n'a pas de vecteur.
- **Requêtes.** Chaque zone de rôle `requete` (zones incertaines comprises) est comparée à la galerie de son lot : les personnes ayant au moins un portrait de rôle `reference`, score moyen des portraits (`visages.comparer_galerie`). La taille de galerie est celle de la règle (`taille_galerie_reference`), ou celles données par `--taille-galerie`. Si le lot compte davantage de personnes, les premières d'un ordre tiré de la graine de répartition sont retenues, les mêmes pour toutes les requêtes et tous les moteurs ; `presente` indique si la personne annotée figure dans cette sélection. Un lot dont la galerie est plus petite que la taille demandée arrête le banc.
- **Détections.** Les cadres prédits pour chaque photographie du lot de test.
- **Regroupement.** Trois ordres d'arrivée des zones identifiées du lot de test ayant un vecteur (`visages.regrouper`, zones d'une même photographie jamais réunies). Le seuil est étalonné par le banc sur le seul lot `etalonnage`, avec la population et le FMR cible de la règle, comme le fait le lanceur ; `--minimum-groupe` fixe le nombre de voisins (2 par défaut). Si l'étalonnage est impossible ou si le lot dépasse la capacité du regroupement, aucune ligne `groupes` n'est produite et le message final le signale.
- **Coûts.** Une ligne `cout` : nombre de photographies, temps de la première (à froid), médiane, 95ᵉ centile, débit, pic de mémoire résidente, processeur, cœurs logiques accordés au processus, étendue et médiane du grand côté des images, présence d'un GPU, et estimation de la taille de 1 000 visages dans l'index chiffré. Chaque photographie passe par un processus isolé neuf : le temps par photographie comprend le démarrage du processus et le chargement des modèles, comme dans le parcours de marquage.

**Variante sur cadres annotés** (`--zones cadres`) : le vecteur est extrait sur le cadre annoté au lieu de la détection automatique. Elle isole la reconnaissance des échecs de détection, mais emploie la vérité terrain : elle est nommée `<moteur>+cadres`, porte `"temoin": true` et ne remplace jamais la mesure de bout en bout. Si le processus isolé ne renvoie pas d'extraction sur cadre, le banc refuse la variante.

**Témoin « contexte seul »** : aucun visage n'est lu. Pour chaque requête, chaque personne de la galerie reçoit −1 si l'intervalle `prise_de_vue` de la zone précède sa naissance ou suit son décès (`visages.contexte_chronologique`), 1 si la prise de vue est compatible avec au moins une date connue, 0 faute de date. Les ex æquo, nombreux, sont départagés par un tirage dérivé de la graine de répartition et sans rapport avec l'identité annotée. Le champ `age` n'est pas employé : il découle de l'identité et ferait fuir la vérité. Ce témoin ne produit que des requêtes (ni paire, ni détection, ni regroupement, ni coût) : le rapport lui compare les rappels aux rangs 1 et 5, pas les faux rapprochements. Il exige des intervalles `prise_de_vue` sur des zones de requête et des lignes `personne` datées ; sinon le banc refuse de le produire.

**Interruption et reprise.** Les vecteurs n'étant jamais écrits, un banc interrompu n'a rien conservé : il se relance en entier, ce qui laisse le protocole intact. Le fichier de scores est écrit en une fois à la fin, sous un nom provisoire dépourvu d'en-tête tant qu'il n'est pas complet, puis lié à son nom définitif ; un fichier partiel n'est jamais accepté par le lanceur, et un fichier existant n'est jamais écrasé. Hors de la ligne `cout`, les mêmes entrées et le même moteur donnent le même fichier, octet pour octet.

Puis évaluer, une seule fois :

```sh
uv --directory mcp run python -m genealogiste_mcp.visages_evaluation_cli evaluer \
  --regle /chemin/prive/regle.json --empreinte-regle EMPREINTE_CONSIGNEE \
  --annotations /chemin/prive/annotations.jsonl \
  --scores /chemin/prive/scores-moteur.jsonl --scores /chemin/prive/scores-temoin.jsonl \
  --sortie /chemin/prive/rapport.json
```

Les chemins doivent être absolus. Le lanceur n'écrase jamais un rapport existant. Le test final est exécuté **une fois** : le rejouer après avoir modifié un moteur, un paramètre ou la règle revient à étalonner sur le test, et le corpus de test est alors consommé. Le lanceur ne peut pas empêcher cette pratique ; la discipline et la trace de l'empreinte en tiennent lieu.

### 8. Lecture du rapport

| Rubrique | Contenu |
|---|---|
| `reproductibilite` | Graines, nombre de rééchantillonnages, versions, empreintes SHA-256 de la règle, des annotations et de chaque fichier de scores. Les mêmes entrées donnent le même fichier, octet pour octet, dans le même environnement. |
| `regle` | Copie de la règle appliquée. |
| `corpus` | Effectifs par lot : familles, unités, personnes, zones, classes d'âge, taille, pose, qualité. |
| `moteurs.<nom>.etalonnage` | Seuil et marge retenus, effectifs du lot de calibration. |
| `moteurs.<nom>.test.fmr` | Fausses correspondances par parenté (`fratrie`, `parent_enfant`, `parent_enfant_age_comparable`, `cousins`, `jumeaux`, `autre`, `sans_lien`, `imposteurs`), toutes au même seuil. |
| `moteurs.<nom>.test.fnmr` | Faux rejets d'une même personne par écart d'âge (`0-9` à `40+`), `enfance_adulte` (12 ans au plus et 18 ans au moins), `date_incertaine`, `inconnu`, `toutes`. |
| `moteurs.<nom>.test.recherche.<taille>` | Par taille de galerie : rappels aux rangs 1 et 5, suggestion correcte, suggestions erronées (identité présente ou absente), abstentions, échecs de bout en bout, suggestions sur zones incertaines. |
| `moteurs.<nom>.test.detection` | Précision et rappel à intersection sur union ≥ 0,5, rappel par taille, pose et qualité. |
| `moteurs.<nom>.test.regroupement` | Précision et rappel par paires, groupes mixtes, isolés, fragmentation, stabilité à l'ordre d'arrivée. |
| `moteurs.<nom>.test.cout` | Mesures matérielles déclarées par le banc. |
| `moteurs.<nom>.criteres` | Un verdict par limite de la règle, avec ses motifs. |
| `comparaisons` | Écarts de taux entre un moteur et chaque témoin, sur les mêmes observations. |
| `lacunes_…` | Cellules dont l'effectif est inférieur au dénominateur minimal. |

Chaque taux est accompagné de son numérateur, de son dénominateur, du nombre d'unités familiales et d'un intervalle à 95 %. L'intervalle est obtenu par rééchantillonnage des unités familiales ; une paire entre deux unités est pondérée par le produit de leurs tirages. Il est élargi aux bornes de Wilson, qui évitent un intervalle nul quand aucune erreur n'est observée mais supposent des observations indépendantes : seules les exigences `familles_minimum` et `part_maximale_famille` protègent contre des milliers de paires issues d'une seule famille. Pour les paires entre deux familles, chaque paire compte pour ses deux unités dans le calcul de la part maximale.

Toute cellule dont le dénominateur est inférieur à `cellule_minimale` est remplacée par `{"masquee": true, …}`. Même ainsi, **relire le rapport avant toute diffusion** : dans une petite communauté, un agrégat peut encore désigner une famille.

Verdict de chaque critère :

- `respecte` : effectifs suffisants et intervalle entier du bon côté de la limite ;
- `ne_respecte_pas` : effectifs suffisants et intervalle entier du mauvais côté ;
- `non_concluant` : mesure absente, dénominateur ou nombre de familles insuffisant, famille dominante, intervalle indisponible ou chevauchant la limite ;
- `non_evalue` : relation déclarée facultative dans la règle (jumeaux, par exemple) et sans effectifs suffisants.

Le verdict d'un moteur est `ne_respecte_pas` dès qu'un critère échoue, `respecte` si tous les critères évalués sont respectés, `non_concluant` sinon. Les critères de budget n'ont pas d'intervalle et deviennent non concluants si la mesure manque ou a employé un GPU.

### 9. Si le résultat n'est pas concluant

Un verdict `non_concluant` ou `ne_respecte_pas` conduit à la même décision : **conserver le mode expérimental ou se limiter au marquage manuel**. Ne pas assouplir la règle après coup, ne pas retirer les familles gênantes, ne pas rejouer le test avec d'autres paramètres.

Pour conclure plus tard, réunir de **nouvelles familles** autorisées, jamais vues par le banc, écrire et consigner une nouvelle règle, puis reprendre le protocole depuis l'étape 3 avec un nouveau lot de test. Documenter dans le compte rendu les lacunes du corpus signalées par le rapport.

Un verdict `respecte` n'ouvre pas la diffusion à lui seul : la décision reste humaine et suppose aussi la revue des licences, des droits et du cadre légal.

## Formats des fichiers

Tous les fichiers sont en UTF-8. Les annotations et les scores sont en JSONL : un objet par ligne, la première ligne étant un en-tête. Les clés dupliquées, les champs inconnus et les valeurs non finies sont refusés. Tous les nombres des exemples ci-dessous illustrent la syntaxe et rien d'autre.

### Règle (`regle.json`)

```json
{
  "format": "genealogiste-visages-regle/1",
  "etalonnage": {"fmr_cible": 0.01, "population": "sans_lien", "marge": {"fixe": 0.1}},
  "plafonds_fmr": {"fratrie": 0.05, "parent_enfant": 0.05, "cousins": 0.05, "jumeaux": 0.2, "sans_lien": 0.02},
  "relations_facultatives": ["jumeaux"],
  "plafonds_fnmr": {"toutes": 0.3, "20-29": 0.4},
  "recherche": {"taille_galerie_reference": 50, "plafond_suggestions_erronees_absentes": 0.05,
                "rappels_minimaux": {"rang_1": 0.5, "rang_5": 0.7, "suggestion_correcte": 0.4}},
  "budget": {"pic_ram_mo": 2048, "p95_secondes_par_photo": 5, "debit_minimal_photos_par_seconde": 0.5},
  "annotation": {"accord_zones_minimal": 0.9, "accord_identites_minimal": 0.9},
  "effectifs": {"familles_minimum": 10, "denominateur_minimum": 100, "part_maximale_famille": 0.3,
                "cellule_minimale": 10},
  "repartition": {"graine": 1, "proportions": {"developpement": 0.4, "etalonnage": 0.3, "test": 0.3}},
  "bootstrap": {"repetitions": 2000, "graine": 1}
}
```

- `etalonnage.marge` vaut soit `{"fixe": m}`, soit `{"suggestions_erronees_cible": t}` pour un étalonnage sur le lot de calibration.
- `plafonds_fmr` exige `fratrie`, `parent_enfant`, `cousins`, `jumeaux` et `sans_lien` ; `autre`, `imposteurs` et `parent_enfant_age_comparable` sont possibles. `relations_facultatives` ne peut contenir ni `fratrie`, ni `parent_enfant`, ni `sans_lien`.
- `plafonds_fnmr` exige `toutes` et accepte les tranches du rapport.
- `rappels_minimaux` et `budget` exigent au moins une clé.
- `denominateur_minimum` ne peut pas être inférieur à `cellule_minimale`.

### Annotations (`annotations.jsonl`)

```json
{"type": "entete", "format": "genealogiste-visages-annotations/1"}
{"type": "zone", "zone": "z0001", "photo": "p0001", "capture": "c0001", "famille": "f01", "personne": "i0001", "age": 34, "role": "reference", "cadre": [120, 80, 64, 80], "taille": "moyen", "pose": "face", "qualite": "bonne"}
{"type": "zone", "zone": "z0002", "photo": "p0002", "capture": "c0002", "famille": "f01", "personne": "i0002", "incertain": true, "role": "requete"}
{"type": "relation", "a": "i0001", "b": "i0002", "relation": "fratrie"}
```

| Champ d'une zone | Obligatoire | Valeur |
|---|---|---|
| `zone`, `photo`, `capture`, `famille` | oui | Pseudonymes. `capture` est commun aux copies, recadrages et clichés d'une même séance. |
| `personne` | non | Pseudonyme, ou `null` pour un visage non identifié. |
| `age` | non | Âge en années entières à la prise de vue. |
| `age_incertain` | non | `true` si la date du cliché ou l'âge est incertain. |
| `incertain` | non | `true` si l'identité reste douteuse après arbitrage. |
| `role` | non | `reference` (portrait de galerie) ou `requete`. Obligatoire pour une zone interrogée. |
| `cadre` | non | `[x, y, largeur, hauteur]` en pixels. Obligatoire pour la détection et pour l'accord entre lecteurs. |
| `taille`, `pose`, `qualite` | non | `petit`/`moyen`/`grand`, `face`/`trois_quarts`/`profil`, `bonne`/`moyenne`/`degradee`. |
| `prise_de_vue` | non | `[année de début, année de fin]`, bornes incluses : date du cliché, jamais celle de la numérisation. Sert au seul témoin « contexte seul ». |

Une ligne `relation` déclare la parenté de deux personnes : `fratrie`, `parent_enfant`, `cousins`, `jumeaux`, `autre` ou `sans_lien`. Sans déclaration, deux personnes d'une même famille sont classées `autre` et deux personnes de familles différentes `sans_lien`. Les témoins non apparentés doivent être appariés en âge et en qualité lors de la constitution du corpus : le lanceur ne le vérifie pas.

Une ligne `personne`, facultative, date une personne ayant au moins une zone, pour le témoin « contexte seul » :

```json
{"type": "personne", "personne": "i0001", "naissance": [1871, 1872], "deces": [1940, 1940]}
```

`naissance` et `deces` sont des intervalles d'années, tous deux facultatifs. Ces dates et `prise_de_vue` facilitent la réidentification : ne les renseigner que si ce témoin est voulu. Elles ne paraissent ni dans les fichiers de scores, ni dans le rapport. Un fichier sans ces champs reste valide.

### Correspondance des photographies (`correspondance.jsonl`)

Table privée (mode 600) lue par le seul banc. Elle relie chaque pseudonyme de photographie à un fichier, par un chemin relatif à la racine donnée par `--racine-photos`.

```json
{"type": "entete", "format": "genealogiste-visages-correspondance/1"}
{"type": "photo", "photo": "p0001", "fichier": "albums/a/0001.jpg", "sha256": "…"}
```

- `photo` : pseudonyme présent dans les annotations, une ligne au plus par photographie et par fichier.
- `fichier` : chemin relatif normalisé, avec `/` pour séparateur. Sont refusés : URL et tout préfixe `schéma:`, chemin absolu, `~`, `..`, barre oblique inverse, caractère non imprimable. Un lien symbolique menant hors de la racine est refusé à la lecture.
- `sha256` : facultatif ; s'il est présent, le fichier doit avoir exactement cette empreinte.

Toute photographie des lots traités doit y figurer. Les erreurs ne citent que le numéro de ligne.

### Scores (`scores-<moteur>.jsonl`)

```json
{"type": "entete", "format": "genealogiste-visages-scores/1", "moteur": "yunet-sface", "temoin": false, "version": "4.x", "empreinte_modele": "…", "pretraitement": "aucun", "dimension": 128}
{"type": "paire", "a": "z0001", "b": "z0007", "score": 0.42}
{"type": "paire", "a": "z0001", "b": "z0009", "score": null}
{"type": "requete", "zone": "z0007", "taille_galerie": 50, "presente": true, "candidats": [{"personne": "i0001", "score": 0.61}, {"personne": "i0004", "score": 0.33}]}
{"type": "detection", "photo": "p0001", "cadres": [[118, 79, 66, 82]]}
{"type": "groupes", "ordre": "ordre-1", "groupes": [["z0007", "z0011"], ["z0012"]]}
{"type": "cout", "cpu": "modèle du processeur", "fils": 4, "gpu": false, "resolution": "1600 px", "photos": 200, "secondes_a_froid": 3.0, "mediane_secondes_par_photo": 0.8, "p95_secondes_par_photo": 1.5, "debit_photos_par_seconde": 1.1, "pic_ram_mo": 700, "octets_pour_1000_visages": 600000, "secondes_reindexation": 240}
```

- En-tête : `moteur` (lettres, chiffres, `.`, `_`, `+`, `-`) et `temoin` sont obligatoires ; `version`, `empreinte_modele`, `pretraitement`, `configuration` et `dimension` décrivent l'espace de représentation et sont recopiés dans le rapport. N'y mettre aucune information sur le corpus.
- `paire` : score brut dans [-1, 1], ou `null` en cas d'échec. Les deux zones appartiennent au même lot et à des prises de vue différentes.
- `requete` : candidats classés par score décroissant, une ligne par personne de la galerie, au moins cinq quand la galerie le permet (le rang 5 et la marge en dépendent). `presente` indique si l'identité annotée figure dans la galerie complète. Le lanceur applique lui-même seuil et marge, selon la même règle que `visages.retenir_candidat`. Pour faire varier la taille de galerie, fournir plusieurs lignes par zone avec des `taille_galerie` différentes ; les critères de la règle portent sur `taille_galerie_reference`.
- `detection` : cadres prédits pour une photographie du lot de test dont toutes les zones annotées portent un `cadre`.
- `groupes` : une partition des zones identifiées du lot de test par ordre d'arrivée essayé ; les zones omises sont des isolés.
- `cout` : mesures relevées sur la machine de référence, sans GPU. Le banc ne renseigne pas `secondes_reindexation`.

## Limites connues

- Aucune mesure réelle n'existe. Les essais du dépôt vérifient le calcul sur des scores synthétiques, pas la qualité d'un moteur.
- Le banc n'a été essayé qu'avec un faux moteur et des images synthétiques : il n'a jamais tourné sur de vrais modèles ni sur un corpus réel, et ses coûts n'ont été relevés sur aucune machine.
- Le banc ne bride pas le nombre de fils des moteurs : `fils` est le nombre de cœurs logiques accordés au processus (le restreindre avec `taskset`). Le temps par photographie inclut le démarrage d'un processus isolé et le chargement des modèles. Le pic de mémoire est le plus grand de celui du banc et de ceux des processus isolés terminés. La taille pour 1 000 visages est une estimation des lignes chiffrées de l'index, hors surcoût SQLite.
- Un échec du processus isolé sur une photographie (bibliothèque absente, isolation indisponible, délai dépassé, plantage) arrête le banc au lieu d'être compté comme échec du moteur ; aucun point de reprise n'existe, puisque les vecteurs ne sont pas conservés.
- Le témoin « contexte seul » ne dit rien des paires : seuls ses rangs en galerie sont comparables à ceux d'un moteur. Le tirage des ex æquo fait de lui un plancher proche du hasard quand les dates discriminent peu.
- La stabilité du regroupement n'essaie que trois ordres d'arrivée.
- Le contrôle des quasi-doublons ne voit que les copies de l'image entière ; son écart toléré n'a été réglé sur aucune photographie réelle.
- Le temps de revue et le nombre de corrections humaines demandent une étude avec des utilisateurs et ne sont pas mesurés ici.
- La précision de détection ignore les photographies sans aucun visage annoté. Le regroupement n'a pas d'intervalle de confiance.
- L'appariement des témoins non apparentés, l'indépendance réelle des deux lecteurs et l'unicité du test final reposent sur la discipline des opérateurs.
- Le pic de mémoire vient de `resource.getrusage` (systèmes POSIX) et couvre toute la vie du processus mesuré.
- Le masquage des petites cellules réduit le risque de réidentification sans le supprimer.
