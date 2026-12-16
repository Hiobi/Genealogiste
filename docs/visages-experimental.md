# Expérimentation locale sur les visages

Les modules de reconnaissance constituent un socle expérimental, accessible par des lanceurs locaux. Deux outils MCP, soumis à l'accord de l'utilisateur à chaque appel, permettent en plus à l'assistant de lancer une comparaison ou une suggestion (voir « Reconnaissance à la demande de l'assistant ») ; l'indexation, les décisions d'identité et le rattachement à l'arbre ne passent que par les lanceurs. La revue affiche une zone et ses candidats, recueille une décision individuelle puis peut préparer un rattachement en mode fichier ou Gramps Web, soumis à un accord distinct. Les limites de sécurité et d'exploitation décrites ci-dessous restent à prendre en compte. Ne pas utiliser ces composants sur des albums personnels avant une évaluation sur corpus autorisé et une vérification des conditions d'accès et de conservation adaptées à l'usage.

La fenêtre utilise Tkinter et nécessite un affichage X11 local de confiance. Les adresses d'affichage TCP, notamment les transferts SSH usuels, sont refusées. Le lanceur `genealogiste-visages` relie l'analyse à la revue. Il prend en charge le backend fichier et, après accord explicite sur la destination, un instantané Gramps Web conservé en mémoire. L'analyse des images reste effectuée dans le processus local isolé.

L'analyse et la purge refusent de s'exécuter lorsque `GENEALOGISTE_ECRITURE=interdite`, car elles modifient des fichiers privés. Le rattachement applique également ce réglage.

Le lanceur demande un répertoire privé existant hors de l'arbre et des pièces, un chemin distinct pour la clé, les chemins locaux des deux modèles, l'identifiant du média ainsi que les seuils expérimentaux. Il peut créer la clé après confirmation si aucun registre de cet arbre n'existe. La clé doit être conservée séparément du registre. L'identifiant de l'index dépend du chemin absolu de l'arbre, un déplacement demande une migration manuelle. L'utilisateur doit choisir un emplacement hors des dossiers synchronisés et des sauvegardes ordinaires.

```sh
genealogiste-visages --media O1 --yunet /chemin/yunet.onnx --sface /chemin/sface.onnx \
  --registre /chemin/prive --cle /chemin/cle --seuil 0.8 --marge 0.1
```

Les valeurs de cet exemple servent uniquement à illustrer la syntaxe. Elles ne constituent pas des seuils validés. Ajouter `--personne I1` pour chaque personne déjà connue sur le cliché. Le lanceur demande les droits et le périmètre des personnes inconnues avant l'analyse. La revue peut corriger un cadre : le score calculé pour l'ancien cadre n'est jamais réutilisé. Le bouton « Recalculer pour ce cadre » relance le calcul local isolé sur le cadre corrigé, puis présente de nouveau la zone avec ses candidats. Sans recalcul, ou si le moteur ne parvient pas à aligner le cadre, seule l'identification manuelle reste possible et la zone ne sert pas de référence de comparaison. Une identité acceptée sur le cadre corrigé révoque celles du cadre initial et retire son vecteur de l'index. Quand le registre refuse une décision (autre identité déjà acceptée sur la zone, personne déjà placée ailleurs sur le cliché), la fenêtre revient une fois avec le motif ; un second refus d'affilée interrompt la revue, les décisions déjà enregistrées sont conservées.

YuNet ne détecte plus un visage qui dépasse quelques centaines de points : un portrait serré numérisé en haute définition lui échappait entièrement (constaté sur un fonds réel, puis reproduit sur un portrait du domaine public agrandi). La détection est donc faite sur la photographie entière puis sur des copies réduites à 1 280, 640 et 320 points de grand côté ; les détections d'un même visage sont fusionnées et ramenées aux coordonnées d'origine. Les vecteurs calculés avant ce changement sont ignorés et recalculés. Le seuil de confiance du détecteur (0,9) reste fixe : un visage flou, de profil ou très abîmé peut encore manquer, et se rattrape par `--ajouter`.

