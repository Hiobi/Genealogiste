# Extensions GEDCOM 7 du plugin genealogiste

Déclarées dans `HEAD.SCHMA` ; ignorées sans perte par les logiciels qui ne les connaissent pas. `_ETIQUETTE`
n'y est déclarée que si l'arbre porte au moins une étiquette : un fichier sans étiquette reste identique, octet
pour octet, à celui des versions précédentes.

| Tag | Contexte | Valeur | Rôle |
|---|---|---|---|
| `_TYPE` | citation `SOUR`, enregistrement `SOUR` | `originale` \| `derivee` \| `composite` | nature de la source |
| `_INFO` | citation | `primaire` \| `secondaire` \| `indeterminee` | nature de l'information |
| `_PREUVE` | citation | `directe` (défaut, omis) \| `indirecte` \| `negative` | nature de la preuve |
| `_CONSULT` | citation | date ISO | date de consultation |
| `_VU` | citation | `original` \| `image` \| `transcription` \| `index` \| `non_vu` | ce qui a réellement été consulté (non vu : poids 0 ; index/transcription : traité comme dérivé) |
| `_SIGLE` | `REPO` | texte | sigle du dépôt (AD17, AN, SHD…) pour la citation normalisée |
| `_ORIG` | enregistrement `SOUR` | pointeur `@S…@` | source originale dont celle-ci dérive (indépendance) |
| `_URL` | enregistrement `SOUR` | URL | accès en ligne |
| `_ARK` | enregistrement `SOUR`, citation | `ark:/NAAN/nom[/qualificatif]` | identifiant pérenne : ressource (source, sans qualificatif) ou image / page (citation) |
| `_SOUR` | `FAM.CHIL` | structure de citation | preuve de la filiation (GEDCOM 7 n'autorise pas `SOUR` sous `CHIL`) |
| `_STAT` | événement, `NAME`, `FAM`, `FAM.CHIL` | `refute` \| `contradictoire` (+ `NOTE` justification) | statut **manuel** ; les autres statuts sont calculés |
| `_VIVANT` | `INDI` | `Y` \| `N` | forçage du statut vivant (RGPD) |
| `_EXCLU` | `INDI` | `Y` | marqueur d'exclusion « ne pas chercher, ne pas contacter » (`marquer_exclu`, motif dans l'historique seulement). Lecture protectrice : une balise présente vaut exclusion, sauf `N` écrit à la main ; plusieurs balises valent une seule, seule `Y` est réécrite. Déclarée dans `SCHMA` seulement si une personne la porte (un arbre sans exclusion garde le même en-tête) ; jamais écrite dans un export public |
| `_RESN` | enregistrements `SOUR` et `SNOTE`, citation `SOUR` | `PRIVACY` | marque « privé » là où GEDCOM 7 n'autorise pas `RESN` (standard, écrit sur `INDI`, `FAM`, événements et `OBJE`) ; un objet privé (Gramps `private`) n'est jamais publié |
| `_PAROISSE` | `PLAC` | texte | paroisse d'Ancien Régime correspondant au lieu |
| `_ETIQUETTE` | `INDI`, `FAM`, événement, citation `SOUR` (y compris `FAM.CHIL._SOUR`), enregistrements `SOUR`, `REPO`, `OBJE`, `SNOTE` | nom de l'étiquette (sensible à la casse) | étiquette (tag) de l'objet, une ligne par étiquette dans l'ordre ; correspond au `tag_list` de Gramps Web (#262, [opérations](operations.md#étiquettes-262)) |

Étiquettes : un nom en double sous un même objet est lu une fois ; une étiquette gérée par Genealogiste
(`Genealogiste:auto`, `Sosa:auto`, « Preuve : … ») n'entre jamais dans le modèle et reste un nœud non interprété
(conservé). Couleur et priorité des étiquettes de Gramps ne sont pas écrites dans le GEDCOM. Export 5.5.1 : écrite
comme les autres extensions ; export GeneWeb : omise, comme toutes les extensions.

