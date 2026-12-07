"""Import Gramps Desktop (#269), suite : pertes listées objet par objet (``import.non_repris_detail``), marqueurs
``Sosa-*`` et notes générées non comptés comme perdus, zone d'attente d'un ``.gpkg`` retirée quand la proposition
est annulée, gardée quand elle est appliquée, signalée quand elle a expiré.

Fixtures : fixtures/gramps-desktop/ (arbre FICTIF écrit par la vraie bibliothèque Gramps) et
fixtures/gramps-objets-riches.json (objets synthétiques). L'arbre d'exemple de Gramps n'est pas versionné : le test
qui l'utilise s'ignore s'il est absent (téléchargé par make test-gramps-desktop).
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from genealogiste_mcp import server
from genealogiste_mcp.gramps import lecture_xml as lx
from genealogiste_mcp.gramps.mapping import GrampsDb

FIX = Path(__file__).parent / "fixtures"
DESKTOP = FIX / "gramps-desktop"
COMMIT_EXEMPLE = "2153e4fa4b0e4ddf7542f1c064c7820bc345a482"
_CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "genealogiste" / "gramps-desktop"
EXEMPLE = _CACHE / "exemple" / COMMIT_EXEMPLE / "example.gramps"


def riche() -> GrampsDb:
    return GrampsDb.from_objects(json.loads((FIX / "gramps-objets-riches.json").read_text(encoding="utf-8")))


def par_champ(detail: list[dict]) -> dict[str, dict]:
    return {e["champ"]: e for e in detail}


# ---------------------------------------------------------------------------- détail des pertes

@pytest.mark.parametrize("version", ["5.2", "6.0", "6.1"])
def test_detail_designe_les_objets_du_fichier(version, tmp_path):
    """Chaque chemin compté dans non_repris est détaillé par les identifiants Gramps des objets concernés."""
    _, info, _ = lx.importer(DESKTOP / f"gramps-{version}" / "famille.gramps", tmp_path, "t")
    detail = par_champ(info["non_repris_detail"])
    assert set(detail) == {k for k in info["non_repris"] if not k.startswith("Métadonnées.")}
    for champ in ("Person.address_list[]", "Person.urls[]", "Person.primary_name.suffix",
                  "Person.alternate_names.date"):
        assert detail[champ] == {"champ": champ, "perdues": 1, "exact": True, "objets": ["I0001"]}, champ
    assert detail["Repository.address_list[]"]["objets"] == ["R0001"]
    assert detail["Note.text.tags[]"]["objets"] == ["N0002"] and detail["Note.text.tags[]"]["exact"]
    assert "non_repris_detail_complet" not in info and not (tmp_path / "imports").exists()


def test_marqueurs_sosa_et_note_generee_ne_sont_pas_des_pertes(tmp_path):
    """Sosa-UID / Sosa-Statut relus et réécrits sous leur forme Genealogiste-* ne sont pas perdus ; la référence à
    une note générée (Sosa:auto), que l'import ne reprend pas, non plus."""
    _, info, _ = lx.importer(DESKTOP / "gramps-6.1" / "famille.gramps", tmp_path, "t")
    assert not any("Sosa-" in k or "Genealogiste-" in k for k in info["non_repris"]), info["non_repris"]
    assert "Person.note_list" not in info["non_repris"]
    db = riche()
    sosa = copy.deepcopy(db)
    for o in sosa.all("Person").values():
        for a in o.get("attribute_list") or []:
            if a["type"].get("string", "").startswith("Genealogiste-"):
                a["type"] = {**a["type"], "string": a["type"]["string"].replace("Genealogiste-", "Sosa-", 1)}
    assert lx.compter_contenu(sosa) == lx.compter_contenu(db)


def test_detail_objet_par_objet_et_porteurs():
    """Objets à identifiant stable (personne…) : seuls ceux qui perdent la valeur ; autres classes : les porteurs,
    exact seulement si le chemin est perdu en entier."""
    db = riche()
    assert lx.detail_pertes(db, db) == []
    moins = db.copy()
    p = next(iter(moins.all("Person").values()))
    p["address_list"] = []
    for ev in moins.all("Event").values():
        ev["description"] = ""
    detail = par_champ(lx.detail_pertes(db, moins))
    adr = detail["Person.address_list[]"]
    assert adr["exact"] and adr["objets"] == [p["gramps_id"]]
    desc = detail["Event.description"]
    porteurs = sorted(e["gramps_id"] for e in db.all("Event").values() if e.get("description"))
    assert desc["exact"] and desc["objets"] == porteurs
    # perte partielle sur une classe sans identifiant stable : porteurs, non exact
    partiel = db.copy()
    evs = [e for e in partiel.all("Event").values() if e.get("description")]
    assert len(evs) >= 2
    evs[0]["description"] = ""
    d = par_champ(lx.detail_pertes(db, partiel))["Event.description"]
    assert not d["exact"] and len(d["objets"]) == len(evs)


