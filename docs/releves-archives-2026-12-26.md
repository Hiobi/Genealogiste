# Relevé des archives du 26 décembre 2026 : vérification anti-robot de la plateforme Naoned (#489)

Relevé fait depuis l'hôte de travail, qui est le VPS cible de #150 (serveur en centre de données). Il ne
contient que les faits de l'issue #489 et de la sonde passive du jour. Aucune recette réelle n'a été rejouée et
aucune recherche n'a été lancée : l'adresse du VPS a été refusée pendant les essais, qui ont été arrêtés.
Aucune donnée familiale n'a été utilisée. Aucun défi n'a été résolu ni contourné.

Le [relevé du 18 novembre 2026](releves-archives-2026-11-18.md) reste la dernière mesure de bout en bout
(recherche, navigation, image) sur ces services.

## Méthode

1. Sonde passive [`scripts/sonder_visionneuses.py`](../scripts/sonder_visionneuses.py) : une requête par service
   départemental sur `<site>/visualizer/api`, sans paramètre, 101 services.
2. Lecture de la page servie à la place de l'API, sans exécuter son script. La page est conservée, jeton
   neutralisé, dans `mcp/tests/fixtures/naoned_defi/verification.html`.
3. Quelques requêtes avec le User-Agent du plugin sur AD59 et AD14 (page d'accueil, API, `robots.txt`,
   `sitemap.xml`) : une quinzaine de requêtes en tout hors sonde, arrêtées dès l'escalade décrite plus bas.

## Résultat de la sonde

| Classe | Services | Détail |
|---|---|---|
| `naoned_api` (API servie normalement) | 2 | AD25, AD27 |
| Page HTML en HTTP 200 à la place de l'API | 15 | AD11, AD14, AD19, AD37, AD39, AD51, AD55, AD58, AD59, AD69, AD80, AD85, AD90, AD91, AD972 |
| `anubis` | 24 | AD01, AD02, AD05, AD07, AD12, AD16, AD17, AD31, AD33, AD34, AD41, AD42, AD48, AD57, AD63, AD67, AD70, AD74, AD76, AD79, AD86, AD89, AD93, AD95 |
| `redirection_js` | 20 | AD03, AD04, AD08, AD10, AD15, AD18, AD28, AD36, AD43, AD45, AD46, AD50, AD54, AD65, AD71, AD72, AD78, AD83, AD87, AD94 |
| `cloudflare` | 1 | AD60 (HTTP 403) |
| `injoignable` | 8 | AD06, AD13, AD26, AD32, AD62, AD82, AD973, AD976 |
| Autres réponses (`autre`) | 31 | HTTP 404 : 23 services ; HTTP 403 : AD23, AD40, AD2A, AD2B ; HTTP 400 : AD68 ; HTTP 500 : AD30 ; HTTP 502 : AD64 ; HTTP 503 : AD24 |

La sonde de ce jour ne connaissait pas la page de vérification : elle a rangé les quinze réponses HTML en
HTTP 200 dans la classe `autre`, qui compte donc 46 services dans son résultat brut. Depuis #489, elle les range
dans la classe `verification_naoned` quand la page porte la signature décrite ci-dessous.

