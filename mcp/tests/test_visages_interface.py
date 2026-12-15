import sys

import pytest
from PIL import Image

from genealogiste_mcp.visages import Photo
from genealogiste_mcp.visages_interface import (
    _decoupe,
    _exiger_affichage_local,
    verifier_environnement_graphique,
)


def test_decoupe_preserve_original():
    photo = Photo(Image.new("RGB", (40, 30), "white"), "a" * 64, (40, 30), 1)
    original = photo.image.tobytes()
    assert _decoupe(photo, (2, 3, 10, 12)).size == (10, 12)
    assert photo.image.tobytes() == original
    with pytest.raises(ValueError, match="hors"):
        _decoupe(photo, (30, 20, 20, 20))


def test_refuse_affichage_x11_distant(monkeypatch):
    monkeypatch.setenv("DISPLAY", "localhost:10.0")
    with pytest.raises(RuntimeError, match="local"):
        _exiger_affichage_local()
    monkeypatch.setenv("DISPLAY", ":0")
    _exiger_affichage_local()


def test_refuse_avant_calcul_si_tk_absent(monkeypatch):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setitem(sys.modules, "tkinter", None)
    with pytest.raises(RuntimeError, match="Tkinter"):
        verifier_environnement_graphique()
