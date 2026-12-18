---
type: service
categorie:
nom:
site:
adresse:
code:
annuaire:
formulaires: []
verifie_le:
dernier_usage:
derniere_reponse:
---
# {{title}}

Ranger la fiche dans `repertoire/mairies`, `repertoire/archives`, `repertoire/paroisses` ou `repertoire/autres`.
`categorie` : mairie, archives, paroisse ou autre. `code` : code du référentiel d'archives (AD59, AN…), s'il existe.

## Contacts

### Nom ou fonction du contact
- courriel :
- téléphone :
- source : page officielle où l'adresse figure, ou « fournie par … »

## Informations pratiques

## Courriers

```dataview
TABLE contact, objet, envoye_le, reponse_le
FROM "courriers"
WHERE type = "courrier" AND service = this.file.link
SORT file.name DESC
```

## Notes
