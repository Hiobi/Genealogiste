---
description: Arbre descendant en liste et Mermaid
argument-hint: <id> [générations=3]
---
Descendance de : **$ARGUMENTS**

1. `arbre_descendance(id, n, "liste")` et `arbre_descendance(id, n, "mermaid")`.
2. Afficher la descendance indentée (unions, enfants, dates) et le diagramme Mermaid.
3. Les vivants apparaissent « Vivant » : ne pas chercher à les identifier, sauf si l'utilisateur le demande
   avec `GENEALOGISTE_VIVANTS_RECHERCHE` ouvert (`diagnostic(reseau=false)`, contrôle `vivants_reglages` ;
   relayer la `mise_en_garde` des réponses). Jamais une personne exclue (`marquer_exclu`), et rien d'un vivant
   dans une publication : l'export ci-dessous reste masqué.
4. Proposer l'export SVG (`arbre_exporter("svg_desc", id=…)`).
