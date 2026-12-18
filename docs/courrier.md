# Courrier aux mairies et aux archives

Outils MCP (#470, #473, #476) pour les demandes qui ne se font pas en ligne : copie d'un acte encore en mairie, recherche
dans un fonds non numérisé, demande de dérogation. Le brouillon est une note Obsidian ; l'envoi part de **votre**
boîte, par SMTP, **un courrier à la fois et après votre accord**.

| Outil | Classe | Effet |
|---|---|---|
| `courrier_proposer(personne, destinataire, objet, corps, service, contact)` | proposition (sans confirmation) | crée la note `<notes>/courriers/<id>.md` ; `destinataire` **ou** `service` (+ `contact`) du répertoire ; liste les courriers déjà adressés au service ; rien n'est envoyé |
| `courrier_envoyer(id)` | écriture (accord demandé à chaque appel) | envoie le courrier de la note à son seul destinataire, renseigne `envoye_le`, puis met à jour la fiche du service |
| `courrier_releve(jours)` | écriture (accord demandé à chaque appel) | liste, en lecture seule, les réponses reçues rattachées à un courrier envoyé ; aucun texte de message |
| `courrier_reponse_enregistrer(id, reference)` | écriture (accord demandé à chaque appel) | range une réponse dans la note de son courrier, renseigne `reponse_le`, dépose les pièces jointes admises, met à jour la fiche du service |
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
   obligatoire, et jamais une personne présumée vivante. Le destinataire se désigne de deux façons, l'une ou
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
| `courrier_envoyer` | `dernier_usage` ; fiche créée si le service est nouveau (nom du destinataire, catégorie déduite du nom) ; adresse du courrier ajoutée comme contact si la fiche ne l'a pas ; lien `service` posé dans la note |
| `courrier_reponse_enregistrer` | `derniere_reponse` ; expéditeur inconnu de la fiche ajouté comme contact **« à vérifier »**, avec les numéros de téléphone relevés dans sa réponse |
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
courrier envoyé n'est jamais lu par l'assistant, même si on lui en donne la référence.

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

## La note

`id` est le nom de la note, sans extension : `2026-12-17 Mairie de Somain - Demande de copie d'un acte de décès`.
Une note existante n'est jamais écrasée (suffixe ` (2)`).

```markdown
---
type: "courrier"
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
porte `personne_id`. À l'envoi, seules les lignes `envoye_le` et `message_id` changent, et `service` / `contact`
sont posées si elles manquent ; `reponse_le` et la section `## Réponse` sont à vous, ou remplies par
`courrier_reponse_enregistrer`, qui ajoute toujours en fin de note.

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

Beaucoup de fournisseurs rangent eux-mêmes dans « Envoyés » ce qui part par SMTP : essayer d'abord sans copie. Une
copie IMAP en échec n'annule pas l'envoi : la réponse le signale (`copie : ÉCHEC…`) et `envoye_le` est renseigné.

`make check` et `diagnostic` n'affichent que « présent » ou « absent » pour chaque variable, hôte et compte
compris.

## Ce qui est garanti

Détail et tests : [securite.md](securite.md#courrier-smtp--identifiants-hors-du-modèle).

- Les identifiants sont lus par `courrier/smtp.py` au moment de l'envoi. Ils n'entrent pas dans la configuration
  du serveur et ne sont jamais renvoyés au modèle, journalisés ni écrits dans une note ; un message d'erreur passe
  par un masquage du mot de passe (brut, base64, encodé dans une URL).
- Connexion toujours chiffrée, certificat et nom d'hôte vérifiés ; sans STARTTLS, rien ne part.
- Un appel = un courrier, un destinataire, un accord. Pas de second envoi d'une note déjà envoyée.
- L'adresse n'est jamais devinée : elle vient de vous, du site officiel du service ou de l'Annuaire de
  l'administration, et sa source est écrite dans la fiche. Une adresse apprise d'une réponse reçue ne sert à rien
  tant que vous ne l'avez pas validée.
- Refus pour une personne présumée vivante, à la création du brouillon puis de nouveau à l'envoi, sur la note
  telle qu'elle est.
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
| Refus : personne présumée vivante | le courrier doit concerner une personne décédée de l'arbre et la nommer |
| La fiche a plusieurs contacts | préciser `contact` (les noms sont rendus dans `candidats`) |
| Contact « à vérifier » | contrôler l'adresse, puis retirer la ligne `statut` de la fiche dans Obsidian |
| Aucune fiche de service | `repertoire_rechercher` (mairie, archives départementales) ou `repertoire_enregistrer` |