Pour étudier dlib, remplacer les deux options de modèles par `--moteur dlib --dlib-reperes /chemin/reperes.dat --dlib-reseau /chemin/resnet.dat` et installer l'option `visages-dlib`. Les deux adaptateurs utilisent ici la similarité cosinus et requièrent un étalonnage distinct. Les seuils publiés pour la distance euclidienne de dlib ne s'appliquent pas directement à ces scores. Le détecteur HOG de dlib ne fournit pas de confiance dans ce parcours.

Les options `--annee-min` et `--annee-max` définissent ensemble un intervalle de prise de vue. Les alertes liées à la naissance ou au décès sont présentées séparément des similarités. Ne pas utiliser la date de numérisation comme date de prise de vue.

L'option `--masquer X,Y,L,H`, répétable, masque des rectangles avant la détection et l'extraction. Les coordonnées sont exprimées en pixels après correction de l'orientation EXIF. Tout visage détecté chevauchant un masque est écarté de l'extraction. Les masques portent sur une copie en mémoire et ne modifient jamais le fichier original.

L'option `--ajouter X,Y,L,H`, répétable et dans les mêmes coordonnées, ajoute un visage que le détecteur a manqué. Le cadre est présenté à la suite des visages détectés. Avec dlib, les repères sont calculés directement sur le rectangle. Avec YuNet et SFace, l'alignement exige des repères : le détecteur est relancé sur le voisinage du cadre (la moitié du cadre de chaque côté) et le vecteur n'est calculé que si un visage y recouvre suffisamment le cadre tracé (intersection sur union d'au moins 0,3, valeur de construction non étalonnée). À défaut, le lanceur l'annonce et la zone n'admet qu'une identification manuelle. Un cadre chevauchant un masque n'est jamais extrait. Le vecteur d'un cadre tracé à la main appartient au même espace que les autres, mais son cadrage diffère de celui d'une détection automatique : l'effet sur les scores n'a pas été mesuré.

L'option `--groupes` ouvre la revue des groupes de visages inconnus pour le modèle actif. Le paramètre `--minimum-groupe` fixe le nombre minimal de voisins, visage lui-même compris. La fenêtre accepte au plus 30 visages par groupe. L'exclusion d'un visage est conservée dans le registre et prise en compte aux regroupements ultérieurs. Les zones de la même photographie ne sont pas regroupées ensemble. Aucun nom n'est propagé aux autres visages du groupe.

Le rattachement prépare un diff par le mécanisme de propositions existant et le présente dans une fenêtre locale. L'accord sur ce diff est distinct de la revue. Le jeton est refusé si l'arbre, la photographie, sa résolution locale ou le registre des décisions ont changé. Git s'exécute dans un processus isolé du réseau, sans hooks et sans push. Les notes ne sont pas régénérées par ce parcours. L'application par `visages_rattachement.appliquer_rattachement` enregistre ensuite la référence du commit dans le registre. Si cette dernière écriture échoue, le résultat signale que le commit existe déjà. Le serveur MCP habituel refuse ce jeton lorsque son processus Git n'est pas isolé. Purger les calculs ou le registre ne retire pas un lien ni les données déjà présentes dans l'historique Git. Une correction de l'arbre exige une nouvelle proposition.

En mode Gramps Web, le lanceur affiche l'adresse, le compte et les effets prévus avant de demander l'accord pour lire la base. Aucun original n'est envoyé sans l'accord décrit plus bas. Il présente ensuite localement le diff et demande un accord distinct pour la transaction. L'objet média doit déjà exister sur le serveur, être non privé, et sa somme enregistrée doit correspondre au fichier local. Ce parcours n'envoie aucun vecteur. Il désactive les notes, tâches, protections et miroir Git automatiques pour la transaction. Le serveur peut rendre les liens visibles selon ses droits et ses réglages de confidentialité. Le journal local de transactions conserve les objets et liens modifiés, y compris les noms existants. En cas de réponse interrompue, la transaction peut être d'état indéterminé et ne doit pas être rejouée sans vérification. La référence de transaction est inscrite dans le registre chiffré après succès.

### Présence de l'original sur le serveur

