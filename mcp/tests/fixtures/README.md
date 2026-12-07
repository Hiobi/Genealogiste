# Données de test synthétiques

Les fichiers GEDCOM et les réponses API de ce dossier servent uniquement aux tests : familles fictives,
identifiants de démonstration et exemples de sources publiques. Ils ne constituent ni une généalogie
personnelle ni des preuves historiques. Ne remplacez jamais ces fichiers par un export familial réel.
Les personnes contemporaines fictives permettent de tester le masquage des vivants.

`ad59-classeur-3e-extrait.pdf` fait exception : cinq pages non modifiées du « classeur 3 E » public des AD59
(relevé du 27 novembre 2026, #374), état de registres sans aucune personne.

`ad59-recensements-extrait.pdf` de même : cinq pages non modifiées (1, 20, 33, 54, 64) de l'état de la collection
des recensements de population des AD59 (relevé du 27 novembre 2026, #375), sans aucune personne.
`ad59-recensements-positive.html` et `ad59-recensements-page2.html` sont des pages de résultats publiques du même
relevé (Somain ; Buysscheure, page 2), réduites aux balises lues : cotes et ARK de registres réels, ni script, ni
cookie, ni personne.

`ad59-matricules-*.html` (#376) : les deux formulaires de recherche des registres matricules des AD59 et huit
pages de résultats publiques relevés le 27 novembre 2026 (tables et fiches des états signalétiques : bureau
d'Avesnes, classe 1890 sans bureau, intervalle 1889-1891, page 2 des fiches, négatifs), réduits au formulaire ou
aux balises lues. Cotes et ARK de registres réels ; ni script, ni cookie, ni personne.

`ad59-successions-*.html` et `ad59-fiches-deces-*.html` (#377) : les deux formulaires de l'enregistrement des
AD59 (tables des successions et absences, fiches décès) et six pages de résultats publiques relevés le
27 novembre 2026 (tables : Steenvoorde 1791-1803, année 1800, Lille page 2 sur 4, négatif ; fiches décès :
Lille Centre 1969, négatif), réduits au formulaire ou aux balises lues. Titres, cotes et ARK de volumes réels,
sans aucune vue ni contenu : ni script, ni cookie, ni personne.

`ad59-hypotheques-*.html` (#378) : les trois formulaires de la sous-série 4 Q des AD59 (indicateur, tables
alphabétiques du répertoire, répertoires des formalités hypothécaires) et neuf pages de résultats publiques
relevés le 27 novembre 2026 (indicateur : Cambrai, Valenciennes, Lille pages 1 et 2 sur 2, négatif obtenu avec
une valeur de bureau inexistante ; tables : Cambrai page 1 sur 18, Lille pages 1 et 32 sur 32 ; répertoires :
Avesnes page 1 sur 29), réduits au formulaire ou aux balises lues. Titres, cotes et ARK de volumes réels ; les
plages alphabétiques des titres (« ABADEAU - CRETE ») sont des intitulés de volumes, pas des personnes. Sans
aucune vue ni contenu : ni script, ni cookie, ni personne.

`ad59-cadastre-*.html` (#379) : les deux formulaires des plans du cadastre des AD59 (cadastre consulaire,
cadastre napoléonien ; vocabulaires de communes complets, 395 et 650 valeurs) et huit pages de résultats
publiques relevés le 27 novembre 2026 (napoléonien : Estaires, Marly, Lille, Fives, négatif obtenu avec une
valeur de commune inexistante ; consulaire : Marly, Saint-Remy-Mal-Bati, négatif obtenu de même), réduits au
formulaire ou aux balises lues. Titres, cotes et ARK de lots de plans réels, non nominatifs ; aucune liste
relevée n'a de page 2. Sans aucune vue ni contenu : ni script, ni cookie, ni personne.

Fonds dédiés des autres services Mnesys, relevé du 7 décembre 2026 (#392) : `ad91-hypotheques-*.html` (les trois
formulaires des hypothèques d'AD91, étapes 1 à 3, et leurs pages de résultats pour le bureau d'Étampes :
indicateur 5 volumes, tables page 1 sur 4, répertoires page 1 sur 14), `ad51-cadastre-*.html` (formulaire du
cadastre napoléonien d'AD51, 802 communes, et les 19 plans d'Épernay), `ad37-matricules-*.html` (formulaire des
matricules d'AD37 et les quatre registres de la classe 1890, subdivision de Tours) et `ad80-matricules-*.html`
(formulaire des tables alphabétiques d'AD80 et la table de la classe 1890, bureau d'Amiens). Pages publiques
obtenues par le client du plugin (requête construite par `_requete_mnesys` ou identique à celle de l'outil),
réduites des scripts, styles, SVG, commentaires et pieds de page ; réduction contrôlée : même lecture du
formulaire et des résultats que la page complète. Titres, cotes et ARK réels ; les bornes des titres des
hypothèques (« Abadie à Calard ») sont des intitulés de volumes, pas des personnes recherchées. Ni vue, ni
notice, ni personne.

`gallica-oai/` (#430) : cinq réponses réelles, non modifiées, de l'entrepôt OAI-PMH de la BnF
(`http://oai.bnf.fr/oai2/OAIHandler`, `GetRecord`, relevé du 7 décembre 2026 ; `MANIFESTE.json` : URL, date,
code HTTP, empreinte). Notices bibliographiques publiques (Licence Ouverte) de trois fascicules de
périodiques, d'une monographie de 1867 et d'un identifiant inexistant ; les seuls noms sont ceux d'auteurs
et de contributeurs d'imprimés parus de 1811 à 1922, portés par les notices. Aucune personne vivante.