Lieux : le code INSEE est stocké en `EXID` avec `TYPE http://id.insee.fr/geo/commune` (`_INSEE` en 5.5.1).
Export 5.5.1 : `UID` → `_UID`, calendriers en échappements `@#DJULIAN@` / `@#DFRENCH R@` / `@#DHEBREW@`.

## Dates Gramps (#272)

Valeur de `DATE` étendue pour ce que Gramps représente et que GEDCOM 7 n'exprime pas ; une date du modèle relue
par Genealogiste redonne exactement la date Gramps d'origine (table complète : [Gramps Web](gramps-web.md#dates-272)).
Aucune n'apparaît dans un arbre qui ne vient pas de Gramps : les fichiers existants ne changent pas. Ces formes
restent lisibles ; un logiciel qui ne les connaît pas les garde comme texte de date.

| Forme | Exemple | Sens (Gramps) |
|---|---|---|
| calendrier d'extension `_PERSIAN`, `_ISLAMIC`, `_SWEDISH` (`calendar` de GEDCOM 7 = `extTag`) | `_PERSIAN 12 FARVA 1300` | calendriers persan, islamique, suédois. Mois persans : `FARVA ORDIB KHORD TIR MORDA SHAHR MEHR ABAN AZAR DEY BAHMA ESFAN` ; islamiques : `MUHAR SAFAR RABIA RABIT JUMAA JUMAT RAJAB SHAAB RAMAD SHAWW DHUAQ DHUAH` ; suédois : `JAN` à `DEC` |
| qualité avant un qualificatif | `EST BEF 1850`, `CAL BET 1850 AND 1860` | qualité estimée / calculée combinée à avant, après, vers, depuis, jusqu'à, entre, de… à (GEDCOM 7 n'admet `EST`/`CAL` que seuls ; forme relue par l'import GEDCOM de Gramps) |
| double datation `AAAA/AA` | `JULIAN 12 FEB 1721/22` | année ancien style / nouveau style (syntaxe GEDCOM 5.5.1) ; l'année retenue est la seconde (1722), comme dans Gramps |
| nouvel an `(Mar1)`, `(Mar25)`, `(Sep1)`, `(M-J)` après la date | `12 FEB 1721 (Mar25)` | année commençant le 1er mars, le 25 mars, le 1er septembre ou au mois-jour donné (grégorien, julien, suédois) ; une phrase éventuelle suit : `1850 (Mar25) (texte)` |
| `?` pour un élément inconnu | `12 ? 1850`, `12 MAR ?`, `BET 1850 AND ?`, `JULIAN ?` | jour sans mois, année inconnue, bout de plage vide, date sans valeur portant un calendrier, un modificateur ou une qualité |
| date textuelle entre parenthèses | `(1850)`, `()` | texte d'une date textuelle de Gramps qui serait sinon relu comme une date (ou vide, ou aux espaces de bord) ; sans parenthèses dans tous les autres cas |

Phrase : `DATE 1850` + `PHRASE texte` (GEDCOM 7) est lu `1850 (texte)` et `DATE` + `PHRASE texte` seul `(texte)` ;
l'écriture GEDCOM 7 garde la chaîne du modèle. Export 5.5.1 : `B.C.` pour `BCE`, `@#DHEBREW@`, et une date
simple avec phrase en `INT 1850 (texte)`.

## Témoins, parrains, intervenants (`ASSO`, standard)

