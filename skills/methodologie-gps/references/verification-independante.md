# Vérification indépendante

Appliquer la [méthodologie GPS](../SKILL.md).
Avant toute consultation externe, y compris la relecture d'une citation ou d'une source liée à un texte,
contrôler `arbre_vivant(id)`. Si la personne est présumée vivante, limiter l'examen aux pièces locales.

1. `arbre_personne(id)` : relever les citations existantes du fait **comme des pièces à contrôler**, pas comme
   des vérités. Vérifier que chaque citation est complète (source, page/cote/URL) et correctement classée ;
   relire la source quand c'est possible (Gallica, matchID, WikiTree…).
2. Contrôler l'**indépendance** : deux pièces dérivées du même original (acte + table décennale, index +
   relevé) = une seule source. Un arbre en ligne ne compte pas.
3. Rechercher activement des **contre-preuves** : homonymes (même nom, même lieu, ±5 ans), autre version du
   fait, incohérences biologiques (`arbre_coherence`), dates républicaines/juliennes mal converties, âge
   déclaré incompatible (`naissance_depuis_age`).
4. Si la personne n'est pas présumée vivante, interroger au moins une source **non encore citée**
   en transmettant l'identifiant local aux outils prévus. Signaler les accès impossibles et tracer le
   résultat, même négatif (automatique pour les outils, `journal_ajouter` sinon).
5. Attribuer le verdict (confirmé, probable, hypothèse, contradictoire ou réfuté) selon la règle de
   statut (pondéré par défaut). Le comparer au résultat de `arbre_statut_preuve`.

## Texte à contrôler (récit, note du coffre, billet)
Quand on te confie un texte rédigé, contrôle aussi ses **phrases de contexte**, avant toute publication :
1. `contexte_verifier(texte=<texte>, personne=<id>)` (ou `contexte_verifier(note=<id>)` pour une fiche du
   coffre) : relever `conforme`, `mesures` et chaque signalement (`phrases_sans_reference`,
   `references_non_consultees`, `hors_portee`, `causalites`, `formulations`) et chaque `avertissements` (non
   bloquant ; `evenement_source` : ouvrir la source individuelle de la phrase et dire si elle nomme l'événement).
2. Ce que l'outil ne voit pas (contrôle lexical, il ne lit pas les sources) : pour chaque phrase de la section
   « Contexte », la **référence est-elle résolue** (la note porte l'identifiant d'une référence rendue par
   `contexte_local`, `contexte_bibliographie` ou `presse_recherche`, citation recopiée telle quelle) ? la phrase
   dit-elle seulement ce que dit l'`enonce` de l'élément (rien d'ajouté) ? la **portée** (lieu, années) est-elle
   celle d'un fait cité de l'individu ? le **niveau de rattachement** est-il celui de l'élément (attesté seulement
   avec une source de l'arbre qui porte sur l'individu) ? un **anachronisme**, une causalité, un sentiment ou une
   généralisation ont-ils échappé aux listes ? une phrase de contexte s'est-elle glissée hors de la section
   « Contexte » ?
3. Verdict : publiable seulement si `conforme: true` **et** aucun défaut relevé au point 2. `conforme: false`
   est bloquant pour un billet de Gramps Web. La correction retire ou documente, jamais elle n'invente une
   référence.

## Rendu
- **Verdict** : statut + une phrase.
- Pièces retenues (classification, poids) et pièces écartées (raison).
- Contradictions et homonymes examinés.
- Écarts avec l'arbre (citation incomplète, mauvaise classification, statut surévalué).
- Prochaine source qui ferait évoluer le statut.
- Pour un texte : résultat de `contexte_verifier`, phrases de contexte à retirer ou à documenter, verdict de
  publication.
Tu n'écris jamais dans l'arbre ; tu peux suggérer des opérations (ex. `definir_statut` refute) à soumettre
à l'utilisateur.
