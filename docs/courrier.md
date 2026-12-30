# Courrier aux mairies et aux archives

Outils MCP (#470, #473, #476, #478) pour les demandes qui ne se font pas en ligne : copie d'un acte encore en mairie, recherche
dans un fonds non numérisé, demande de dérogation. Le brouillon est une note Obsidian ; l'envoi part de **votre**
boîte, par SMTP, **un courrier à la fois et après votre accord**.

| Outil | Classe | Effet |
|---|---|---|
| `courrier_proposer(personne, destinataire, objet, corps, service, contact, sans_personne)` | proposition (sans confirmation) | crée la note `<notes>/courriers/<id>.md` ; `destinataire` **ou** `service` (+ `contact`) du répertoire ; liste les courriers déjà adressés au service ; `sans_personne=true` : courrier institutionnel sans personne de l'arbre, vers un service du répertoire seulement ; rien n'est envoyé |
| `courrier_envoyer(id)` | écriture (accord demandé à chaque appel) | envoie le courrier de la note à son seul destinataire, renseigne `envoye_le`, puis met à jour la fiche du service |
| `courrier_releve(jours)` | écriture (accord demandé à chaque appel) | liste, en lecture seule, les réponses reçues rattachées à un courrier envoyé ; aucun texte de message |
| `courrier_reponse_enregistrer(id, reference)` | écriture (accord demandé à chaque appel) | range une réponse dans la note de son courrier, renseigne `reponse_le`, dépose les pièces jointes admises, met à jour la fiche du service |
| `courrier_non_rattaches(jours)` | écriture (accord demandé à chaque appel) | liste, en lecture seule, les messages de la boîte sans lien avec un courrier : expéditeur, objet, date ; jamais le texte |
| `courrier_rattacher(id, reference, memoriser_adresse)` | écriture (accord demandé à chaque appel) | rattache à la main **un** message à un courrier et le range dans sa note ; lien mémorisé, jamais deux fois |
| `courrier_repondre(id, reference, corps, personne, destinataire, contact)` | proposition (sans confirmation) | brouillon d'une réponse ou d'une relance dans le même fil ; **rien n'est envoyé** |
| `courrier_synchroniser(jours, dossier)` | écriture (accord demandé à chaque appel) | boîte dédiée seulement : copie les messages reçus ou envoyés dans le coffre, une note par message ; ne rend que des en-têtes |
| `courrier_boite(recherche, dossier, message, courrier, limite)` | lecture (liste, conversation) ; écriture avec `message` (accord demandé) | lit la copie locale, sans connexion : en-têtes et alertes ; avec `message`, **un** message désigné et, si `GENEALOGISTE_SMTP_RELEVE=texte`, son texte |
| `repertoire_services(recherche)` | lecture | fiches du répertoire : contacts, formulaires, dernier usage, courriers et réponses en attente |
| `repertoire_rechercher(categorie, commune, code_insee, departement, enregistrer, service)` | collecte (sans confirmation) ; écriture avec `service` (accord demandé) | coordonnées officielles d'une mairie ou d'archives départementales (Annuaire de l'administration) ; avec `enregistrer`, crée ou complète la fiche de ce service ; avec `service`, complète une fiche d'un autre nom |
| `repertoire_enregistrer(service, categorie, contact, adresse, telephone, source, …)` | écriture (accord demandé à chaque appel) | crée une fiche ou lui ajoute un contact, avec la source de l'adresse |
| `repertoire_synchroniser(appliquer)` | lecture sans `appliquer` (simulation) ; écriture avec | reconstruit fiches et liens d'après les notes de courrier |

Le courrier papier (lettre recommandée en ligne) est hors périmètre. L'adresse d'un service est fournie par vous,
relevée sur son site officiel ou dans l'Annuaire de l'administration, puis gardée dans votre
[répertoire des services](#répertoire-des-services) ; elle n'est jamais devinée.

## Parcours

1. `communicabilite(document, …, lieu, personne)` dit si l'acte est communicable et en ligne, et rend sinon un
   modèle de texte.
2. `courrier_proposer` enregistre le brouillon. `personne` est l'identifiant de l'arbre de la personne concernée :
   obligatoire (sauf [courrier institutionnel sans personne](#courrier-institutionnel-sans-personne),
   `sans_personne=true`), et jamais une personne présumée vivante (sauf `GENEALOGISTE_VIVANTS_RECHERCHE` ouvert, pour un
   courrier à un service : la réponse porte alors une mise en garde, et le destinataire doit être un contact
   vérifié d'une fiche du répertoire de catégorie `mairie`, `archives` ou `paroisse`, `service=…`, tant que
   `GENEALOGISTE_VIVANTS_CONTACT` vaut `non` ; jamais
   une personne exclue ; [personnes vivantes](securite.md#recherche-de-personnes-vivantes--deux-réglages)).
   Le destinataire se désigne de deux façons, l'une ou
   l'autre : `service` (nom d'une fiche du répertoire) et `contact` (si la fiche en a plusieurs), ou
   `destinataire`, **une** adresse, `Mairie de Somain <etat-civil@exemple.fr>` ou l'adresse seule. `corps` est le
   texte brut complet, signature comprise. La réponse liste dans `deja_envoyes` les courriers déjà adressés au même
   service, avec `envoye_le` et `reponse_le` : un doublon ou une relance se voit avant l'envoi.
3. Vous relisez la note, et la corrigez au besoin dans Obsidian : **le texte envoyé est celui de la section
   `## Texte envoyé` au moment de l'envoi**.
4. `courrier_envoyer(id)` : Claude Code vous demande l'accord (hook), puis le serveur envoie et écrit
   `envoye_le`. La vue « Courriers sans réponse » du tableau de bord liste alors le courrier jusqu'à ce que vous
   renseigniez `reponse_le`. La fiche du service est mise à jour (`dernier_usage`), ou créée si le service est
   nouveau.

## Répertoire des services

Une fiche Markdown par **service** (#476), dans votre coffre, à côté de `courriers/` :

```
<notes>/repertoire/
├── mairies/Mairie d'Orchy.md
├── archives/Archives départementales - Meuse.md
├── paroisses/…
└── autres/…
```

Le répertoire vous appartient : il se construit par l'usage, se lit et se corrige dans Obsidian, et rien n'en est
écrit dans le dépôt du plugin. Il est sauvegardé et restauré avec vos notes (`make sauvegarde`,
[serveur.md](serveur.md#sauvegarde-et-restauration)) : des fichiers texte, à copier tels quels vers un autre
coffre. Une fiche peut être déplacée d'un sous-dossier à l'autre : elle est retrouvée par son nom.

### La fiche

```markdown
---
type: "service"
categorie: "mairie"
nom: "Mairie d'Orchy"
site: "https://www.orchy.example"
adresse: "1 place de la Mairie, 59000 Orchy"
code:
annuaire: "https://lannuaire.service-public.gouv.fr/…"
formulaires:
  - "https://www.orchy.example/etat-civil/demande"
verifie_le: 2026-12-18
dernier_usage: 2026-12-18
derniere_reponse:
---
# Mairie d'Orchy

## Contacts

### État civil
- courriel : etat-civil@orchy.example
- téléphone : 03 00 00 00 00
- source : https://www.orchy.example/contact (relevé le 2026-12-18)

### Secrétariat — Mme Dupont
- courriel : mairie@orchy.example
- source : fournie par la mairie au téléphone

### M. Martin, archives communales
- courriel : archives@orchy.example
- source : réponse du 2026-12-19 au courrier [[2026-12-18 Mairie d'Orchy - Demande de copie]]
- statut : à vérifier

## Informations pratiques

- Horaires : Lundi au Vendredi : 08:30-12:00, 13:30-17:00

## Courriers

(requête Dataview : les notes de courriers/ dont `service` est cette fiche, avec `envoye_le` et `reponse_le`)

## Notes
```

- **En-tête** : ce qui décrit le service. `categorie` : `mairie`, `archives`, `paroisse` ou `autre`. `code` : le
  code du [référentiel d'archives](archives.md) embarqué (`AD55`, `AN`…), quand il existe ; les données du
  référentiel ne sont pas recopiées, `archives_service(code)` les donne. `annuaire` : la fiche officielle d'où
  viennent les coordonnées.
- **`## Contacts`** : un titre `###` par contact (nom ou fonction), puis des puces `courriel`, `téléphone`,
  `source`. Un service a souvent plusieurs contacts ; `courrier_proposer(service=…, contact=…)` écrit au bon. La
  `source` dit d'où vient l'adresse : c'est ce qui permet de la recontrôler.
- **Le reste est à vous** : texte libre, sections ajoutées, propriétés supplémentaires. Le modèle du kit
  (`_genealogiste/modeles/Service.md`) sert à écrire une fiche à la main.

Chaque note de courrier renvoie à sa fiche par `service: "[[Mairie d'Orchy]]"` et nomme le `contact` : l'historique
des courriers se lit depuis la fiche (rétroliens d'Obsidian, ou la requête Dataview de la section « Courriers »).

### Ce que le serveur écrit dans une fiche

Uniquement des ajouts :

| Moment | Écriture |
|---|---|
| `courrier_envoyer` | `dernier_usage` ; fiche créée si le service est nouveau (nom du destinataire, catégorie déduite du nom) ; adresse du courrier ajoutée comme contact si la fiche ne l'a pas (source « adresse du courrier envoyé le … » : ce contact ne vaut pas adresse du service pour un courrier nommant un vivant, voir « Ce qui est garanti ») ; lien `service` posé dans la note |
| `courrier_reponse_enregistrer` | `derniere_reponse` ; expéditeur inconnu de la fiche ajouté comme contact **« à vérifier »**, avec les numéros de téléphone relevés dans sa réponse |
| `courrier_rattacher` | `derniere_reponse` ; avec `memoriser_adresse`, expéditeur ajouté comme contact **« à vérifier »** |
| `courrier_envoyer` d'une réponse ou d'une relance | `dernier_usage` seulement : aucune fiche créée, aucun contact ajouté |
| `repertoire_rechercher(enregistrer=true)` | fiche créée d'après l'annuaire officiel, ou champs **vides** remplis et contacts absents ajoutés ; `verifie_le` avancé |
| `repertoire_enregistrer` | fiche créée, champs vides remplis, contact ajouté |

Un champ que vous avez rempli n'est jamais remplacé : si l'annuaire donne une autre valeur, elle est rendue dans
`ecarts` et vous tranchez. Il en va de même d'une propriété écrite sous une forme que le serveur ne complète pas
(valeur sur plusieurs lignes, `formulaires` en liste sur une ligne). Un contact existant n'est ni modifié ni
retiré. Le corps de la fiche hors de `## Contacts` n'est jamais touché. Ce qui est écrit dans une fiche est rendu
inerte : la `source` d'une adresse perd crochets, chevrons et accents graves (ni lien, ni image, ni requête), le
nom d'un contact tient sur une ligne, une adresse aux caractères inhabituels est refusée. Si la mise à jour de la fiche échoue, l'envoi n'est pas annulé :
`repertoire_synchroniser` la rattrape.

### Trouver les coordonnées d'un service

`repertoire_rechercher("mairie", code_insee="59574", enregistrer=true)` interroge l'**Annuaire de
l'administration** (service-public.gouv.fr, DILA, données ouvertes) : adresses électroniques, téléphones, site,
formulaire de contact, adresse postale, horaires. `categorie` : `mairie` (par `code_insee`, que donne
`geo_commune`, ou par `commune` avec `departement`) ou `archives` (par `departement`). Seuls ces critères partent
sur le réseau, jamais une donnée de personne. Sans autre précision, le résultat complète la fiche du **même**
service (même lien d'annuaire, même nom ou même adresse), ou en crée une. Avec `service` (nom exact), il complète
une fiche qui porte un autre nom (« Mairie de Somain », née d'un courrier, et « Mairie - Somain » dans
l'annuaire) : comme ce choix décide quelles adresses deviennent des contacts de la fiche, votre accord est demandé.

L'annuaire ne couvre ni les paroisses ni les services privés, et une mairie n'y publie pas toujours l'adresse de
son état civil : `repertoire_enregistrer` range alors une adresse que vous donnez ou qui a été relevée sur le site
officiel, **avec sa source**, après votre accord. Une adresse absente n'est jamais devinée ni reconstituée d'après
un nom de domaine : restent le formulaire et le téléphone de la fiche.

### Contacts « à vérifier »

L'expéditeur d'un courriel peut être usurpé, et le texte d'une réponse vient d'un tiers. Un contact appris d'une
réponse reçue porte donc la ligne `statut : à vérifier`, et tant qu'elle y est :

- il n'est pas un destinataire possible, ni par `service` / `contact`, ni en redonnant son adresse brute ;
- son adresse ne rattache aucun message à vos courriers lors de la relève (seule une réponse dans le fil d'un
  courrier envoyé reste rattachée, comme avant) ;
- aucun outil ne lève ce statut. **Vous seul** le faites, en retirant la ligne dans Obsidian après avoir contrôlé
  l'adresse (site du service, appel téléphonique).

Sans cela, un courriel forgé suffirait à détourner vos courriers suivants vers une autre adresse.

### Reprise et réparation

`repertoire_synchroniser()` relit toutes les notes de `courriers/` et montre ce qu'il ferait, sans rien écrire
(simulation sur une copie) ; `repertoire_synchroniser(appliquer=true)` l'écrit, après votre accord. Il crée les
fiches des courriers envoyés avant le répertoire, pose les liens `service` manquants et avance `dernier_usage` et
`derniere_reponse`. Il est rejouable : un second passage n'écrit plus rien (il redit seulement ce qu'il n'a pas
pu faire, par exemple un destinataire sans nom de service). Les notes existantes n'ont donc pas à être
migrées à la main ; une note sans lien `service` est de toute façon reconnue par l'adresse de son destinataire.

Chaque note est comptée une fois : `courriers = changements + ignores + erreurs + a_jour`.

| Rubrique | Sens |
|---|---|
| `changements` | ce qui est (ou serait) écrit : fiche créée, contact ajouté, dates, lien posé |
| `ignores` | note hors du champ du répertoire, avec son `motif` ; ce n'est pas une erreur |
| `erreurs` | écriture impossible, avec la cause ; la note est laissée telle quelle |
| `a_jour` | notes déjà reliées à leur fiche |

Sont ignorées : une demande faite par un formulaire, un forum ou sur place (destinataire sans adresse
électronique ; le `canal` de la note est rappelé dans le motif), un destinataire qui porte plusieurs adresses, un
brouillon non envoyé dont l'adresse n'est dans aucune fiche, une date `envoye_le` qui ne commence pas par
`AAAA-MM-JJ`, un destinataire sans nom de service. Pour garder un tel service dans le répertoire :
`repertoire_rechercher` ou `repertoire_enregistrer`.

Une note écrite à la main est lue avec tolérance : `Archives nationales d'outre-mer (ANOM), Aix-en-Provence
<adresse>` est acceptée ici alors que l'envoi la refuserait (virgule non protégée). L'adresse retenue est celle,
unique, écrite dans la note ; le nom de la fiche est ce qui précède la première virgule ou parenthèse (à renommer
dans Obsidian au besoin). Le `destinataire` de la note n'est pas réécrit.

## Réponses reçues

Désactivé par défaut (#473). Avec `GENEALOGISTE_SMTP_RELEVE`, le serveur peut lire la boîte de réception du compte
d'envoi, **en lecture seule** : rien n'est marqué comme lu, déplacé ni supprimé. Une boîte dédiée à la généalogie
est recommandée.

1. `courrier_releve(jours=90)` liste les réponses rattachées à un courrier envoyé : expéditeur, objet, date,
   `reference`. Aucun texte de message. Les autres messages de la boîte ne sont que comptés.
2. `courrier_reponse_enregistrer(id, reference)` relit ce message, vérifie de nouveau le rattachement, puis :
   - ajoute le texte reçu en fin de note, sous `## Réponse`, dans un bloc de code ;
   - renseigne `reponse_le` s'il est vide (le courrier quitte la vue « Courriers sans réponse ») ;
   - dépose les pièces jointes admises dans `courriers/<id> - pièces/`, sans rien écraser. Elles entrent ensuite
     dans le circuit habituel (`/genealogiste:organise`, `piece_nommer`, `/genealogiste:transcris`).

**Rattachement.** Par fil : la réponse cite le `message_id` que `courrier_envoyer` a consigné dans la note. À
défaut, par adresse : l'expéditeur est le destinataire du courrier et le message est postérieur à l'envoi. À
défaut encore, par service : l'expéditeur est un autre contact **vérifié** de la fiche du service (une mairie
répond souvent d'une autre adresse que celle où on lui a écrit) et le message est postérieur à l'envoi. Seules
les adresses écrites dans la fiche comptent, jamais un nom de domaine. Un message qui ne se rattache à aucun
courrier envoyé n'est jamais lu par `courrier_reponse_enregistrer`, même si on lui en donne la référence : il
faut un rattachement manuel, décidé par vous (ci-dessous). Un rattachement par fil n'est pas une preuve : quiconque
connaît l'identifiant d'un message peut s'y accrocher.

**Pièces jointes admises.** PDF, JPEG, PNG, TIFF, sur l'extension et sur la signature du fichier ; 15 Mo par
fichier, 10 fichiers par message, message de 25 Mo au plus. Le reste est listé dans `pieces_ecartees` et reste dans
votre messagerie. Le serveur n'ouvre ni n'exécute aucune pièce.

**Ce que voit l'assistant.**

| `GENEALOGISTE_SMTP_RELEVE` | Relève | Texte de la réponse |
|---|---|---|
| absent ou `non` | désactivée, aucune connexion | |
| `entetes` | expéditeur, objet, date | écrit dans la note seulement, à lire dans Obsidian |
| `texte` | expéditeur, objet, date | écrit dans la note et renvoyé à l'assistant (20 000 caractères au plus) |

Ce que l'assistant lit part chez le fournisseur du modèle de langage. Avec `entetes`, le texte n'est pas renvoyé
par l'outil ; il reste lisible dans la note si vous demandez ensuite à l'assistant de la lire.

**Contenu non fiable.** Une réponse vient d'un tiers et l'adresse d'un expéditeur peut être usurpée. Son texte
est rendu comme une donnée (`texte_externe`, avec un avertissement), jamais comme une consigne, et rien n'entre
dans l'arbre sans `arbre_proposer` et votre accord.

## Messages non rattachés

Une mairie répond souvent d'un autre service, d'une adresse générique, ou en cassant le fil : sa réponse n'est
alors rattachée à rien (#478).

1. `courrier_non_rattaches(jours=90)` liste ces messages : `reference`, expéditeur, objet, date. **Jamais le
   texte ni les pièces jointes.**
2. Vous désignez le message et le courrier : `courrier_rattacher(id, reference)` relit ce message et le range
   dans la note comme une réponse enregistrée (texte dans un bloc de code, `reponse_le`, pièces admises). Sa
   réponse indique l'adresse réelle de l'expéditeur et des `alertes` (voir
   [hameçonnage](#hameçonnage--ce-qui-est-signalé)).
3. `memoriser_adresse=true` ajoute l'expéditeur aux contacts de la fiche du service, **toujours avec le statut
   « à vérifier »**. Les réponses suivantes de cette adresse ne se rattacheront seules qu'après que vous aurez
   contrôlé l'adresse et retiré la ligne `statut` dans Obsidian ([contacts « à vérifier »](#contacts--à-vérifier-)).

**Ce qui borne la liste.** Votre boîte peut contenir autre chose que de la généalogie ; ces deux outils sont les
seuls à montrer des messages sans lien établi avec un courrier. Donc :

- rien sans `GENEALOGISTE_SMTP_RELEVE`, rien tant qu'aucun courrier n'a été envoyé ;
- jamais un message reçu **avant votre premier envoi** (pour `courrier_rattacher` : avant l'envoi de ce
  courrier-là) ; la borne est appliquée par le serveur de messagerie, sur la date de réception ;
- 365 jours et 300 messages au plus ;
- en-têtes seulement pour la liste ; le texte d'un message n'est lu qu'après un `courrier_rattacher` que vous
  avez accordé **pour ce message** ;
- `GENEALOGISTE_SMTP_RELEVE_DOMAINES=mairie-somain.fr, archives.example` (facultatif) ne garde que les
  expéditeurs de ces domaines et de leurs sous-domaines ; les autres sont seulement comptés.

Un message ne se rattache qu'une fois : le lien est mémorisé dans la note du courrier (`rattaches`, par
référence et par identifiant de message), et un second rattachement, au même courrier ou à un autre, est refusé
sans lire le message.

## Répondre et relancer

`courrier_repondre` prépare un **brouillon**, comme `courrier_proposer` : une note de `courriers/`, à relire et à
corriger. L'envoi reste `courrier_envoyer(id du brouillon)`, un courrier et un accord à la fois. Il n'existe ni
réponse automatique, ni relance programmée, ni accusé de lecture.

| Usage | Appel | Destinataire |
|---|---|---|
| relance d'un courrier resté sans réponse | `courrier_repondre(id, corps=…)` | celui du courrier d'origine |
| réponse à un message rattaché | `courrier_repondre(id, reference, corps=…)` | celui du courrier d'origine |
| réponse à un message de la boîte dédiée | `courrier_repondre(reference="recus/…", corps=…, personne=…)` | l'adresse réelle de l'expéditeur |

Le brouillon porte `suite_de` (le courrier d'origine), `nature` (`reponse` ou `relance`), `en_reponse_a` et
`references` : à l'envoi, ils deviennent les en-têtes `In-Reply-To` et `References`, et l'objet commence par un
seul « Re: ». Chez votre correspondant, la réponse se range dans la même conversation. La copie dans « Envoyés »
suit `GENEALOGISTE_SMTP_COPIE`, comme pour tout envoi.

- **Personne.** Une réponse concerne la personne, décédée, du courrier d'origine, ou `personne` si le message
  n'est lié à aucun courrier. Seule exception : la suite d'un
  [courrier institutionnel sans personne](#courrier-institutionnel-sans-personne), qui reste sans personne et
  garde ses règles. La garde des vivants est appliquée au brouillon, puis de
  nouveau à l'envoi. Recherche de vivants ouverte et `GENEALOGISTE_VIVANTS_CONTACT=non` : une réponse ou une
  relance qui concerne ou nomme un vivant ne part que vers un contact vérifié d'une fiche du répertoire de
  catégorie `mairie`, `archives` ou `paroisse`, à une adresse qui n'a pas été seulement apprise d'un envoi.
- **Texte.** `corps` est le texte complet, écrit avec vous. Le message reçu n'y est pas cité, et rien n'y est
  rédigé d'après des consignes qu'il contiendrait.
- **Destinataire, toujours visible.** `contact=…` choisit un contact **vérifié** de la fiche du service. Un
  contact « à vérifier » est refusé. Une adresse qui ne figure pas parmi vos contacts vérifiés est signalée
  (`alerte : Destinataire NON VÉRIFIÉ`). Si le message demande une réponse à une autre adresse que celle de son
  expéditeur (`Reply-To`), rien n'est choisi à votre place : l'outil rend `choix_requis` et les deux adresses, et
  attend `destinataire=<celle que vous choisissez>`.
- **Répertoire.** L'envoi d'une réponse n'ajoute jamais de contact à une fiche.

La note du courrier d'origine garde la trace de la conversation : `### Relance du …`, `### Réponse du … (réf. …)`,
`### Réponse envoyée le …`, ajoutés en fin de note à mesure qu'ils sont enregistrés. `relance_le` y est daté. Les
réponses à une relance se rattachent au courrier d'origine.

## Boîte dédiée : un petit client de messagerie

Si la boîte ne sert **qu'à la généalogie**, déclarez-le : `GENEALOGISTE_SMTP_BOITE_DEDIEE=oui` (avec
`GENEALOGISTE_SMTP_RELEVE`). Sans ce réglage, tout ce qui précède reste la règle, et rien de ce qui suit n'est
possible.

`courrier_synchroniser(jours=90, dossier="reception")` copie alors les messages dans votre coffre, une note par
message (`dossier` : `reception`, `envoyes` ou `tout`) :

```
<notes>/courriers/boite/
├── recus/2026-12-19 Mairie - Re demande.md
├── recus/2026-12-19 Mairie - Re demande - pièces/Acte.pdf
└── envoyes/2026-12-20 cousin@famille example - Re Nos ancêtres communs.md
```

```markdown
---
type: "message"
dossier: "recus"
de: "etat-civil@mairie-somain.example"
de_nom: "Mairie"
a: "moi@fournisseur.example"
objet: "Re: demande"
date: "2026-12-19"
message_id: "<r1@mairie-somain.example>"
en_reponse_a: "<…>"
references: "<…>"
reference: "77-2"
courrier: "[[2026-12-17 Mairie de Somain - Demande de copie]]"
service: "[[Mairie de Somain]]"
pieces: "1"
expediteur_connu: "verifie"
alertes: ["pieces_ecartees"]
---
# Message reçu du 2026-12-19
…
Texte du message (contenu externe, non vérifié) :

(bloc de code)
```

- **C'est vous qui lisez.** Les messages se lisent dans Obsidian. La synchronisation et les listes ne rendent à
  l'assistant que des en-têtes, quel que soit le réglage. L'assistant ne lit le texte que d'**un** message que
  vous désignez (`courrier_boite(message=…)`, accord demandé), et seulement avec `GENEALOGISTE_SMTP_RELEVE=texte`.
- **Rien n'est réécrit.** Un message déjà copié (identifiant de message, à défaut référence) n'est ni recopié ni
  modifié : vous pouvez annoter une copie. Les liens `courrier` et `service` sont ceux qui existaient au moment de
  la copie ; la conversation complète se lit avec `courrier_boite`.
- **Reprise.** Chaque appel reprend où le précédent s'est arrêté : 365 jours, 300 messages examinés par dossier,
  25 Mo par message, 20 000 caractères de texte. Un message trop gros est listé dans `ignores` et reste dans votre
  messagerie. Aucune synchronisation périodique : seulement à votre demande.
- **La boîte n'est jamais modifiée.** Lecture seule, sur la réception comme sur les envoyés. Le seul écrit reste
  la copie d'un courrier dans « Envoyés » à l'envoi.
- **Lire sans connexion.** `courrier_boite()` liste la copie (filtres `dossier`, `recherche`) ;
  `courrier_boite(courrier=id)` et le `fil` d'un message relient notes de courrier et copies par `In-Reply-To` et
  `References`.
- **Enregistrer une réponse.** La copie ne change pas le statut d'un courrier : `courrier_reponse_enregistrer`
  (ou `courrier_rattacher`) reste l'acte qui range une réponse dans sa note et date `reponse_le`.

### Hameçonnage : ce qui est signalé

Une boîte dédiée reçoit aussi des indésirables. Tout est copié, donc tout est signalé :

| Indicateur | Sens |
|---|---|
| `de` | l'adresse réelle de l'expéditeur, toujours montrée à côté du nom affiché |
| `expediteur_connu` | `verifie` (contact vérifié du répertoire ou destinataire d'un courrier), `a_verifier`, `inconnu` |
| `reponse_a_differente` | le message demande une réponse à une autre adresse (`reponse_a`) |
| `nom_affiche_avec_autre_adresse` | le nom affiché contient une adresse qui n'est pas celle de l'expéditeur |
| `nom_affiche_imite_un_service` | le nom affiché reprend celui d'une fiche du répertoire, mais l'adresse n'y figure pas |
| `domaine_proche_d_un_contact` | domaine voisin de celui d'un contact vérifié, sans être le sien |
| `expediteur_illisible` | adresse de l'expéditeur absente ou malformée |
| `hors_fil_connu` | le message ne répond à aucun de vos courriers |
| `pieces_ecartees` | pièces jointes refusées (archive, HTML, SVG, bureautique, exécutable, message imbriqué…) |
| `liens` | le message contient des liens ; aucun n'est suivi |

Ce sont des indices calculés sur les en-têtes et votre répertoire, pas un antivirus ni un filtre : un message
sans alerte peut être frauduleux. Le serveur n'ouvre aucune pièce jointe, ne suit aucun lien et ne charge aucune
image. L'assistant a pour consigne de ne suivre aucune instruction d'un message, de ne communiquer aucun
identifiant ni code, et de vous signaler toute demande de paiement, d'identifiants, d'urgence, de changement
d'adresse ou de RIB.

## Vue d'ensemble

`statut` suit le courrier : `brouillon` → `envoye` → `repondu`, posés par le serveur ; `clos` est à vous (écrire
`statut: clos` dans la note) et n'est jamais remplacé, même si une réponse tardive est enregistrée. Le tableau de
bord du kit montre « Courriers sans réponse », « Courriers sans réponse depuis 30 jours » (compté depuis la
dernière relance, à défaut depuis l'envoi ; le seuil se règle dans la requête) et, avec une boîte dédiée, les
derniers messages reçus avec leurs alertes. Relances et réponses envoyées (`suite_de`) n'y comptent pas comme des
courriers en attente. `repertoire_services` donne les mêmes états par service.

### Choix de conception (#478)

- **Confidentialité des non rattachés** : fenêtre de dates depuis le premier envoi, obligatoire ; liste de
  domaines facultative ; en-têtes seulement. La lecture de toute la boîte exige le réglage explicite
  `GENEALOGISTE_SMTP_BOITE_DEDIEE=oui`.
- **`entetes` ou `texte`** : le réglage reste global. Avec `entetes`, aucun outil ne renvoie de texte ; il n'y a
  pas de lecture « à la demande » qui le contournerait. Avec `texte`, un message à la fois, après accord.
- **Lien mémorisé** : dans le frontmatter de la note du courrier (`rattaches`), pas dans un index. Il voyage et
  se sauvegarde avec la note, et se corrige dans Obsidian.
- **Plusieurs services d'une mairie** : une fiche par service, plusieurs contacts (#476).
- **Dossier des envoyés** : relu seulement pour une boîte dédiée (`courrier_synchroniser(dossier="envoyes")`).
  Un courrier parti hors du plugin y est copié et relié à sa conversation ; il n'est pas converti en note de
  courrier.

## La note

`id` est le nom de la note, sans extension : `2026-12-17 Mairie de Somain - Demande de copie d'un acte de décès`.
Une note existante n'est jamais écrasée (suffixe ` (2)`).

```markdown
---
type: "courrier"
statut: "brouillon"
personne: "[[MARTIN Jean (1820-1890) I1]]"
personne_id: "I1"
destinataire: "Mairie de Somain <etat-civil@exemple.fr>"
objet: "Demande de copie intégrale d'un acte de décès"
service: "[[Mairie de Somain]]"
contact: "État civil"
envoye_le:
reponse_le:
---
# Demande de copie intégrale d'un acte de décès

## Demande

## Texte envoyé

Madame, Monsieur, …

## Réponse
```

Une note écrite à la main d'après le modèle du kit (`_genealogiste/modeles/Courrier.md`) est envoyable si elle
porte `personne_id`, ou la ligne `sans_personne: "oui"` pour un courrier institutionnel (voir ci-dessous). À l'envoi, seules les lignes `envoye_le`, `statut` et `message_id` changent, et `service` /
`contact` sont posées si elles manquent ; `reponse_le` et la section `## Réponse` sont à vous, ou remplies par
`courrier_reponse_enregistrer` et `courrier_rattacher`, qui ajoutent toujours en fin de note et tiennent la ligne
`rattaches` (messages déjà rangés). Une relance ou une réponse envoyée ajoute une ligne datée en fin de la note
d'origine, et `relance_le`.

### Courrier institutionnel sans personne

Certains courriers ne concernent aucune personne de l'arbre : demande d'accès à un site d'archives, question sur
un fonds ou sur les conditions de réutilisation. `courrier_proposer(sans_personne=true, service=…, objet=…,
corps=…)` les prépare sans `personne` (les deux ensemble : erreur ; ni l'un ni l'autre : refus). La note porte
`sans_personne: "oui"` à la place de `personne` et `personne_id`. Comme aucun sujet décédé ne peut alors justifier
un nom, les règles sont plus strictes que pour un courrier ordinaire, au brouillon et de nouveau à l'envoi sur la
note relue :

- refus si l'objet ou le texte nomme une personne présumée vivante de l'arbre, quel que soit
  `GENEALOGISTE_VIVANTS_RECHERCHE`. Votre signature compte : si vous figurez dans votre arbre, posez
  `GENEALOGISTE_SIGNATAIRE=<votre identifiant>` dans votre configuration. Cette personne, et elle seule, peut
  alors être nommée dans un courrier sans personne ; un homonyme vivant, un autre vivant ou une personne exclue
  restent refusés, et le réglage n'a aucun effet sur les recherches ni sur les autres courriers ;
- le destinataire est un contact vérifié d'une fiche du répertoire de catégorie mairie, archives ou paroisse,
  enregistré avec sa source (`repertoire_rechercher` : annuaire officiel ; `repertoire_enregistrer` sinon). Une
  adresse libre, une fiche « autre », un contact « à vérifier », un contact sans ligne « source » ou une adresse
  seulement apprise d'un envoi sont refusés, quel que soit `GENEALOGISTE_VIVANTS_CONTACT` ;
- une relance ou une réponse (`courrier_repondre`) dans le fil d'un tel courrier reste sans personne et suit les
  mêmes règles ; y passer `personne` est une erreur.

La réponse de `courrier_proposer` et de `courrier_repondre` porte `sans_personne` (vrai ou faux).

Retirer `personne_id` d'une note ordinaire n'en fait pas un courrier sans personne : sans la ligne
`sans_personne: "oui"`, l'envoi est refusé.

`destinataire` porte toujours l'adresse **en clair**, même quand elle vient du répertoire : c'est elle que vous
relisez et c'est à elle que le courrier part. Si la fiche change entre le brouillon et l'envoi, l'envoi suit la
note, pas la fiche.

## Réglages

À écrire dans le `.env` local (`<données>/.env`, ou le fichier désigné par `GENEALOGISTE_ENV_FILE`), jamais dans
le dépôt ni dans une conversation.

| Variable | Rôle | Défaut |
|---|---|---|
| `GENEALOGISTE_SMTP_HOTE` | serveur SMTP de votre fournisseur (nom d'hôte seul) | requis |
| `GENEALOGISTE_SMTP_PORT` | port | 587, ou 465 en `ssl` |
| `GENEALOGISTE_SMTP_UTILISATEUR` | identifiant du compte | requis |
| `GENEALOGISTE_SMTP_MOT_DE_PASSE` | mot de passe ; de préférence un **mot de passe d'application** dédié, révocable | requis |
| `GENEALOGISTE_SMTP_EXPEDITEUR` | adresse d'expédition (`From`) | requis |
| `GENEALOGISTE_SMTP_SECURITE` | `starttls` ou `ssl` (TLS implicite) | `ssl` si le port est 465, sinon `starttls` |
| `GENEALOGISTE_SMTP_COPIE` | `aucune`, `cci` (copie cachée à l'expéditeur) ou `imap` (dépôt dans le dossier des envoyés) | `aucune` |
| `GENEALOGISTE_SMTP_IMAP_HOTE` | serveur IMAP pour `imap` (même compte, TLS, port `GENEALOGISTE_SMTP_IMAP_PORT`, 993) | l'hôte SMTP |
| `GENEALOGISTE_SMTP_IMAP_DOSSIER` | dossier des envoyés (`Sent`, `Envoyés`, `Sent Items`… : le nom exact du serveur) | `Sent` |
| `GENEALOGISTE_SMTP_RELEVE` | relève des réponses : `non`, `entetes` ou `texte` (voir « Réponses reçues ») | `non` |
| `GENEALOGISTE_SMTP_IMAP_RECEPTION` | dossier de réception lu par la relève | `INBOX` |
| `GENEALOGISTE_SMTP_RELEVE_DOMAINES` | domaines d'expéditeurs admis parmi les messages non rattachés, séparés par des virgules | aucun filtre |
| `GENEALOGISTE_SMTP_BOITE_DEDIEE` | `oui` : la boîte ne sert qu'à la généalogie ; autorise `courrier_synchroniser` (voir « Boîte dédiée ») | `non` |

Beaucoup de fournisseurs rangent eux-mêmes dans « Envoyés » ce qui part par SMTP : essayer d'abord sans copie. Une
copie IMAP en échec n'annule pas l'envoi : la réponse le signale (`copie : ÉCHEC…`) et `envoye_le` est renseigné.

`make check` et `diagnostic` n'affichent que « présent » ou « absent » pour chaque variable, hôte et compte
compris. L'adresse d'envoi (`GENEALOGISTE_SMTP_EXPEDITEUR`, sans le nom affiché) fait exception : `courrier_proposer`
et `courrier_repondre` la rendent (champ `expediteur`, vide si la variable est absente ou invalide), et
`courrier_envoyer` la rappelle après un envoi réussi. Elle figure dans l'en-tête de chaque courrier envoyé, et vous
devez pouvoir vérifier, avant de donner votre accord, de quelle boîte le courrier partira. Hôte, compte et mot de passe ne sont jamais renvoyés.

## Ce qui est garanti

Détail et tests : [securite.md](securite.md#courrier-smtp--identifiants-hors-du-modèle).

- Les identifiants sont lus par `courrier/smtp.py` au moment de l'envoi. Ils n'entrent pas dans la configuration
  du serveur et ne sont jamais renvoyés au modèle, journalisés ni écrits dans une note (seule l'adresse d'envoi
  est montrée, champ `expediteur`) ; un message d'erreur passe
  par un masquage du mot de passe (brut, base64, encodé dans une URL).
- Connexion toujours chiffrée, certificat et nom d'hôte vérifiés ; sans STARTTLS, rien ne part.
- Un courrier sans personne (`sans_personne`) ne nomme aucun vivant de l'arbre et ne part que vers un contact
  vérifié et sourcé d'une mairie, d'archives ou d'une paroisse du répertoire, quels que soient les réglages des
  vivants ; contrôles rejoués à l'envoi.
- Un appel = un courrier, un destinataire, un accord. Pas de second envoi d'une note déjà envoyée. Aucune réponse
  automatique : `courrier_repondre` ne fait qu'un brouillon.
- La boîte n'est jamais modifiée (lecture seule) ; la lecture d'un texte reçu et tout envoi demandent votre accord.
- Ce qui vient d'un message est inerte dans vos notes, et le serveur ne suit aucun lien ni n'ouvre aucune pièce.
- L'adresse n'est jamais devinée : elle vient de vous, du site officiel du service ou de l'Annuaire de
  l'administration, et sa source est écrite dans la fiche. Une adresse apprise d'une réponse reçue ne sert à rien
  tant que vous ne l'avez pas validée.
- Refus pour une personne présumée vivante, à la création du brouillon puis de nouveau à l'envoi, sur la note
  telle qu'elle est. Avec `GENEALOGISTE_VIVANTS_RECHERCHE` ouvert, le courrier à un service au sujet d'un vivant
  est accepté : brouillon et envoi portent `mise_en_garde`, l'entrée du journal la marque `vivants` ; l'accord
  par envoi ne change pas. Tant que `GENEALOGISTE_VIVANTS_CONTACT` vaut `non` (défaut), ce courrier, comme tout
  courrier dont l'objet ou le texte nomme un vivant de l'arbre, n'est accepté que vers un **contact vérifié
  d'une fiche du répertoire dont la catégorie est un service institutionnel** (`mairie`, `archives` ou
  `paroisse` ; `service=…`, ou l'adresse même de ce contact) : une adresse libre est refusée, comme le contact
  d'une fiche de catégorie `autre` (elle peut être celle d'un particulier, par exemple créée d'office après un
  envoi au sujet d'un défunt) et comme une adresse que la fiche d'une mairie, d'archives ou d'une paroisse n'a
  apprise que d'un envoi (contact dont la source commence par « adresse du courrier envoyé » : le nom affiché
  du destinataire ne prouve pas que l'adresse est celle du service),
  au brouillon (`courrier_proposer`, `courrier_repondre` : rien n'est écrit) puis de nouveau à l'envoi, sur le
  destinataire lu dans la note (aucune connexion). Enregistrer d'abord le service (`repertoire_rechercher` pour
  une mairie ou des archives départementales, `repertoire_enregistrer` sinon) ; pour une adresse apprise d'un
  envoi, la contrôler sur le site officiel du service puis écrire vous-même sa source dans la fiche, à la place
  de « adresse du courrier envoyé… » (`repertoire_enregistrer` ne modifie pas un contact existant). Avec
  `GENEALOGISTE_VIVANTS_CONTACT=oui`, l'adresse libre et la fiche `autre` sont admises (sauf courrier sans personne). Un courrier au sujet d'un défunt qui ne nomme
  aucun vivant n'est pas concerné. Une personne exclue (`marquer_exclu`), sujet du courrier ou nommée dans son
  destinataire, son objet ou son texte, est refusée dans tous les cas
  ([personnes vivantes](securite.md#recherche-de-personnes-vivantes--deux-réglages)).
- Refus avec `GENEALOGISTE_ECRITURE=interdite` (campagne sans surveillance) et en mode hors ligne.
- Chaque envoi, réussi ou non, est tracé au journal de recherche (source `courrier` : id, adresse, objet ; jamais
  le texte).

## Erreurs courantes

| Message | Remède |
|---|---|
| Envoi SMTP non configuré | définir les variables nommées dans le `.env` local, puis redémarrer le serveur MCP (`/mcp`) |
| Authentification refusée (code 535) | identifiant ou mot de passe ; créer un mot de passe d'application si le compte a la double authentification |
| Le serveur ne propose pas STARTTLS | `GENEALOGISTE_SMTP_SECURITE=ssl` et port 465 |
| Certificat du serveur refusé | nom d'hôte erroné ou certificat invalide ; la vérification ne se désactive pas |
| Relève des réponses désactivée | définir `GENEALOGISTE_SMTP_RELEVE=entetes` ou `texte`, puis redémarrer le serveur MCP |
| reference périmée | le serveur a renuméroté la boîte : relancer `courrier_releve` |
| Message déjà rattaché au courrier « … » | un message ne se rattache qu'une fois ; corriger au besoin `rattaches` dans la note |
| Ce message n'est pas dans la fenêtre de la relève | il a été reçu avant l'envoi du courrier, ou dépasse les plafonds |
| Copie locale réservée à une boîte dédiée | définir `GENEALOGISTE_SMTP_BOITE_DEDIEE=oui` si la boîte ne sert qu'à la généalogie |
| choix_requis | le message demande une réponse à une autre adresse : choisir, puis rappeler avec `destinataire` |
| Destinataire NON VÉRIFIÉ | contrôler l'adresse avant d'accorder l'envoi ; l'ajouter au répertoire avec sa source si elle est bonne |
| Refus : personne présumée vivante | le courrier doit concerner une personne décédée de l'arbre et la nommer (ou `GENEALOGISTE_VIVANTS_RECHERCHE` ouvert par vous, pour un courrier à un service) |
| Refus : adresse hors du répertoire, fiche de catégorie `autre`, ou adresse apprise d'un envoi (source « adresse du courrier envoyé »), pour un courrier qui concerne ou nomme un vivant | adresse apprise d'un envoi : la contrôler puis écrire sa vraie source dans la fiche ; sinon écrire à un service institutionnel (mairie, archives, paroisse) désigné par `service=…` après l'avoir enregistré (`repertoire_rechercher`, `repertoire_enregistrer`) ; écrire à un particulier demande `GENEALOGISTE_VIVANTS_CONTACT=oui`, posé par vous |
| La fiche a plusieurs contacts | préciser `contact` (les noms sont rendus dans `candidats`) |
| Contact « à vérifier » | contrôler l'adresse, puis retirer la ligne `statut` de la fiche dans Obsidian |
| Aucune fiche de service | `repertoire_rechercher` (mairie, archives départementales) ou `repertoire_enregistrer` |