def test_detail_borne_et_liste_complete_ecrite(tmp_path, monkeypatch):
    monkeypatch.setattr(lx, "DETAIL_OBJETS_MAX", 0)
    _, info, _ = lx.importer(DESKTOP / "gramps-6.0" / "famille.gramps", tmp_path, "20260101-000000")
    assert all(e["objets"] == [] and e["objets_en_plus"] >= 1 for e in info["non_repris_detail"])
    complet = Path(info["non_repris_detail_complet"])
    assert complet.parent == tmp_path / "imports" / "gramps" and complet.name == "famille-20260101-000000-non-repris.json"
    lu = par_champ(json.loads(complet.read_text(encoding="utf-8")))
    assert lu["Person.address_list[]"]["objets"] == ["I0001"]
    texte = complet.read_text(encoding="utf-8")
    assert "DUPONT" not in texte and "Villefictive" not in texte  # identifiants et chemins seulement
    # jamais d'écrasement : un second import au même horodatage écrit un autre fichier
    _, info2, _ = lx.importer(DESKTOP / "gramps-6.0" / "famille.gramps", tmp_path, "20260101-000000")
    assert info2["non_repris_detail_complet"] != str(complet) and complet.is_file()


@pytest.mark.skipif(not EXEMPLE.is_file(), reason="arbre d'exemple de Gramps absent (make test-gramps-desktop)")
def test_arbre_exemple_chaque_perte_designee(tmp_path):
    _, info, _ = lx.importer(EXEMPLE, tmp_path, "t")
    detail = par_champ(info["non_repris_detail"])
    assert set(detail) == {k for k in info["non_repris"] if not k.startswith("Métadonnées.")}
    assert all(e["objets"] for e in detail.values())
    assert detail["Person.address_list[]"]["objets"] == ["I00044"]
    complet = par_champ(json.loads(Path(info["non_repris_detail_complet"]).read_text(encoding="utf-8")))
    assert all(len(complet[k]["objets"]) == len(e["objets"]) + e.get("objets_en_plus", 0) for k, e in detail.items())


def test_outil_import_avertit_du_detail(app):
    p = server.arbre_importer_gedcom(str(DESKTOP / "gramps-6.1" / "famille.gramps"), "remplacer")
    assert p["import"]["non_repris_detail"]
    assert any("non_repris_detail" in a for a in p["avertissements"])


# ---------------------------------------------------------------------------- zone d'attente d'un .gpkg

def _import_gpkg(app) -> tuple[dict, Path]:
    p = server.arbre_importer_gedcom(str(DESKTOP / "gramps-6.0" / "famille.gpkg"), "remplacer")
    assert "erreur" not in p, p
    return p, Path(p["import"]["medias"]["zone_attente"])


def test_annulation_retire_la_zone(app):
    p, zone = _import_gpkg(app)
    assert zone.is_dir() and (zone.parent / f"{zone.name}.jeton").read_text() == p["jeton"]
    r = server.arbre_annuler_proposition(p["jeton"])
    assert r == {"annulee": True, "zone_attente_retiree": str(zone)}
    assert not zone.exists() and not (zone.parent / f"{zone.name}.jeton").exists()
    assert server.arbre_annuler_proposition(p["jeton"]) == {"annulee": False}


def test_application_garde_la_zone(app):
    p, zone = _import_gpkg(app)
    assert "erreur" not in server.arbre_appliquer(p["jeton"])
    assert zone.is_dir() and not (zone.parent / f"{zone.name}.jeton").exists()
    assert server.arbre_annuler_proposition(p["jeton"]) == {"annulee": False} and zone.is_dir()
    # un import suivant ne la signale pas comme abandonnée
    p2, zone2 = _import_gpkg(app)
    assert "zones_abandonnees" not in p2["import"]
    server.arbre_annuler_proposition(p2["jeton"])


def test_zone_d_une_proposition_expiree_signalee_jamais_supprimee(app):
    p, zone = _import_gpkg(app)
    app.backend.tokens._path(p["jeton"]).unlink()  # expirée (purgée)
    p2, zone2 = _import_gpkg(app)
    assert p2["import"]["zones_abandonnees"] == [str(zone)] and zone.is_dir()
    assert any("zones_abandonnees" in a for a in p2["avertissements"])
    assert server.arbre_annuler_proposition(p["jeton"]) == {"annulee": False} and zone.is_dir()
    server.arbre_annuler_proposition(p2["jeton"])
    assert zone.is_dir() and not zone2.exists()


def test_zone_citee_par_la_file_conservee(app):
    p, zone = _import_gpkg(app)
    prefixe = zone.relative_to(app.config.data_dir).as_posix()
    app.file.dir.mkdir(parents=True, exist_ok=True)
    (app.file.dir / "entree.json").write_text(json.dumps({"operations": [{"fichier": f"{prefixe}/x.jpg"}]}),
                                              encoding="utf-8")
    r = server.arbre_annuler_proposition(p["jeton"])
    assert r["annulee"] and r["zone_attente_conservee"] == str(zone) and "file" in r["motif"]
    assert zone.is_dir()


def test_retirer_zone_refuse_lien_et_hors_racine(tmp_path):
    racine = tmp_path / "imports" / "gramps"
    racine.mkdir(parents=True)
    cible = tmp_path / "precieux"
    cible.mkdir()
    (cible / "f").write_text("x")
    lien = racine / "z"
    lien.symlink_to(cible)
    suivi = racine / "z.jeton"
    suivi.write_text("abc")
    assert lx.zone_du_jeton(tmp_path, "abc") == (suivi, lien)
    assert not lx.retirer_zone(tmp_path, suivi, lien) and (cible / "f").is_file()
    assert lx.zones_abandonnees(tmp_path, set()) == []  # un lien n'est jamais signalé comme zone
    ailleurs = tmp_path / "ailleurs"
    ailleurs.mkdir()
    assert not lx.retirer_zone(tmp_path, suivi, ailleurs) and ailleurs.is_dir()
    assert lx.zone_du_jeton(tmp_path, "") is None