Avant la proposition, puis de nouveau juste avant la transaction, le fichier du média est relu sur le serveur (`GET /api/media/{handle}/file`) et comparé à la photographie revue, par taille et SHA-256. Le contenu relu n'est ni écrit sur disque ni conservé. La somme MD5 enregistrée dans l'objet ne suffit pas : un arbre importé sans ses médias porte les sommes sans les fichiers. Quatre situations sont distinguées.

| Situation constatée | Suite |
| --- | --- |
| Fichier relu identique octet pour octet | Rattachement possible, aucun envoi. |
| Objet et somme corrects, fichier absent (404) | Envoi possible après un accord explicite distinct, voir ci-dessous. |
| Fichier présent mais différent, somme enregistrée différente | Refus. Aucun remplacement n'est proposé par ce parcours. |
| Somme vide, redirection, erreur ou lecture plus longue que le fichier local | Refus : la présence n'est pas établie. Un média sans somme se transfère avec `gramps_envoyer_medias`, qui modifie l'objet média. |

La liste `GET /api/media/?filemissing=1` n'est pas utilisée : sur l'API 3.25.1 elle citait encore un média dont le fichier venait d'être déposé.

### Envoi explicite d'un original absent

Lorsque le fichier est absent, le lanceur affiche le média, sa taille et la destination, puis demande de saisir `ENVOYER`. Sans cette saisie, aucune proposition n'est créée. Le diff présenté ensuite porte en tête la mention « ENVOI DE L'ORIGINAL », et rien n'est transmis avant l'accord sur ce diff. L'envoi a lieu à l'application, après le recontrôle de l'arbre, des décisions et de la photographie, et avant la transaction.

L'envoi utilise `PUT /api/media/{handle}/file?uploadmissing=1` avec `If-Match` égal à la somme enregistrée. Comportement relevé sur un Gramps Web jetable (images plancher, épinglée et plafond de `compatibilite-gramps.json`) et vérifié par `make test-gramps-visages` :

- contenu de somme différente : 409, rien n'est écrit ;
- fichier déjà présent : 409, le fichier existant est conservé ;
- objet modifié entre-temps : 412 ;
- chemin enregistré absolu ou sortant du dossier des médias : 403 ;
- succès : le fichier est rangé sous le chemin déjà enregistré, l'objet média n'est pas modifié (chemin, somme et date de modification inchangés).

Le client refuse en outre, avant toute requête, un contenu dont la somme MD5 diffère de la somme enregistrée, et n'utilise jamais l'envoi ordinaire, qui remplace chemin et somme. La requête n'est jamais rejouée. Après le dépôt, le fichier est relu et comparé ; la transaction n'est envoyée que s'il est identique.

En cas d'échec, le jeton est consommé et aucune transaction n'est envoyée. Si la réponse à l'envoi est perdue, le fichier peut être présent ou non : relancer le parcours, qui relit le serveur et n'envoie rien si le fichier s'y trouve. Si l'original a été déposé puis que la transaction échoue, le message l'indique : le fichier reste sur le serveur, sans nouveau lien. Le journal local des transactions consigne l'envoi sous l'identifiant de la transaction (média, somme MD5, taille, état), y compris lorsque la transaction est refusée ensuite. Le registre chiffré garde la référence de cette transaction.

L'annulation de la transaction retire les liens, pas le fichier. L'API de Gramps Web ne permet pas de retirer un fichier en conservant l'objet média : la suppression d'un original envoyé par erreur relève de l'administration du serveur. Sa visibilité suit les droits du serveur et le statut privé de l'objet média.

La recette `make test-gramps-visages` démarre un Gramps Web jetable pour des images et un arbre synthétiques, exerce les deux cas (original déjà présent, original absent puis envoyé), puis supprime les ressources créées. `GW_VISAGES_PORT` permet de choisir un port libre, `GRAMPSWEB_IMAGE` une autre image de la matrice.

Les fenêtres peuvent être exercées avec des données synthétiques sur un affichage X11 local disposant de Tkinter : `GENEALOGISTE_TEST_TK=1 uv --directory mcp run pytest tests/test_visages_interface_graphique.py`. Ces tests actionnent les boutons ; ils ne constituent pas une évaluation ergonomique.

