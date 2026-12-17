"""Courriers aux mairies et aux services d'archives (#470) : brouillon dans une note Obsidian, envoi SMTP.

- ``brouillons`` : note ``courriers/<id>.md`` (type: courrier), lue et mise à jour sans jamais toucher au texte
  libre ;
- ``smtp`` : seul module qui lit les identifiants ``GENEALOGISTE_SMTP_*`` ; il ne rend qu'un résultat (envoyé ou
  erreur nettoyée), jamais un réglage."""
