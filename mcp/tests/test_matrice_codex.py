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


def test_diagnostic_local_sans_prelecture_arbre():
    racine = Path(__file__).resolve().parents[2]
    routeur = (racine / "skills/genealogiste/SKILL.md").read_text()
    demarrage = routeur.split("1. ", 1)[1].split("2. ", 1)[0]
    diagnostic, autres_parcours = demarrage.split("Pour les autres parcours", 1)
    assert "`diagnostic(reseau=false)`" in diagnostic
    assert "arbre_info" not in diagnostic
    assert "`arbre_info`" in autres_parcours
    commande = (racine / "commands/diagnostic.md").read_text()
    assert "En mode réseau" in commande.split("appeler `diagnostic(vivants=true)`", 1)[0]
