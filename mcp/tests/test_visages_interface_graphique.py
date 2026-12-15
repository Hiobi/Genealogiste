"""Recette Tk facultative sur affichage local et images synthétiques."""

import os

import pytest
from PIL import Image

from genealogiste_mcp.visages import Photo
from genealogiste_mcp.visages_interface import PortraitAComparer, confirmer_diff, revoir, revoir_groupe

pytestmark = pytest.mark.skipif(os.environ.get("GENEALOGISTE_TEST_TK") != "1", reason="affichage Tk facultatif")


def _photo():
    return Photo(Image.new("RGB", (40, 50), "white"), "a" * 64, (40, 50), 1)


def _controle_fenetre(monkeypatch, action):
    import tkinter as tk
    from tkinter import messagebox

    def erreur(titre, message):
        raise AssertionError(f"{titre}: {message}")

    monkeypatch.setattr(messagebox, "showerror", erreur)
    errors = []
    original = tk.Tk.mainloop

    def pilote(fenetre, *args, **kwargs):
        def agir():
            try:
                action(fenetre)
            except BaseException as exc:
                errors.append(exc)
                fenetre.destroy()

        fenetre.after(100, agir)
        original(fenetre, *args, **kwargs)
        if errors:
            raise errors[0]

    monkeypatch.setattr(tk.Tk, "mainloop", pilote)


def _widgets(racine):
    resultat = []
    for enfant in racine.winfo_children():
        resultat.append(enfant)
        resultat.extend(_widgets(enfant))
    return resultat


def _bouton(racine, titre):
    return next(w for w in _widgets(racine) if w.winfo_class() == "TButton" and w.cget("text") == titre)


def test_fenetre_accepter_candidat(monkeypatch):
    def agir(racine):
        entries = [w for w in _widgets(racine) if w.winfo_class() == "TEntry"]
        entries[4].insert(0, "comparaison humaine")
        _bouton(racine, "Accepter").invoke()

    _controle_fenetre(monkeypatch, agir)
    photo = _photo()
    choix = revoir(photo, (1, 2, 20, 25), [PortraitAComparer("I1", 0.7, photo, (1, 2, 20, 25))],
                   seuil=0.5, marge=0.1)
    assert (choix.personne, choix.decision, choix.justification, choix.manuelle) == (
        "I1", "accepte", "comparaison humaine", False)


def test_correction_impose_identification_manuelle(monkeypatch):
    def agir(racine):
        entries = [w for w in _widgets(racine) if w.winfo_class() == "TEntry"]
        entries[0].delete(0, "end")
        entries[0].insert(0, "3")
        _bouton(racine, "Corriger le cadre").invoke()
        liste = next(w for w in _widgets(racine) if w.winfo_class() == "TCombobox")
        assert str(liste.cget("state")) == "disabled"
        apercu = next(w for w in _widgets(racine) if w.winfo_class() == "TLabel"
                      and w.cget("text") == "Comparaison indisponible")
        assert not apercu.cget("image")
        entries[0].delete(0, "end")
        entries[0].insert(0, "1")
        _bouton(racine, "Corriger le cadre").invoke()
        assert str(liste.cget("state")) == "readonly"
        assert any(w.winfo_class() == "TLabel" and w.cget("text") == "Portrait de référence · I1"
                   and w.cget("image") for w in _widgets(racine))
        entries[0].delete(0, "end")
        entries[0].insert(0, "3")
        _bouton(racine, "Corriger le cadre").invoke()
        entries[4].insert(0, "cadre corrigé")
        entries[5].insert(0, "I2")
        _bouton(racine, "Identifier manuellement").invoke()

    _controle_fenetre(monkeypatch, agir)
    photo = _photo()
    choix = revoir(photo, (1, 2, 20, 25), [PortraitAComparer("I1", 0.7, photo, (1, 2, 20, 25))],
                   seuil=0.5, marge=0.1)
    assert (choix.personne, choix.manuelle, choix.cadre) == ("I2", True, (3, 2, 20, 25))


def test_exclusion_groupe(monkeypatch):
    def agir(racine):
        liste = next(w for w in _widgets(racine) if w.winfo_class() == "TCombobox")
        liste.current(1)
        _bouton(racine, "Exclure le visage sélectionné de ce groupe").invoke()

    _controle_fenetre(monkeypatch, agir)
    photo = _photo()
    resultat = revoir_groupe([(identifiant, photo, (1, 2, 20, 25)) for identifiant in ("a", "b", "c")])
    assert resultat == [("b", "a"), ("b", "c")]


@pytest.mark.parametrize(("bouton", "attendu"), [("Approuver et appliquer ce diff", True), ("Annuler", False)])
def test_accord_sur_diff(monkeypatch, bouton, attendu):
    def agir(racine):
        texte = next(w for w in _widgets(racine) if w.winfo_class() == "Text")
        assert "diff synthétique" in texte.get("1.0", "end")
        assert "avertissement synthétique" in texte.get("1.0", "end")
        _bouton(racine, bouton).invoke()

    _controle_fenetre(monkeypatch, agir)
    assert confirmer_diff("diff synthétique", ["avertissement synthétique"]) is attendu