L'option Python `visages` installe OpenCV, NumPy et cryptography. Les modèles ne sont ni inclus ni téléchargés automatiquement. Un essai manuel utilise les fichiers YuNet et SFace issus d'OpenCV Zoo, avec leurs licences respectives MIT et Apache 2.0. Il faut relever leur origine, leur version et leur empreinte SHA-256 avant de les charger, puis vérifier les droits et les notices des fichiers exacts.

Les fichiers suivants ont été utilisés pour l'essai sur une image synthétique. L'adaptateur refuse toute autre empreinte. Le code OpenCV est sous Apache 2.0. Les licences ci-dessous concernent les fichiers de modèles, séparément du code. Leur empreinte permet de repérer une modification du fichier testé.

| Fichier | SHA-256 | Licence du modèle |
| --- | --- | --- |
| [YuNet 2023mar](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` | [MIT](https://github.com/opencv/opencv_zoo/blob/main/models/face_detection_yunet/LICENSE) |
| [SFace 2021dec](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface) | `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79` | [Apache 2.0](https://github.com/opencv/opencv_zoo/blob/main/models/face_recognition_sface/LICENSE) |
| [dlib, cinq repères](https://github.com/davisking/dlib-models) | `c4b1e9804792707d3a405c2c16a80a20269e6675021f64a41d30fffafbc41888` | [CC0](https://github.com/davisking/dlib-models/blob/master/README.md) |
| [dlib ResNet v1](https://github.com/davisking/dlib-models) | `55533b28a95800a551ba546ba62fe69625c7e95a7061c338adffead08719da30` | [CC0](https://github.com/davisking/dlib-models/blob/master/README.md) |
| [ArcFace `w600k_r50.onnx`](https://github.com/deepinsight/insightface/tree/master/model_zoo) (paquet InsightFace « buffalo_l ») | `4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43` | [recherche non commerciale uniquement](https://github.com/deepinsight/insightface/tree/master/model_zoo) |

Les empreintes dlib portent sur les fichiers décompressés. Le code [dlib est sous Boost Software License 1.0](https://dlib.net/license.html), distincte des licences de ses modèles. Le modèle dlib à 68 repères n'est pas utilisé. L'option Python `visages-dlib` installe le paquet officiel `dlib`, dont la compilation peut nécessiter CMake et un compilateur C++. Elle n'est pas nécessaire pour OpenCV.

Pour étudier ArcFace, installer l'option `visages-arcface` (OpenCV, NumPy, cryptography et ONNX Runtime, sans compilation) et lancer `--moteur arcface --yunet /chemin/yunet.onnx --arcface /chemin/w600k_r50.onnx` ; le banc et la comparaison exploratoire prennent `--moteur arcface --detection … --reconnaissance …`. YuNet détecte le visage et ses cinq repères, le visage est aligné sur 112 × 112 points puis décrit par un vecteur de 512 dimensions, sur processeur uniquement. Ce réseau, entraîné sur un jeu bien plus vaste que SFace, obtient de meilleurs résultats sur les bancs publics de photographies récentes ; rien n'établit son comportement sur des tirages anciens, des écarts d'âge ou des personnes apparentées, et son seuil reste à étalonner comme les autres. Le code d'InsightFace est sous licence MIT, mais ses poids sont réservés à la recherche non commerciale : le plugin ne les distribue pas, et il appartient à l'utilisateur de vérifier que son usage y entre. Seul le fichier de reconnaissance du paquet est employé ; son détecteur ne l'est pas. AdaFace, plus adapté en principe aux images dégradées, n'est pas pris en charge : il n'en existe pas de fichier ONNX officiel dont l'empreinte puisse figurer au manifeste.

Un essai de bon fonctionnement, sur un unique portrait du domaine public, a donné avec ce moteur des similarités de 0,85 à 0,96 entre l'original et ses copies tournée, réduite ou passée en gris, et 0,00 avec des repères volontairement inversés : l'alignement est correctement câblé. Ce n'est pas une mesure de qualité.

Une fois les dépendances placées dans le cache `uv`, `uv --directory mcp sync --locked --offline --extra visages` les installe sans accès au réseau. Pour exécuter les essais facultatifs avec les fichiers locaux, définir `GENEALOGISTE_TEST_YUNET` et `GENEALOGISTE_TEST_SFACE` sur leurs chemins et lancer `uv --directory mcp run --locked --offline --extra visages pytest tests/test_visages_processus.py` (pour ArcFace : `GENEALOGISTE_TEST_YUNET` et `GENEALOGISTE_TEST_ARCFACE`, option `visages-arcface`, `tests/test_visages_arcface.py`). Ces essais construisent une image synthétique et ne fournissent aucune mesure de précision sur des visages réels.

Le processus de calcul crée un espace réseau Linux isolé avant le démarrage de Python, puis emploie libseccomp pour refuser les sockets et les appels io_uring. Il échoue si ces protections ne peuvent pas être activées. Elles ne constituent pas un confinement du système de fichiers et ne protègent pas contre un programme local malveillant. La vérification des droits sur les fichiers et sur les personnes reste nécessaire avant tout calcul. Aucune isolation équivalente n'est encore disponible sur les autres plateformes.

Le registre expérimental chiffre les décisions avec une clé Fernet fournie par l'appelant. Un index SQLite distinct chiffre les vecteurs avant de les écrire et invalide les lectures lorsque l'espace du modèle change. Le répertoire doit être privé et situé hors dépôt, synchronisation et sauvegardes ordinaires. La gestion et la sauvegarde de la clé restent à la charge de l'appelant. Sa perte rend les données illisibles. La purge est toujours une commande explicite : la durée de conservation se fixe à l'appel (`--expire JOURS`, voir ci-dessous), rien n'est supprimé en arrière-plan. Elle ne garantit pas la destruction des copies précédentes, instantanés ou sauvegardes. Le verrouillage du registre utilise `fcntl` et nécessite un système compatible POSIX.

La commande `genealogiste-visages-purger` accepte `--registre`, `--cle` et une portée parmi `--visage`, `--personne`, `--photo FICHIER`, `--fonds DOSSIER`, `--expire JOURS` et `--tout`. La saisie de `PURGER` est demandée avant toute suppression. La purge d'une personne efface les vecteurs associés aux zones présentes dans ses décisions et peut aussi effacer un vecteur partagé avec une autre décision. Aucune portée ne modifie l'arbre, ne le charge ni n'ouvre de connexion : la commande vaut pour les deux backends et n'affiche que des nombres de suppressions.

`--fonds DOSSIER` calcule localement le SHA-256 de chaque fichier régulier du dossier et de ses sous-dossiers, puis efface les décisions prises sur ces photographies, les vecteurs calculés sur elles (tous modèles confondus) et les exclusions de rapprochement de leurs zones. Les photographies sont reconnues par leur contenu, pas par leur chemin : une copie rangée ailleurs désigne le même cliché, un fichier retouché ou réenregistré ne le désigne plus. Les liens symboliques, fichiers ou dossiers, ne sont pas suivis. Un fichier illisible est compté et ignoré, ses données éventuelles restent en place. Un dossier vide ou sans donnée correspondante est signalé sans erreur. `--photo FICHIER` applique la même purge à un seul fichier.

`--expire JOURS` (au moins 1) efface les vecteurs calculés depuis plus longtemps que cette durée, d'après la date de calcul chiffrée avec chaque vecteur. Un vecteur sans date exploitable, notamment calculé avant l'introduction de cette date, est tenu pour expiré : il se recalcule depuis la photographie. Un portrait de référence dont le vecteur a expiré ne sert plus aux comparaisons tant que son cliché n'a pas été analysé de nouveau. Les décisions sont conservées, sauf avec `--avec-decisions`, qui retire les historiques (une zone, une personne) dont toutes les décisions sont plus anciennes que la durée. Un historique part en entier ou reste en entier, car en retirer une partie changerait la décision active. Un historique qui porte une référence de commit ou de transaction n'expire jamais : il est la seule trace locale d'un lien écrit dans l'arbre et de la référence qui permet de l'annuler ; seule une portée explicite (`--visage`, `--personne`, `--photo`, `--fonds`, `--tout`) le retire. Un refus expiré n'est plus opposé au candidat, qui peut être présenté de nouveau. Les exclusions de rapprochement ne sont pas datées et ne sont pas touchées par `--expire`.

### Lancement des commandes

Les lanceurs ne sont pas installés dans le `PATH` : depuis la racine du dépôt, les préfixer par `uv --directory mcp run --extra visages` (ou `--extra visages-dlib`), par exemple `uv --directory mcp run --extra visages genealogiste-visages-comparer …`. Aucun lanceur n'est exposé par une commande du plugin, et aucun ne doit être lancé par un assistant : leurs sorties resteraient dans une conversation transmise à un service distant, sans l'accord que demandent les deux outils MCP décrits plus bas.

### Comparaison exploratoire de quelques photographies

`genealogiste-visages-comparer` affiche les similarités brutes entre les visages de 2 à 12 photographies locales, pour se faire une idée du comportement d'un moteur avant toute revue :

```sh
genealogiste-visages-comparer --detection /chemin/yunet.onnx --reconnaissance /chemin/sface.onnx \
  portrait-1950.jpg portrait-1967.jpg groupe.jpg
```

La commande demande d'abord de confirmer les droits sur toutes les personnes des clichés, vivants compris. Les vecteurs sont calculés dans le même processus isolé du réseau que la revue, avec les mêmes modèles vérifiés par empreinte (`--moteur dlib` pour dlib). Elle n'emploie ni registre, ni index, ni clé, ne lit pas l'arbre et n'écrit rien : vecteurs et scores disparaissent à la fin de la commande. Elle exige un terminal interactif et refuse toute redirection, pour que les scores ne soient ni conservés dans un fichier ni lus par un autre programme.

Sont affichés : le nombre de visages détectés par photographie, le cadre de chaque visage, puis la similarité cosinus de chaque paire de visages pris sur deux photographies différentes, de la plus forte à la plus faible. `--meme-photo` ajoute les paires internes à un cliché, utiles comme repère de personnes différentes. Deux fichiers qui semblent être des copies d'une même image sont signalés et leurs scores marqués `*`, car ils ne disent rien de la ressemblance de deux prises de vue.

Aucun seuil n'est appliqué et aucun verdict n'est rendu. Les scores ne sont pas étalonnés : ils baissent avec l'écart d'âge, la pose et la qualité du tirage, montent entre apparentés, et quelques paires ne constituent pas une mesure. Cette commande ne remplace ni la revue, ni le protocole d'évaluation, et ses scores ne doivent pas servir à fixer `--seuil`.

### Reconnaissance à la demande de l'assistant

Trois outils du serveur MCP laissent l'assistant lancer la reconnaissance quand l'utilisateur la demande dans la conversation :

| Outil | Rôle |
|---|---|
| `visages_comparer` | similarités brutes entre les visages de 2 à 12 photographies locales, comme `genealogiste-visages-comparer` |
| `visages_comparer_dossier` | visages les plus proches entre toutes les images d'un dossier (200 au plus), en un seul appel |
| `visages_suggerer` | pour chaque visage d'une photographie, ou de chacune d'une liste de 200 au plus, personnes de l'arbre les plus proches parmi les portraits déjà identifiés par le relecteur |

**Ce qui quitte le poste.** La réponse d'un outil MCP est lue par l'assistant, donc transmise au fournisseur du modèle de langage : similarités, cadres des visages, noms des fichiers et, pour la suggestion, identifiants des personnes candidates. Ce sont des données biométriques dérivées. Les vecteurs et les images ne sont jamais renvoyés. C'est la différence avec les lanceurs, dont les scores restent à l'écran. Pour garder les scores sur le poste, utiliser les lanceurs et laisser ces outils non configurés.

**Accord à chaque appel.** Les trois outils sont classés « écriture » dans le catalogue : Claude Code demande l'accord avant chaque exécution et montre les photographies demandées. L'outil exige en plus `droits_confirmes=true`, que l'assistant ne doit passer qu'après avoir demandé à l'utilisateur s'il a les droits sur toutes les personnes photographiées, vivants compris. Ils sont refusés avec `GENEALOGISTE_ECRITURE=interdite` et dans le profil de campagne sans surveillance.

**Ce qui ne change pas.** Le calcul se fait dans le même processus isolé du réseau, avec les mêmes modèles vérifiés par empreinte. Rien n'est écrit : ni vecteur, ni score, ni décision, ni index. Les photographies sont des fichiers des répertoires de médias et de pièces configurés, jamais un chemin extérieur ni une adresse distante. Aucun seuil n'est appliqué et aucun verdict n'est rendu ; chaque réponse rappelle que les scores ne sont pas étalonnés et qu'une identité ne se conclut pas sur un score. Indexer une photographie, enregistrer une décision, rattacher un média à l'arbre, purger et révoquer restent des gestes du relecteur par les lanceurs.

**Lots.** Un appel vaut un accord, quel que soit le nombre de photographies : pour un fonds entier, `visages_comparer_dossier` prend un dossier (`recursif=true` pour ses sous-dossiers) et `visages_suggerer` une liste (`photos`). Le dossier est désigné dans la demande d'accord ; ses fichiers n'y sont pas énumérés. Le tableau complet des similarités, qui croît comme le carré du nombre de visages, n'est pas renvoyé : seulement les `paires` plus fortes similarités entre deux photographies (50 par défaut, 200 au plus, `paires_total` donne le nombre réel) et, pour chaque visage, ses `voisins` les plus proches (3 par défaut, 10 au plus). Aucun regroupement n'est proposé : un groupe supposerait un seuil, et aucun n'est validé. Le voisin le plus proche n'est que le moins éloigné du dossier. Les copies d'une même image sont listées et leurs paires écartées ; un fichier illisible est signalé dans `ignorees` sans arrêter le lot. Fichiers cachés et liens symboliques sont ignorés. Compter quelques secondes par image : le modèle est rechargé pour chacune dans un nouveau processus isolé.

**Suggestion.** `visages_suggerer` lit le registre et l'index constitués par `genealogiste-visages` (backend fichier seulement). La galerie ne contient que les portraits dont l'identité acceptée est toujours en vigueur, hors personnes présumées vivantes ou privées, et dont l'original n'a pas changé ; les refus enregistrés sur la zone examinée sont respectés. Le premier candidat n'est que le moins éloigné de cette galerie : la personne cherchée peut en être absente. La photographie examinée n'est pas indexée.

**Configuration.** L'assistant ne choisit ni le moteur ni les fichiers :

| Variable | Rôle |
|---|---|
| `GENEALOGISTE_VISAGES_MOTEUR` | `opencv` (défaut), `dlib` ou `arcface` |
| `GENEALOGISTE_VISAGES_DETECTION` | fichier de détection ou de repères du manifeste (YuNet, ou repères dlib) |
| `GENEALOGISTE_VISAGES_RECONNAISSANCE` | fichier de reconnaissance du manifeste (SFace, ArcFace ou ResNet dlib) |
| `GENEALOGISTE_VISAGES_REGISTRE` | répertoire privé du registre et de l'index, pour `visages_suggerer` |
| `GENEALOGISTE_VISAGES_CLE` | fichier de la clé du registre, pour `visages_suggerer` |

Sans les deux fichiers de modèles, les outils répondent par une erreur et ne calculent rien. Les bibliothèques du moteur doivent être présentes dans l'environnement du serveur, qui est lancé sans option : les y ajouter une fois par `uv --directory <répertoire du plugin>/mcp sync --locked --inexact --extra visages` (ou `visages-dlib`, `visages-arcface`), puis reconnecter le serveur. Cette étape est à refaire après une mise à jour du plugin, installé dans un nouveau répertoire.

**Limites.** Vérifié de bout en bout avec les fichiers réels YuNet et ArcFace sur un seul portrait du domaine public et ses copies : c'est un contrôle de fonctionnement, pas une mesure de qualité. Le lot réel le plus grand essayé compte cinq images (9 secondes) ; un dossier de 200 images n'a pas été essayé, ni la tenue du délai d'appel du client sur une telle durée. Rien n'empêche l'assistant de mal interpréter un score malgré les avertissements renvoyés : la conclusion reste celle de l'utilisateur.

### Révocation et corrections

Pour revenir sur une identification acceptée qui n'a pas encore été rattachée, relancer la revue du cliché et choisir « Rejeter » ou « Indéterminé » : la dernière décision fait foi et l'identification n'alimente plus la galerie de référence. `genealogiste-visages-purger --visage` efface en outre l'historique et le vecteur de la zone. Une proposition dont le diff est refusé est annulée aussitôt, son jeton ne reste pas en attente.

Un lien déjà écrit dans l'arbre n'est retiré ni par la revue ni par la purge. Il se retire en annulant la modification correspondante par le parcours ordinaire (`arbre_annuler_modification` avec la référence de commit ou de transaction conservée dans le registre, puis `arbre_appliquer` après accord). L'annulation retire le lien créé et laisse en place les autres liens et les régions existantes (en mode fichier, un pointeur de média portant `CROP` ou `TITL` sur une personne, une famille, un événement, une source ou une citation est réécrit tel quel) ; en mode Gramps Web elle ne retire pas un original envoyé. Elle ne modifie pas le registre : la décision reste acceptée et garde la référence annulée. `genealogiste-visages-revoquer --registre … --cle … --reference <commit ou transaction>` l'inscrit ensuite au registre, après saisie de l'auteur et de `REVOQUER` : les identifications encore acceptées sous cette référence deviennent indéterminées, avec la référence annulée dans leur justification ; elles ne sont plus proposées au rattachement et n'alimentent plus la galerie. La commande ne lit ni ne modifie l'arbre, n'ouvre aucune connexion et ne vérifie pas que l'annulation a bien eu lieu ; historique et vecteurs sont conservés, et une nouvelle revue peut accepter de nouveau l'identité. Tant que la décision est acceptée, le rattachement peut être rejoué et ne crée qu'un lien ; rejouer un rattachement déjà en place est refusé comme proposition sans effet. Ces cas sont couverts par `tests/test_visages_annulation.py` pour le backend fichier et le faux Gramps Web. Aucune opération d'édition ne retire aujourd'hui un seul lien entre un média et une personne. L'historique Git ou Gramps Web garde la trace du lien annulé.

Limites connues de la revue : un cadre corrigé sans recalcul, ou que le moteur ne parvient pas à aligner, ne devient pas une référence de comparaison ; les cadres se saisissent en coordonnées, sans tracé à la souris ; le recalcul relance l'analyse de toute la photographie ; accepter une personne sur une seconde zone d'un même cliché est refusé tant que la première n'est pas rejetée ou corrigée ; la purge par fonds compare des contenus et ne retrouve donc pas un cliché dont le fichier a changé depuis l'analyse.

Une similarité n'est pas une probabilité d'identité. Les seuils et marges doivent être déterminés sur un ensemble de calibration distinct du test final. Les exclusions empêchent les regroupements explicitement refusés, mais la qualité du regroupement doit encore être mesurée. Les alertes chronologiques n'écartent pas une personne du classement et une photographie postérieure au décès peut représenter un portrait post mortem.

Les seuils publiés avec les modèles (0,363 en similarité cosinus pour SFace, 0,6 en distance euclidienne pour dlib) ont été établis sur des photographies récentes et ne doivent pas être repris tels quels. Un essai informel sur un fonds familial, hors protocole et sur quelques dizaines de visages (issue #458), les a trouvés inadaptés aux tirages anciens : la plupart des paires d'une même personne à plusieurs années d'écart passaient sous le seuil, et des paires parent-enfant le dépassaient. Un score élevé y signalait une ressemblance (même séance, même famille), pas une identité. Cet essai n'est pas une mesure et ne valide aucune autre valeur.

Aucune mesure n'a été réalisée sur des photographies réelles. Le protocole opératoire, les formats de fichiers et le lanceur `genealogiste-visages-evaluer` (règle de décision pré-enregistrée, répartition par familles, étalonnage, rapport agrégé à verdict « respecte », « ne respecte pas » ou « non concluant ») sont décrits dans [visages-protocole-evaluation.md](visages-protocole-evaluation.md).

Avant toute diffusion, suivre le protocole de l'issue #453, notamment les séparations par famille, la mesure des fausses correspondances intrafamiliales, les écarts d'âge, la revue des licences et la validation humaine. Les résultats d'un petit groupe peuvent permettre une réidentification, même dans un rapport agrégé.
