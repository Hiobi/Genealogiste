"""Import manuel d'une page de presse à partir d'une URL collée par l'utilisateur (#430) : outil ``presse_importer``.

**Aucune requête réseau.** L'URL est analysée comme une chaîne de caractères ; ni la page, ni ses métadonnées,
ni une API ne sont interrogées (ce module n'utilise pas le client HTTP).

- **RetroNews** : service commercial sur abonnement, sans API publique connue (#288). Son ``robots.txt``, relevé
  le 2026-12-07, interdit ``/api/``, ``/search?``, ``/embed-journal/``, ``/user/`` et ``/node/`` à tous les
  robots et le site entier (``Disallow: /``) aux robots d'IA (ClaudeBot, anthropic-ai, GPTBot, ChatGPT-User,
  CCBot, PerplexityBot…). Le plugin ne lui adresse donc aucune requête. La forme des adresses de pages de
  journaux n'a pas été relevée sur le site (aucune requête) : l'analyse est tolérante et ne lit que ce que
  l'adresse écrit en clair. Une date écrite dans un segment du chemin (« 11-mars-1906 », « 1906-03-11 ») est
  reprise ; le segment qui suit ``journal`` est rendu comme indice (libellé d'adresse sans accents ni
  majuscules, pas un titre) ; les segments numériques sont rendus tels quels, sans interprétation (identifiant,
  page ou vue : non établi). Le titre du journal, la page imprimée et le titre de l'article viennent de
  l'utilisateur ; à défaut, la citation porte « [Non renseigné : …] ».
- **Gallica** : l'ARK du fascicule et la vue ``fN`` sont lus dans l'adresse (``ark.parse``, hors réseau). Une
  adresse de recherche (sans ARK) est refusée : jamais une URL de recherche ou de session comme identifiant.
- **Autre site** : ARK s'il y en a un dans l'adresse, sinon l'URL.

Produit : une ``Reference`` (``nature: primaire``, ``type_document: presse``), inscrite au registre des références
consultées comme import manuel (``RegistreReferences.enregistrer_import_manuel``), les citations ISO 690 et
Evidence Explained, une trace au journal (``statut: manuel``, comme ``source_collee``) et, si un extrait est
donné, la mention « transcription utilisateur, non vérifiée ».
"""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import quote, unquote, urlencode, urlsplit, urlunsplit

from .. import ark
from ..journal import Journal
from .citation import MENTION_GALLICA, STYLES, citer, date_fr
from .modeles import Identifiant, Reference, ReferenceInvalide
from .registre import IMPORT_MANUEL, RegistreReferences

OUTIL = "presse_importer"
MENTION_TRANSCRIPTION = "transcription utilisateur, non vérifiée"
EXTRAIT_MAX = 2000  # caractères d'extrait gardés au journal (comme source_collee)
SEUIL_VIVANTS = 100  # années : en deçà, un article peut nommer des personnes vivantes
DOMAINES = {"RETRONEWS": "retronews.fr", "GALLICA": "gallica.bnf.fr"}
ROBOTS_RETRONEWS = ("robots.txt de retronews.fr relevé le 2026-12-07 : /api/, /search?, /embed-journal/, /user/ et "
                    "/node/ interdits à tous les robots ; site entier interdit (Disallow: /) aux robots d'IA "
                    "(ClaudeBot, anthropic-ai, GPTBot, ChatGPT-User, CCBot, PerplexityBot…)")
CONDITIONS = {
    "RETRONEWS": ("RetroNews : service commercial sur abonnement (BnF / RetroNews). Aucune requête n'est émise vers "
                  "le site et aucun contenu n'en est extrait automatiquement ; " + ROBOTS_RETRONEWS + ". Relire les "
                  "CGU et CGV du site avant de réutiliser ou de redistribuer un texte ou une image, en particulier "
                  "un contenu réservé aux abonnés."),
    "GALLICA": ("Gallica : réutilisation non commerciale libre et gratuite, avec la mention « " + MENTION_GALLICA
                + " » (portée par la citation) ; réutilisation commerciale soumise à licence ; documents encore "
                "protégés par le droit d'auteur exclus."),
    "AUTRE": "Site tiers : relire ses conditions d'utilisation avant de réutiliser un texte ou une image.",
}
# Liens rendus à l'utilisateur, jamais interrogés par le plugin.
LIENS = {"gallica_accueil": "https://gallica.bnf.fr/",
         "gallica_recherche": "https://gallica.bnf.fr/services/engine/search/sru"}
