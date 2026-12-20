"""Recherche de personnes vivantes (lot 1) : état des réglages et mises en garde.

Les deux réglages sont fermés par défaut (`config.vivants_recherche_mode`, `config.vivants_contact_mode`). Ce module
dit ce qu'ils ouvrent réellement et porte le texte montré à l'utilisateur dès qu'un réglage est ouvert (diagnostic,
`make check`, garde réseau). Aucune donnée de personne ici."""

from __future__ import annotations

from .config import VIVANTS_RECHERCHE_OUVERTE

MISE_EN_GARDE_RECHERCHE = (
    "Recherche de personnes vivantes ouverte (GENEALOGISTE_VIVANTS_RECHERCHE). Les nom, prénoms, date et lieu de "
    "naissance de personnes vivantes partent vers des services tiers et sont inscrits au journal de recherche, qui "
    "peut être poussé vers un dépôt distant. Deux cadres prévus : usage personnel sur un arbre privé, ou usage "
    "professionnel dans le cadre d'un mandat ; dans le second le RGPD s'applique en entier et le professionnel en "
    "répond. Rien de ce qui concerne un vivant ne doit être publié : exports publics et billets restent masqués. "
    "Une personne peut être exclue de toute recherche (marquer_exclu)."
)
MISE_EN_GARDE_CONTACT = (
    "Contact de personnes vivantes ouvert (GENEALOGISTE_VIVANTS_CONTACT). Le répertoire et le courrier s'ouvrent "
    "aux particuliers vivants (réglage fermé : un courrier qui nomme un vivant ne part que vers une mairie, un "
    "service d'archives ou une paroisse du répertoire ; ouvert : il peut partir vers un particulier). Une adresse "
    "n'est jamais devinée : elle vient de l'utilisateur ou d'une source qu'il a validée. Chaque envoi demande un "
    "accord explicite. La personne contactée peut s'opposer à tout échange : elle est alors exclue de toute "
    "recherche (marquer_exclu). L'utilisateur répond de ce qui est envoyé."
)
DEPOT_DISTANT = ("Un dépôt distant est configuré (GENEALOGISTE_GIT_REMOTE) : le journal de recherche et l'état des "
                 "enquêtes (enquetes/<id>.json), où ces personnes et les paramètres de leurs recherches sont "
                 "inscrits, y sont poussés ; ce dépôt doit rester privé.")

# Complète le refus d'un vivant quand `oui` est sans effet (serveur en écriture interdite, donc sans surveillance).
REFUS_SANS_SURVEILLANCE = ("Recherche de vivants sans effet avec GENEALOGISTE_ECRITURE=interdite ; "
                           "GENEALOGISTE_VIVANTS_RECHERCHE=oui+autonome pour l'autoriser sans surveillance.")


def recherche_ouverte(config) -> bool:
    """Vrai si une recherche externe sur une personne présumée vivante est permise. `oui` suppose un utilisateur
    présent : sans effet quand le serveur tourne en écriture interdite (sans surveillance), où seul `oui+autonome`
    l'autorise."""
    if config.vivants_recherche == "oui":
        return config.ecriture != "interdite"
    return config.vivants_recherche == "oui+autonome"


def etat(config) -> dict:
    """Réglages lus, effet réel de la recherche et mises en garde dues (une par réglage ouvert, même sans effet)."""
    mises_en_garde = []
    if config.vivants_recherche in VIVANTS_RECHERCHE_OUVERTE:
        mises_en_garde.append(MISE_EN_GARDE_RECHERCHE)
    if config.vivants_contact == "oui":
        mises_en_garde.append(MISE_EN_GARDE_CONTACT)
    return {"recherche": config.vivants_recherche, "contact": config.vivants_contact,
            "recherche_effective": recherche_ouverte(config), "mises_en_garde": mises_en_garde}


def lignes(config) -> list[str]:
    """Texte du diagnostic et de `make check` : une ligne d'état, puis les mises en garde dues, puis le rappel du
    dépôt distant si la recherche est ouverte. L'adresse du dépôt n'est jamais reprise."""
    e = etat(config)
    effet = ""
    if e["recherche_effective"]:
        effet = " (effective)"
    elif e["recherche"] in VIVANTS_RECHERCHE_OUVERTE:
        effet = (" (sans effet avec GENEALOGISTE_ECRITURE=interdite ; oui+autonome pour l'autoriser sans "
                 "surveillance)")
    out = [f"Recherche de personnes vivantes : {e['recherche']}{effet} ; contact : {e['contact']}",
           *e["mises_en_garde"]]
    if e["mises_en_garde"] and config.git_remote:
        out.append(DEPOT_DISTANT)
    return out
