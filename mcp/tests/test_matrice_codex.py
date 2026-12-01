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
