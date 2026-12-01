"""La matrice suivie recense les outils réellement distribués."""

import re
from pathlib import Path

from genealogiste_mcp.outils import OUTILS


def test_inventaire_matrice_couvre_le_catalogue():
    matrice = (Path(__file__).resolve().parents[2] / "docs" / "matrice-codex.md").read_text()
    inventaire = matrice.split("## Inventaire nominatif MCP", 1)[1]
    for classe in ("lecture", "collecte", "proposition", "ecriture"):
        ligne = next(line for line in inventaire.splitlines() if line.startswith(f"- **{classe}**"))
        noms = set(re.findall(r"`([^`]+)`", ligne))
        assert noms == {nom for nom, (_, categorie) in OUTILS.items() if categorie == classe}


def test_parcours_explicites_de_la_matrice_referencent_les_commandes():
    racine = Path(__file__).resolve().parents[2]
    matrice = (racine / "docs" / "matrice-codex.md").read_text()
    attendus = set(re.findall(
        r"\| \[([^]]+)\]\(\.\./commands/[^)]+\) \| Explicite dans genealogiste, à tester \|", matrice
    ))
    skill = (racine / "skills" / "genealogiste" / "SKILL.md").read_text()
    liens = set(re.findall(r"\]\(\.\./\.\./commands/([^/)]+)\.md\)", skill))
    assert attendus == liens