VERIFICATION_GALLICA = ("index de l'API de recherche de Gallica (SRU : dc.title, dc.type, gallicapublication_date ; "
                        "api.bnf.fr) ; lien construit localement, non vérifié par une requête")
_MOIS = {"janvier": 1, "fevrier": 2, "février": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
         "aout": 8, "août": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12, "décembre": 12}
_DATE_LETTRES = re.compile(r"(\d{1,2})(?:er)?[-_ ]+([a-zéû]+)[-_ ]+(\d{4})", re.I)
_DATE_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_DATE_FR = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")


class ImportInvalide(ValueError):
    """Paramètre de presse_importer invalide : rien n'est inscrit ni tracé."""


def _iso(annee: str, mois: int | str, jour: str) -> str:
    try:
        return date(int(annee), int(mois), int(jour)).isoformat()
    except ValueError:
        return ""


def lire_date(texte: str) -> tuple[str, int | None]:
    """Date d'un fascicule écrite en clair -> (date ISO ou "", année ou None). Formes lues : « 1906-03-11 »,
    « 11 mars 1906 » (ou « 11-mars-1906 », « 1er mars 1906 »), « 11/03/1906 », « 1906 ». Autre forme : ("", None),
    rien n'est deviné."""
    t = (texte or "").strip()
    if not t:
        return "", None
    if re.fullmatch(r"\d{4}", t):
        return "", int(t)
    iso = ""
    if m := _DATE_ISO.fullmatch(t):
        iso = _iso(m.group(1), m.group(2), m.group(3))
    elif m := _DATE_FR.fullmatch(t):
        iso = _iso(m.group(3), m.group(2), m.group(1))
    elif (m := _DATE_LETTRES.fullmatch(t)) and m.group(2).lower() in _MOIS:
        iso = _iso(m.group(3), _MOIS[m.group(2).lower()], m.group(1))
    return (iso, int(iso[:4])) if iso else ("", None)


def _service(hote: str) -> str:
    for code, domaine in DOMAINES.items():
        if hote == domaine or hote.endswith("." + domaine):
            return code
    return "AUTRE"


