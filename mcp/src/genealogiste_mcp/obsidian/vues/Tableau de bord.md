---
type: tableau_de_bord
---
# Tableau de bord généalogique

Requêtes **Dataview** (extension communautaire) sur les fiches générées par Genealogiste. Sans Dataview,
ouvrir plutôt `Genealogiste.base` (Obsidian Bases, intégré). Fichier remplacé par les versions suivantes
tant qu'il n'est pas modifié ; une copie modifiée est conservée.

## Ascendance (Sosa)

```dataview
TABLE sosa AS "Sosa", naissance, deces, statut
WHERE type = "personne" AND sosa
SORT sosa ASC
```

## À reprendre : preuve faible

```dataview
TABLE statut, sosa AS "Sosa", naissance, deces
WHERE type = "personne" AND contains(list("non_source", "hypothese", "contradictoire", "refute"), statut)
SORT sosa ASC, file.name ASC
```

## Personnes sans aucune source

```dataview
LIST
WHERE type = "personne" AND !vivant AND length(sources) = 0
SORT file.name ASC
```

## Recherches en cours

```dataview
TABLE personne, date, etat
WHERE type = "recherche" AND etat != "close" AND !contains(file.folder, "_genealogiste")
SORT date DESC
```

## Courriers sans réponse

Courriers envoyés, sans réponse enregistrée et non clos (`statut: clos` dans la note pour en sortir un).

```dataview
TABLE service, destinataire, envoye_le, relance_le, objet
WHERE type = "courrier" AND envoye_le AND !reponse_le AND !suite_de AND statut != "clos" AND !contains(file.folder, "_genealogiste")
SORT envoye_le ASC
```

## Courriers sans réponse depuis 30 jours

À relancer : aucun signe depuis la dernière relance, à défaut depuis l'envoi. Le seuil se règle dans la requête
(`dur(30 days)`).

```dataview
TABLE service, destinataire, envoye_le, relance_le, objet
WHERE type = "courrier" AND envoye_le AND !reponse_le AND !suite_de AND statut != "clos" AND date(today) - default(relance_le, envoye_le) >= dur(30 days) AND !contains(file.folder, "_genealogiste")
SORT default(relance_le, envoye_le) ASC
```

## Boîte dédiée : derniers messages reçus

Copie locale écrite par `courrier_synchroniser`. `de` est l'adresse réelle de l'expéditeur ; `alertes` liste les
signes d'hameçonnage relevés. Un message se lit dans sa note : son texte y est dans un bloc de code.

```dataview
TABLE de, objet, date, expediteur_connu, alertes, courrier
WHERE type = "message" AND dossier = "recus" AND !contains(file.folder, "_genealogiste")
SORT date DESC
LIMIT 30
```

## Répertoire des services

```dataview
TABLE categorie, code, site, dernier_usage, derniere_reponse
WHERE type = "service" AND !contains(file.folder, "_genealogiste")
SORT categorie ASC, file.name ASC
```

## Fiches mises à jour récemment

```dataview
TABLE type, mis_a_jour
WHERE mis_a_jour
SORT mis_a_jour DESC
LIMIT 20
```
