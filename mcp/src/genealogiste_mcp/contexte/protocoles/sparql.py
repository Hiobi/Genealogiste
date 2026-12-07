"""Protocole SPARQL (#344) : lecture d'une réponse de requête SELECT au format ``application/sparql-results+json``.

Réponse attendue (relevée sur le point d'accès de Persée le 2026-12-07) :
``{"head": {"vars": [...]}, "results": {"bindings": [{"var": {"type": "uri|literal", "value": "…"}}]}}``. Une
variable non liée (OPTIONAL sans valeur) est absente de la ligne. Toute autre forme lève ``ReponseInvalide``.
"""

from __future__ import annotations

from . import ReponseInvalide

__all__ = ["lignes", "litteral"]


def litteral(texte: str) -> str:
    """Littéral SPARQL entre guillemets doubles : barres obliques inverses, guillemets et sauts de ligne
    neutralisés (aucune valeur ne peut sortir du littéral)."""
    t = (texte or "").replace("\\", " ").replace('"', " ").replace("\n", " ").replace("\r", " ")
    return f'"{t}"'


def lignes(contenu) -> list[dict[str, str]]:
    """Lignes d'une réponse SELECT : variable -> valeur (texte), variables non liées omises."""
    if not isinstance(contenu, dict):
        raise ReponseInvalide("réponse SPARQL : objet JSON attendu")
    resultats = contenu.get("results")
    liaisons = resultats.get("bindings") if isinstance(resultats, dict) else None
    if not isinstance(contenu.get("head"), dict) or not isinstance(liaisons, list):
        raise ReponseInvalide("réponse SPARQL sans head ni results.bindings")
    out = []
    for ligne in liaisons:
        if not isinstance(ligne, dict):
            continue
        out.append({var: str(v["value"]).strip() for var, v in ligne.items()
                    if isinstance(v, dict) and isinstance(v.get("value"), (str, int, float))
                    and not isinstance(v.get("value"), bool) and str(v["value"]).strip()})
    return out
