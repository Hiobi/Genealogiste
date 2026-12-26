# Annexe à l'ADR 0001 : projet de demande d'accès déclaré

Projet de courrier lié à l'[ADR 0001](0001-defis-anti-robot.md) (#489). Il est destiné à l'éditeur de la
plateforme Naoned / Mnesys et aux Archives départementales du Nord. **Rien n'est envoyé par le plugin** : le
mainteneur relit le texte, complète les champs entre crochets, choisit les destinataires et envoie lui-même.

Les chiffres cités sont ceux que le plugin applique au 26 décembre 2026 (`politique_acces.py`, `config.py`) :

| Engagement | Valeur appliquée | Réglage |
|---|---|---|
| Requêtes simultanées vers un même service | 1 | concurrence de `politique_acces.py` |
| Intervalle minimal entre deux requêtes vers un même hôte | 1,5 seconde | `GENEALOGISTE_DEBIT_DEFAUT` |
| Plafond de requêtes par hôte et par jour | 1 000 | `GENEALOGISTE_PLAFOND_JOUR_ARCHIVES` |
| Ralentissement après une réponse 429, 502, 503 ou 504 | intervalle doublé jusqu'à minuit, 60 secondes au plus | `GENEALOGISTE_RALENTISSEMENT_MAX` |
| Pause après un refus ou un défi anti-robot | 30 minutes sans aucune requête | `GENEALOGISTE_COUPE_CIRCUIT` |
| Exclusion si le refus persiste après la pause | 7 jours sans aucune requête | `GENEALOGISTE_EXCLUSION_ANTIROBOT` |

Avant l'envoi, vérifier que ces valeurs sont toujours celles du code, et les remplacer par les limites que le
service préfère s'il en indique.

## Champs à compléter

- `[Destinataire]` : service ou personne à qui le courrier est adressé (éditeur, service d'archives). Aucune
  adresse n'est proposée ici : la prendre sur la page de contact officielle.
- `[Prénom Nom]`, `[adresse électronique de contact]` : le mainteneur.
- `[adresse du dépôt public]` : adresse du code source du plugin.
- `[date]`.

## Courrier

**Objet : demande d'accès déclaré pour un outil de recherche généalogique personnelle**

[Destinataire],

Je développe et j'utilise un outil libre d'aide à la recherche généalogique, destiné à un usage personnel et
non commercial. Il aide un particulier à retrouver, dans les registres numérisés que vous mettez en ligne,
l'acte qui concerne l'un de ses ancêtres : il interroge la recherche publique pour localiser un registre, puis
affiche la vue utile, comme le ferait un lecteur dans la visionneuse. Son code source est public :
[adresse du dépôt public].

Depuis décembre 2026, votre site vérifie le navigateur avant de répondre, afin de se protéger des robots, et
il refuse l'en-tête par lequel l'outil se présente. Je comprends cette mesure et je l'ai respectée : l'outil ne
cherche pas à franchir la vérification, ne modifie pas son identité pour passer inaperçu, et s'est arrêté dès
le premier refus. La consultation se fait depuis à la main, dans le navigateur.

Je vous écris pour savoir s'il serait possible d'obtenir un accès déclaré, dans les conditions que vous
fixeriez. Par exemple :

- un en-tête ou un jeton d'accès que l'outil présenterait à chaque requête, et que vous pourriez révoquer à
  tout moment ;
- à défaut, l'inscription de son en-tête d'identification sur une liste d'autorisation. Il se présente
  aujourd'hui ainsi : `genealogiste-mcp/<version> (plugin Claude Code; usage genealogique personnel; contact:
  [adresse électronique de contact])` ;
- les limites de débit et de volume que vous souhaitez voir respecter, que j'appliquerais telles quelles.

De son côté, l'outil applique déjà les limites suivantes, que je m'engage à maintenir ou à durcir selon vos
indications :

- une seule requête à la fois vers votre service, jamais de requêtes parallèles ;
- au moins 1,5 seconde entre deux requêtes ;
- au plus 1 000 requêtes par jour, plafond qui n'est en pratique jamais approché pour la recherche de
  quelques actes ;
- un ralentissement automatique dès que le serveur signale une surcharge, et un arrêt complet de trente
  minutes, puis de sept jours, s'il oppose un refus ;
- la mise en cache des réponses, pour ne pas redemander une page déjà lue ;
- aucun téléchargement massif : seules les vues que l'utilisateur consulte sont demandées, conformément à vos
  conditions générales d'utilisation.

Si un tel accès n'est pas envisageable, je vous serais reconnaissant de me l'indiquer : l'outil continuera
alors de renvoyer ses utilisateurs vers votre site, sans autre requête de sa part. Je reste à votre disposition
pour toute précision, et je vous remercie de l'attention que vous porterez à cette demande, ainsi que du
travail de mise en ligne dont bénéficient tous les généalogistes.

Je vous prie d'agréer, [Destinataire], l'expression de mes salutations distinguées.

[Prénom Nom]
[adresse électronique de contact]
[date]

## Suite

Une réponse favorable se traduit par une configuration par hôte, soumise aux mêmes budgets, et par une entrée
`sourcee` de la politique d'accès portant la référence de l'accord (ADR 0001, « Décision proposée »). Une
réponse défavorable ou une absence de réponse laisse la conduite actuelle inchangée : arrêt au premier défi et
consultation par l'utilisateur.