def analyser_url(url: str) -> dict:
    """Analyse hors ligne de l'adresse collée : service, identifiant à citer, ce que l'adresse écrit en clair
    (``deduit``), les indices non interprétés (``indices``) et ce qui reste à fournir (``non_deduit``)."""
    brut = (url or "").strip()
    u = urlsplit(brut)
    hote = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or "." not in hote or re.search(r"\s", brut):
        raise ImportInvalide(f"url={url!r} : adresse http(s) complète attendue (celle de la page consultée)")
    service = _service(hote)
    segments = [unquote(x) for x in u.path.split("/") if x]
    a = ark.find(brut)
    deduit: dict = {}
    indices: dict = {}
    if service == "GALLICA":
        if a is None:
            raise ImportInvalide("adresse Gallica sans ARK (recherche ou session) : ouvrir le fascicule et coller son "
                                 "adresse pérenne (…/ark:/12148/…/fN) ; une URL de recherche n'identifie rien")
        identifiant, url_citee = Identifiant("ark", a.base), a.url()
        deduit["ark"] = a.base
        if a.vue:
            deduit["vue"] = a.vue
        forme = "ARK Gallica : identifiant du fascicule et vue fN lus dans l'adresse"
    elif service == "RETRONEWS":
        if segments[:1] == ["search"]:
            raise ImportInvalide("adresse de recherche RetroNews : ouvrir la page du journal et coller son adresse ; "
                                 "une URL de recherche n'identifie rien")
        if not segments:
            raise ImportInvalide("page d'accueil de RetroNews : coller l'adresse de la page du journal consultée")
        # ni paramètres ni ancre : ils portent le contexte de navigation (termes cherchés, session), pas la page
        url_citee = urlunsplit((u.scheme, u.netloc, u.path, "", ""))
        identifiant = Identifiant("url", url_citee)
        for seg in segments:
            m = _DATE_LETTRES.fullmatch(seg) or _DATE_ISO.fullmatch(seg)
            if m and (iso := lire_date(seg)[0]):
                deduit["date"] = iso
                break
        if "journal" in segments[:-1]:
            suivant = segments[segments.index("journal") + 1]
            if not lire_date(suivant)[0] and not suivant.isdigit():
                indices["libelle_adresse"] = suivant
        numeriques = [x for x in segments if x.isdigit() and not (a is not None and x == a.naan)]
        if numeriques:
            indices["segments_numeriques"] = numeriques
        if a is not None:
            indices["ark"] = a.id
        forme = ("RetroNews : forme des adresses non relevée sur le site (aucune requête) ; seule une date écrite "
                 "en clair dans le chemin est reprise")
    else:
        if a is not None:
            identifiant, url_citee = Identifiant("ark", a.base), brut
            deduit["ark"] = a.base
            if a.vue:
                deduit["vue"] = a.vue
            forme = "ARK lu dans l'adresse"
        else:
            identifiant, url_citee = Identifiant("url", brut), brut
            forme = "site non reconnu : l'adresse est citée telle quelle"
    non_deduit = ["titre du journal", "page imprimée", "titre de l'article", "institution de conservation"]
    if "date" not in deduit:
        non_deduit.insert(1, "date")
    out = {"service": service, "hote": hote, "identifiant": identifiant, "url": url_citee, "forme": forme,
           "deduit": deduit, "indices": indices, "non_deduit": non_deduit}
    if "libelle_adresse" in indices:
        out["note"] = ("libelle_adresse est le libellé de l'adresse (sans accents ni majuscules), pas le titre du "
                       "journal : fournir titre_journal tel qu'il est écrit sur la page")
    return out


def lien_gallica(titre_journal: str, annee: int | None, date_iso: str = "") -> dict:
    """Renvoi vers Gallica, construit localement (aucune requête) : recherche des fascicules du titre pour l'année
    quand le titre et l'année sont connus, sinon page d'accueil avec ce qu'il faut saisir. Le fascicule peut ne
    pas y être : rien n'est affirmé."""
    quand = date_fr(date_iso) if date_iso else (str(annee) if annee else "")
    a_saisir = "; ".join(x for x in (f"titre : {titre_journal}" if titre_journal else "titre du journal",
                                     f"date : {quand}" if quand else "date du fascicule") if x)
    out = {"service": "GALLICA", "verification": VERIFICATION_GALLICA, "a_saisir": a_saisir,
           "consigne": ("Le fascicule peut exister sur Gallica (non vérifié : aucune requête émise). S'il y est, "
                        "ouvrir la vue et réimporter son adresse (…/ark:/12148/…/fN) avec presse_importer : la "
                        "citation portera l'ARK de la source conservée, librement consultable.")}
    if titre_journal and annee:
        titre = titre_journal.replace('"', "")
        cql = (f'dc.title all "{titre}" and dc.type all "fascicule" and gallicapublication_date>="{annee}" '
               f'and gallicapublication_date<="{annee}"')
        params = {"operation": "searchRetrieve", "version": "1.2", "query": cql}
        out.update(url=f"{LIENS['gallica_recherche']}?{urlencode(params, quote_via=quote)}", forme="recherche")
    else:
        out.update(url=LIENS["gallica_accueil"], forme="accueil")
    return out