Par rapport à la sonde du 18 novembre : `naoned_api` passe de 15 services (dont 13 essayés avec succès depuis
le VPS ce jour-là) à 2, Anubis de 22 à 24, les injoignables de 6 à 8
(AD973 et AD976 s'ajoutent), les redirections JavaScript restent à 20 et Cloudflare à 1.

## Services passés derrière la vérification

Onze services de la plateforme Naoned / Mnesys, classés `naoned_api` le 18 novembre, servent désormais la page
de vérification à la place de leur API : **AD14, AD19, AD39, AD51, AD55, AD58, AD59, AD69, AD90, AD91, AD972**.
AD25 et AD27 répondent encore comme avant (HTTP 400, « Unable to handle this request », signature de l'API).

AD37 et AD80, classés `naoned_api` le 18 novembre, répondent eux aussi par une page HTML en HTTP 200, de même
qu'AD11 et AD85. Le résultat de la sonde ne conserve pas le corps des réponses : rien ne permet ici d'affirmer
que ces quatre services servent la même page. Ils ne sont pas modifiés dans le référentiel et restent à
qualifier.

## Page de vérification

| Élément | Constat |
|---|---|
| Réponse | HTTP 200, `text/html`, à la place de `/visualizer/api` |
| Titre | Balise de titre « Vérification… » ; intertitre « Vérification de votre navigateur… » |
| Texte | « Cela prend en général moins de deux secondes. » ; « Cette vérification protège le site contre les robots. Elle est faite en général une fois par jour. » |
| Script | Preuve de travail SHA-256 sur un jeton fourni par le serveur (empreinte commençant par deux octets nuls), déposée dans le cookie `js_challenge_pow` pour 24 heures, puis rechargement de la page ; compteur d'essais `js_challenge_tries` en stockage de session |
| Sans JavaScript | « JavaScript est requis pour accéder à ce site. » |

## User-Agent du plugin

Le User-Agent qui nomme le plugin (`genealogiste-mcp/0.44.0 (plugin Claude Code; …)`) reçoit un HTTP 403 à
corps vide dès la première requête, page d'accueil et API comprises, sur AD59 (derrière Cloudflare) et sur AD14
(sans Cloudflare). `robots.txt` et `sitemap.xml` restent servis en HTTP 200.

Après quelques réponses 403, la même adresse reçoit aussi un 403 avec l'en-tête de la sonde, qui obtenait la
page de vérification quelques minutes plus tôt. La cause n'est pas établie : filtre sur l'en-tête, bannissement
de l'adresse, ou les deux. Les essais ont été arrêtés à ce point.

Le `robots.txt` d'AD59 et d'AD14 contient `Disallow: /private/`, `/oai-pmh` et `/user/`, et rien sur l'accès
automatisé aux autres chemins.

## Conséquences portées dans le plugin

- **Détection** (`http._protection`) : la page est reconnue par trois marqueurs réunis dans un même script
  (`js_challenge_pow=`, `js_challenge_tries`, `document.cookie`), en HTTP 200, 403 ou 503, sous le nom
  « preuve de travail Naoned ». Le statut devient `bloque_antirobot`, avec coupe-circuit, exclusion en cas de
  récidive et champ `suite`. Un 403 à corps vide est rattaché à cette protection seulement sur un hôte dont le
  référentiel la déclare, ou sur lequel la page a été observée depuis moins de trente jours.
- **Référentiel** (`archives_fr.json`) : `visionneuse_acces.protection` vaut `preuve_de_travail` pour les onze
  services, avec `protection_releve_le` 2026-12-26 et `protection_reference` = leur `/visualizer/api`. Pour AD59,
  la valeur précédente `cloudflare_hcaptcha` (relevé du 2026-11-09) n'a pas été remesurée : `protection_note`
  rappelle que le service reste derrière Cloudflare.
- **Accès depuis le VPS** (`recettes_archives.json`, champ `acces_vps` d'`archives_service`) : `defi` pour les
  onze services, d'après la sonde et non d'après une recette rejouée, ce que le détail de la mesure précise.
  La dernière réussite reste celle du 18 novembre.
- **Recette planifiée** (#446) : un service en vérification donne le résultat `protection` (verdict `defi`), et
  la recette du service est ignorée au lieu d'échouer.

La conduite à tenir est décrite dans l'[ADR 0001](adr/0001-defis-anti-robot.md) : le plugin ne résout aucun
défi et ne modifie pas son User-Agent ; la consultation passe par l'utilisateur, et un accès déclaré est demandé
à l'éditeur et au service ([projet de courrier](adr/0001-annexe-demande-acces.md)).

## Limites

Relevé ponctuel, depuis une seule adresse de centre de données. Il ne dit pas ce que voit un navigateur
ordinaire depuis une connexion résidentielle : cette mesure, déjà demandée dans #150, reste à faire (la
vérification passe-t-elle en deux secondes comme annoncé ?). Les formulaires de recherche et les images n'ont
pas été essayés ce jour. `verifie_le` n'est pas modifié.
