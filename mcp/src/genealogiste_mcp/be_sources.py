"""Sources belges : pistes à consulter pour un fait situé en Belgique (#420, docs/archives-belges.md).

Seulement ce que relève la documentation des Archives de l'État (aide AGATHA, 2 décembre 2026) : registres
paroissiaux jusqu'à 1796, état civil à partir de 1796 (en ligne jusqu'à 1920), tables décennales et index annuels,
registres de population dès 1846, analyses d'actes. Aucune cote n'est proposée : la recherche se fait par commune,
paroisse, type d'acte et période.
"""

from __future__ import annotations

ETAT_CIVIL = ("registres d'état civil belges : exemplaire du tribunal de première instance numérisé par les Archives "
              "de l'État (AGATHA), exemplaire communal à l'administration communale")
TABLES = "tables décennales et index annuels rattachés aux registres d'état civil (AGATHA, type_acte TD)"
PAROISSIAUX = "registres paroissiaux belges jusqu'à 1796 (AGATHA, par commune et paroisse)"
POPULATION = ("registres de population (dès 1846) : administration communale ou Archives de l'État, mise en ligne "
              "partielle")
ANALYSES = "AGATHA, moteur Analyses d'actes (index nominatif : notaires, milice, étrangers…)"
EN_LIGNE = ("agatha.arch.be, compte gratuit pour les images ; registres par commune et année : "
            "archives_registres(service=\"AGATHA\", commune, annee, type_acte)")
ACTES = {"naissance": ("Acte de naissance", "baptême", "naissances publiques après 100 ans"),
         "mariage": ("Acte de mariage", "mariage", "mariages publics après 75 ans ; annexes non numérisées"),
         "deces": ("Acte de décès", "sépulture", "décès publics après 50 ans")}
FAITS = {"BIRT": "naissance", "CHR": "naissance", "BAPM": "naissance", "FILIATION": "naissance",
         "MARR": "mariage", "MARB": "mariage", "MARC": "mariage", "ENGA": "mariage",
         "DEAT": "deces", "BURI": "deces"}


def pistes(fact: str, annee: int | None, lieu: str = "") -> list[dict]:
    """Pistes belges d'un fait, par ordre de priorité ; ``annee`` inconnue : les deux périodes sont proposées."""
    de = f" de {lieu.split(',')[0].strip()}" if lieu.strip() else ""
    out: list[dict] = []

    def add(source: str, cote: str, pourquoi: str, en_ligne: str = EN_LIGNE):
        out.append({"source": source, "cote_typique": cote, "pourquoi": pourquoi, "en_ligne": en_ligne})

    acte = FAITS.get(fact)
    if acte:
        libelle, religieux, delai = ACTES[acte]
        if annee is None or annee >= 1796:
            add(f"{libelle}{de} (état civil belge)", ETAT_CIVIL,
                f"source originale ; en ligne de 1796 à 1920 d'après les Archives de l'État, {delai}")
            add(f"Tables décennales et index annuels{de}", TABLES, "localiser l'acte (date exacte, orthographe)")
        if annee is None or annee <= 1796:
            add(f"Registre paroissial ({religieux}){de}", PAROISSIAUX,
                "avant 1796 : actes de baptême, mariage et sépulture tenus par paroisse")
    if not acte or fact == "FILIATION":
        if annee is None or annee >= 1846:
            add(f"Registres de population{de}", POPULATION,
                "domicile, profession, composition du ménage ; publics après 120 ans",
                "agatha.arch.be (partiel) ; sinon administration communale")
    add("Analyses d'actes des Archives de l'État (recherche nominative)", ANALYSES,
        "source dérivée : piste vers l'acte original, à vérifier sur le registre",
        "https://agatha.arch.be/fr/search/analyses/ (liens_recherche)")
    return out
