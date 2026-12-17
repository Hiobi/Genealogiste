# Courrier aux mairies et aux archives

Deux outils MCP (#470) pour les demandes qui ne se font pas en ligne : copie d'un acte encore en mairie, recherche
dans un fonds non numérisé, demande de dérogation. Le brouillon est une note Obsidian ; l'envoi part de **votre**
boîte, par SMTP, **un courrier à la fois et après votre accord**.

| Outil | Classe | Effet |
|---|---|---|
| `courrier_proposer(personne, destinataire, objet, corps)` | proposition (sans confirmation) | crée la note `<notes>/courriers/<id>.md` ; rien n'est envoyé |
| `courrier_envoyer(id)` | écriture (accord demandé à chaque appel) | envoie le courrier de la note à son seul destinataire, puis renseigne `envoye_le` |
| `courrier_releve(jours)` | écriture (accord demandé à chaque appel) | liste, en lecture seule, les réponses reçues rattachées à un courrier envoyé ; aucun texte de message |
| `courrier_reponse_enregistrer(id, reference)` | écriture (accord demandé à chaque appel) | range une réponse dans la note de son courrier, renseigne `reponse_le`, dépose les pièces jointes admises |

Le courrier papier (lettre recommandée en ligne) est hors périmètre. Il n'y a pas d'annuaire embarqué : l'adresse
du service est fournie par vous, ou relevée sur son site officiel ; elle n'est jamais devinée.

## Parcours

1. `communicabilite(document, …, lieu, personne)` dit si l'acte est communicable et en ligne, et rend sinon un
   modèle de texte.
2. `courrier_proposer` enregistre le brouillon. `personne` est l'identifiant de l'arbre de la personne concernée :
   obligatoire, et jamais une personne présumée vivante. `destinataire` est **une** adresse,
   `Mairie de Somain <etat-civil@exemple.fr>` ou l'adresse seule. `corps` est le texte brut complet, signature
   comprise.
3. Vous relisez la note, et la corrigez au besoin dans Obsidian : **le texte envoyé est celui de la section
   `## Texte envoyé` au moment de l'envoi**.
4. `courrier_envoyer(id)` : Claude Code vous demande l'accord (hook), puis le serveur envoie et écrit
   `envoye_le`. La vue « Courriers sans réponse » du tableau de bord liste alors le courrier jusqu'à ce que vous
   renseigniez `reponse_le`.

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
défaut, par adresse : l'expéditeur est le destinataire du courrier et le message est postérieur à l'envoi. Un
message qui ne se rattache à aucun courrier envoyé n'est jamais lu par l'assistant, même si on lui en donne la
référence.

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
porte `personne_id`. À l'envoi, seules les lignes `envoye_le` et `message_id` changent ; `reponse_le` et la section
`## Réponse` sont à vous, ou remplies par `courrier_reponse_enregistrer`, qui ajoute toujours en fin de note.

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