def importer(journal: Journal, registre: RegistreReferences, url: str, titre_journal: str = "", date_parution: str = "",
             page: str = "", titre_article: str = "", extrait: str = "", institution: str = "", personne: str = "",
             vue: int = 0, numero: str = "", style: str = "iso690") -> dict:
    """Référence, citations et trace au journal d'une page de presse consultée par l'utilisateur. Aucune requête."""
    analyse = analyser_url(url)
    deduit = analyse["deduit"]
    champs_url: list[str] = []
    iso, annee = lire_date(date_parution)
    if (date_parution or "").strip() and annee is None:
        raise ImportInvalide(f"date={date_parution!r} : « 1906-03-11 », « 11 mars 1906 », « 11/03/1906 » ou « 1906 » "
                             "attendu")
    if annee is None and "date" in deduit:
        iso, annee = deduit["date"], int(deduit["date"][:4])
        champs_url.append("date")
    if isinstance(vue, bool) or not isinstance(vue, int) or vue < 0:
        raise ImportInvalide(f"vue={vue!r} : numéro de vue (entier) attendu")
    if not vue and "vue" in deduit:
        vue = deduit["vue"]
        champs_url.append("vue")
    extrait = (extrait or "").strip()
    service = analyse["service"]
    try:
        ref = Reference(identifiant=analyse["identifiant"], nature="primaire", type_document="presse",
                        titre=titre_article or "", publication=titre_journal or "", date=iso, annee=annee,
                        pages=str(page or "").strip(), numero=str(numero or "").strip(), vue=vue or None,
                        institution=institution or "", lu="oui" if extrait else "notice_seule",
                        service=service if service != "AUTRE" else analyse["hote"], requete=IMPORT_MANUEL,
                        consulte_le=date.today().isoformat())
        registre.enregistrer_import_manuel(ref)
    except ReferenceInvalide as exc:
        raise ImportInvalide(str(exc)) from None
    parametres = {"url": analyse["url"], "titre_journal": ref.publication, "date": ref.date or (ref.annee or ""),
                  "page": ref.pages, "vue": ref.vue, "titre_article": ref.titre, "institution": ref.institution,
                  "import": "manuel", "requetes_emises": 0}
    jid = journal.add(source=service.lower() if service != "AUTRE" else analyse["hote"], operation="import_presse",
                      parametres=parametres, statut="manuel", nb_resultats=1,
                      resume=extrait[:EXTRAIT_MAX] or citer(ref, style), references=[analyse["url"]],
                      personne=personne or None,
                      note=MENTION_TRANSCRIPTION if extrait else "référence seule, sans extrait")
    out = {"outil": OUTIL, "service": service, "reference": ref.to_dict(style),
           "citations": {s: citer(ref, s) for s in STYLES}, "url": analyse["url"], "au_registre": True,
           "journal": jid, "requetes_emises": 0, "conditions": CONDITIONS[service],
           "analyse_url": {k: analyse[k] for k in ("hote", "forme", "deduit", "indices", "non_deduit", "note")
                           if k in analyse},
           "champs_deduits_url": champs_url}
    if champs_url:
        out["a_verifier"] = (f"Lu dans l'adresse, à vérifier sur la page : {', '.join(champs_url)}.")
    if extrait:
        out.update(extrait=extrait, mention=MENTION_TRANSCRIPTION)
    if service != "GALLICA":
        out["renvoi_gallica"] = lien_gallica(ref.publication, ref.annee, ref.date)
    if ref.annee is None or ref.annee > date.today().year - SEUIL_VIVANTS:
        out["avertissement_vivants"] = (
            "Date du fascicule inconnue ou de moins de 100 ans : l'article peut nommer des personnes vivantes. Ne "
            "rien publier ni transmettre à un service externe sans vérifier (arbre_vivant, communicabilite, skill "
            "droit-communicabilite).")
    out["suite"] = ("Capture faite par l'utilisateur : l'enregistrer avec media_enregistrer (fichier local) ; vue "
                    "Gallica : piece_archiver. Fait retenu pour l'arbre : arbre_proposer avec cette citation. "
                    "L'extrait reste une transcription de l'utilisateur tant que l'image n'a pas été relue.")
    return out
