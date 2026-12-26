"""Sonde passive des visionneuses (scripts/sonder_visionneuses.py) : classement d'une réponse, sans réseau."""

from __future__ import annotations

import importlib.util
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("sonder_visionneuses", RACINE / "scripts" / "sonder_visionneuses.py")
sonde = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sonde)
PAGE = (Path(__file__).parent / "fixtures" / "naoned_defi" / "verification.html").read_text(encoding="utf-8")


def test_page_de_verification_naoned_classee_a_part():
    # #489 : la page était rangée dans « autre » le 2026-12-26.
    assert sonde.classer(200, PAGE) == "verification_naoned"
    assert sonde.classer(200, "<html><p>js_challenge_pow</p></html>") == "autre"


def test_classes_existantes_inchangees():
    assert sonde.classer(400, '{"message": "Unable to handle this request"}') == "naoned_api"
    assert sonde.classer(200, "<script>window.location.href='/redirect_X/ark';</script>") == "redirection_js"
    assert sonde.classer(403, "<title>Just a moment...</title>") == "cloudflare"
    assert sonde.classer(200, '<script id="anubis_challenge"></script>') == "anubis"
    assert sonde.classer(404, "") == "autre"
    assert sonde.classer(None, "") == "injoignable"