GEDCOM 7 : sous l'événement (ou l'individu) `ASSO @I12@` ou `ASSO @VOID@` + `PHRASE` (nom tel qu'écrit dans
l'acte), `ROLE WITN|GODP|CLERGY|OFFICIATOR|…` + `PHRASE` (détail : « Parrain, oncle paternel, 45 ans »),
citations `SOUR`. GEDCOM 5.5.1 (export `gedcom551`, vocabulaire GeneWeb) : `ASSO @I12@ / TYPE INDI /
RELA Witness|GODP|Civil officer|Religious officer|Informant|Attending|Mentioned|Other` sous l'événement,
`RELA GODF|GODM` au niveau de l'individu ; un intervenant sans fiche est écrit en note.

## Sépultures : classer une tombe, un relevé, un registre (#354)

Aucune extension nouvelle : les tags `_TYPE`, `_INFO`, `_VU` et `_ORIG` suffisent. Une sépulture **oriente
vers l'acte de décès, elle ne le remplace pas**.

| Ce qui est cité | `_TYPE` | `_INFO` | `_VU` | `_ORIG` | Poids |
|---|---|---|---|---|---|
| Tombe : inscription lue sur place ou sur une photo | `derivee` | `secondaire` (`indeterminee` si rien ne dit qui a fait graver) | `original` (sur place) ou `image` (photo) | | 1 |
| Relevé de cimetière, fiche d'un site (Geneanet, Find a Grave, BillionGraves, MemorialGenWeb…) | `derivee` | `secondaire` | `transcription` ou `index` | la source « tombe », si elle est citée aussi | 1, compté **une fois** avec la tombe |
| Fiche « Sépultures de guerre » (Mémoire des hommes) | `derivee` | `secondaire` | `index` | | 1 |
| Registre d'inhumation, acte de concession (mairie, archives) | `originale` | `primaire` pour l'inhumation, l'emplacement et l'acquéreur ; `secondaire` pour la date du décès et l'âge | `original` ou `image` | | 2 pour l'inhumation, 1 pour le décès |

Pourquoi une tombe est classée ainsi, avec les deux critères du plugin (« premier enregistrement ? »,
« l'informateur avait-il une connaissance directe du fait ? ») : l'inscription n'est pas le premier
enregistrement du décès (c'est l'acte), elle est souvent gravée des années après, parfois regravée ou complétée
lors d'une inhumation suivante, et ni son auteur ni sa date ne sont connus. Le registre d'inhumation, lui, est
tenu au moment de l'inhumation : il en est la source originale, à apprécier pièce par pièce.

Conséquences sur le [statut de preuve](../skills/methodologie-gps/SKILL.md) (calculé, `tests/test_sepultures.py`) :

- une tombe seule vaut 1 point : le fait reste une **hypothèse**. Elle ne confirme jamais seule une date, quelle
  que soit la façon dont elle a été vue ; ne jamais la saisir `originale` + `primaire` ;
- le relevé en ligne d'une tombe n'est pas une seconde source : créer la source du relevé avec `_ORIG` vers la
  source de la tombe (`ajouter_source` avec `original`), sinon les deux compteraient à tort pour deux sources
  indépendantes ;
- l'acte de décès (2 points) et la tombe (1 point) sont deux sources indépendantes : ensemble, le décès est
  **confirmé**. La tombe apporte surtout ce que l'acte ne dit pas : regroupement familial, nom d'épouse, commune
  où chercher ;
- une date gravée en désaccord avec l'acte est une contradiction à résoudre en faveur de l'acte (original,
  information primaire), la tombe restant citée ;
- sur une fiche en ligne, seule l'inscription photographiée ou relevée est classée comme ci-dessus ; les liens
  familiaux et la biographie saisis par un contributeur sont `composite` (piste, poids 0), comme un arbre en
  ligne ;
- un nom gravé sans date de décès peut être celui d'un conjoint survivant, gravé d'avance : ce n'est la preuve
  d'aucun décès, et aucune recherche externe ne doit porter sur une personne présumée vivante.

Les liens vers les sites de sépultures viennent de `liens_recherche` (clé `sepultures`, personne décédée
seulement) ; la piste du registre d'inhumation et de l'acte de concession vient de `prochaine_source`. Voir
[sites tiers](sites-tiers.md#sépultures-354) et [pièces](pieces.md#photo-de-tombe-354).

## Préservation

Toute sous-structure non interprétée (sous un événement, un nom, une citation, un lieu, un individu, une
famille, une source) est conservée et réécrite à l'identique ; les `SOUR` en texte libre (5.5.1) sont
convertis en enregistrements source.
