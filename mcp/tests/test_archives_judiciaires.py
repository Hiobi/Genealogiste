"""Pistes des archives judiciaires (#426) et liens FranceArchives : base de noms, archives municipales (#427)."""

from __future__ import annotations

from genealogiste_mcp import server
from genealogiste_mcp.fr_sources import (
    AVERT_FONDS_FR,
    JUGEMENTS_CIVILS,
    SERIES,
    SI_FRANCE,
    next_source_hint,
)
from genealogiste_mcp.sources.liens import (
    ANNUAIRE_MUNICIPALES_URL,
    BASE_DE_NOMS_URL,
    cote_suggestions,
    search_links,
)


def _sources(fait: str, date: str = "", lieu: str = "") -> list[str]:
    return [p["source"] for p in next_source_hint(fait, date, lieu)]


# ---------------------------------------------------------------------------- divorce


def test_divorce_jugement_transcription_et_notaire():
    pistes = next_source_hint("DIV", "1900", "Lyon (69)")
    sources = [p["source"] for p in pistes]
    assert sources[0].startswith("Jugement de divorce")
    assert pistes[0]["cote_typique"] == JUGEMENTS_CIVILS
    assert "75 ans" in pistes[0]["pourquoi"] and "dispositif" in pistes[0]["pourquoi"]
    assert "siège du tribunal" in pistes[0]["pourquoi"]
    transcription = next(p for p in pistes if p["source"].startswith("Transcription ou mention"))
    assert transcription["cote_typique"] == SERIES["etat_civil"] and "1886" in transcription["pourquoi"]
    notaire = next(p for p in pistes if p["source"].startswith("Liquidation"))
    assert notaire["cote_typique"] == SERIES["notaires"]
    # plus la branche générique d'avant #426
    assert not {"Actes d'état civil liés", "Actes notariés"} & set(sources)


def test_divorce_aboli_entre_1816_et_1884_separation_de_corps():
    sources = _sources("DIV", "1850")
    assert sources[0].startswith("Jugement de séparation de corps")
    assert not any(s.startswith("Jugement de divorce") for s in sources)
    assert not any(s.startswith("Transcription") for s in sources)  # transcription seulement depuis 1886
    # bornes : 1816 et 1884 sont des années de divorce légal (aboli le 8 mai 1816, rétabli le 27 juillet 1884)
    for annee in ("1795", "1816", "1884"):
        assert _sources("DIV", annee)[0].startswith("Jugement de divorce")
    assert not any(s.startswith("Transcription") for s in _sources("DIV", "1795"))


def test_demande_de_divorce_et_date_inconnue():
    for fait in ("DIV", "DIVF"):
        sources = _sources(fait)
        assert sources[0].startswith("Jugement de divorce")
        assert any(s.startswith("Transcription") for s in sources)
    notaire = next(p for p in next_source_hint("DIV") if p["source"].startswith("Liquidation"))
    assert "2017" in notaire["pourquoi"]
    ancien = next(p for p in next_source_hint("DIV", "1900") if p["source"].startswith("Liquidation"))
    assert "2017" not in ancien["pourquoi"]


# ---------------------------------------------------------------------------- adoption


def test_adoption_jugement_dossier_ase_et_pupilles():
    pistes = next_source_hint("ADOP", "1930", "Dijon (21)")
    sources = [p["source"] for p in pistes]
    assert sources[0].startswith("Jugement d'adoption")
    assert "contrat" in pistes[0]["pourquoi"]  # avant 1958
    assert any(s.startswith("Dossier d'adoption") for s in sources)
    assert any(s.startswith("Pupilles de la Nation") for s in sources)
    recent = next_source_hint("ADOP", "1970")
    assert "acte judiciaire depuis 1958" in recent[0]["pourquoi"]
    assert not any(p["source"].startswith("Pupilles") for p in next_source_hint("ADOP", "1900"))


# ---------------------------------------------------------------------------- changement de nom


def test_changement_de_nom_decret_repertoires_dossier():
    pistes = server.prochaine_source("changement_nom", "1880")
    sources = [p["source"] for p in pistes]
    assert sources == ["Décret de changement de nom", "Répertoires imprimés des changements de nom",
                       "Dossier de la demande"]
    assert "Bulletin des lois" in pistes[0]["cote_typique"] and "gallica_recherche" in pistes[0]["pourquoi"]
    assert "source dérivée" in pistes[1]["pourquoi"]
    assert pistes[2]["avertissement"] == AVERT_FONDS_FR
    # au-delà des répertoires imprimés (1997), pas de répertoire proposé
    assert "Répertoires imprimés des changements de nom" not in _sources("CHANGEMENT_NOM", "2005")


# ---------------------------------------------------------------------------- aiguillage par pays


def test_pays_inconnu_condition_et_hors_de_france_sans_serie():
    pistes = next_source_hint("DIV", "1900", "Quelque part")
    jugement = pistes[0]
    assert jugement["cote_typique"].endswith(SI_FRANCE) and jugement["condition"] == SI_FRANCE
    etranger = next_source_hint("ADOP", "1930", "New York, États-Unis")
    assert not any(p["cote_typique"] == JUGEMENTS_CIVILS for p in etranger)


def test_cotes_a_consulter_porte_les_pistes_judiciaires(app):
    r = server.cotes_a_consulter("DIV", "1900", "Lille (59)")
    assert r["sources"][0]["source"].startswith("Jugement de divorce")


# ---------------------------------------------------------------------------- FranceArchives (#427)


def test_liens_base_de_noms_selon_les_dates():
    sites = {lien["site"]: lien for lien in search_links("Dupont", "Jean", "1850", "Somain (59)")["liens"]}
    base = sites["Base de noms FranceArchives"]
    assert base["url"] == BASE_DE_NOMS_URL and "source dérivée" in base["note"]
    assert "Dupont" not in base["url"]  # aucun nom envoyé au site par le plugin
    assert "Base de noms FranceArchives" in {lien["site"] for lien in search_links("Dupont")["liens"]}
    trop_recent = {lien["site"] for lien in search_links("Dupont", "Jean", "1950")["liens"]}
    trop_ancien = {lien["site"] for lien in search_links("Dupont", "Jean", "1700", decede_vers="1780")["liens"]}
    assert "Base de noms FranceArchives" not in trop_recent | trop_ancien


def test_liens_annuaire_des_archives_municipales_en_france_seulement():
    sites = {lien["site"]: lien for lien in search_links("Dupont", "Jean", "1850", "Somain (59)")["liens"]}
    annuaire = sites["Annuaire des archives municipales (FranceArchives)"]
    assert annuaire["url"] == ANNUAIRE_MUNICIPALES_URL and "Somain" in annuaire["note"]
    for lieu in ("", "Tournai, Belgique"):
        assert "Annuaire des archives municipales (FranceArchives)" not in {
            lien["site"] for lien in search_links("Dupont", "Jean", "1850", lieu)["liens"]}


def test_cotes_a_consulter_archives_municipales():
    r = cote_suggestions("BIRT", "1900", "Somain (59)")
    assert r["archives_municipales"]["annuaire"] == ANNUAIRE_MUNICIPALES_URL
    assert r["archives_municipales"]["commune"] == "Somain"
    assert "archives_municipales" not in cote_suggestions("BIRT", "1900", "")
    assert "archives_municipales" not in cote_suggestions("BIRT", "1900", "Tournai, Belgique")
