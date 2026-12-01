"""Le paquet Codex reste inerte jusqu'au chargement de la politique native."""

import importlib.util
import json
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("configurer_codex", ROOT / "scripts/configurer_codex.py")
configurer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(configurer)


def test_paquet_codex_sans_hooks_ni_mcp_implicites():
    manifest = json.loads((ROOT / "plugin.json").read_text())
    assert manifest["extensions"]["com.openai"]["hooks"] == []
    assert json.loads((ROOT / "mcp.json").read_text())["mcpServers"] == {}
    # Claude garde son serveur (déclaré dans son manifeste, pas en portée projet) et ses confirmations.
    assert "genealogiste" in json.loads((ROOT / ".claude-plugin/plugin.json").read_text())["mcpServers"]
    assert not (ROOT / ".mcp.json").exists()
    assert json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]["PreToolUse"]


def test_profil_demande_approbation_de_tous_les_outils(tmp_path):
    data = tmp_path / 'privé "famille"'
    cfg = tomllib.loads(configurer.profil(data))
    assert cfg["approvals_reviewer"] == "user"
    mcp = cfg["mcp_servers"]["genealogiste"]
    assert mcp["default_tools_approval_mode"] == "prompt"
    assert "tools" not in mcp  # aucune exemption implicite pour une écriture auxiliaire
    assert mcp["required"] is True
    assert mcp["env"]["GENEALOGISTE_DATA_DIR"] == str(data)
    assert mcp["args"][-2:] == [str(ROOT / "mcp"), "genealogiste-mcp"]
    assert not data.exists()  # générer la config ne crée pas les données


@pytest.mark.parametrize("data", [ROOT, ROOT / "donnees"])
def test_profil_refuse_donnees_dans_plugin(data):
    with pytest.raises(ValueError, match="hors du dépôt"):
        configurer.profil(data)


def test_profil_resout_liens_symboliques(tmp_path):
    link = tmp_path / "lien"
    link.symlink_to(ROOT, target_is_directory=True)
    with pytest.raises(ValueError, match="hors du dépôt"):
        configurer.profil(link / "donnees")


@pytest.mark.parametrize("texte, attendu", [
    ("codex-cli 0.166.0", True),
    ("codex-cli 0.169.0", True),
    ("codex-cli 0.169.3", True),
    ("codex-cli 0.165.9", False),
    ("codex-cli 0.170.0", False),
    ("codex-cli 1.0.0", False),
    ("codex-cli 0.169.0-alpha.1", False),
    ("autre 0.169.0", False),
    ("", False),
])
def test_recette_codex_plage_de_versions(monkeypatch, texte, attendu):
    """La recette native refuse une version de Codex CLI qui n'a pas été exécutée (#224)."""
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    spec_v = importlib.util.spec_from_file_location("verifier_codex", ROOT / "scripts/verifier_codex.py")
    verifier = importlib.util.module_from_spec(spec_v)
    spec_v.loader.exec_module(verifier)
    assert verifier.version_acceptee(texte) is attendu


def test_decouverte_signale_outils_absents_et_inattendus(monkeypatch):
    from unittest.mock import Mock

    from genealogiste_mcp.outils import OUTILS

    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    from verifier_codex import verifier_catalogue

    client = Mock()
    noms = (set(OUTILS) - {"arbre_info"}) | {"outil_inattendu"}
    client.rpc.return_value = {"data": [{"name": "genealogiste", "tools": {
        nom: {"name": nom} for nom in noms
    }}]}
    with pytest.raises(AssertionError) as erreur:
        verifier_catalogue(client, "fil")
    assert erreur.value.args[0] == {"absents": ["arbre_info"], "inattendus": ["outil_inattendu"]}
