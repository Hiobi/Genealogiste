"""Gallica (BnF) : SRU, API Document (Issues, Pagination, OAIRecord, ContentSearch), texte brut, ALTO, IIIF.

Documentation officielle : https://api.bnf.fr/fr/api-gallica-de-recherche (SRU) et
https://api.bnf.fr/fr/api-document-de-gallica (API Document). Les analyseurs de ``Issues``, ``Pagination`` et
``OAIRecord`` (#430) sont écrits d'après les exemples de cette documentation : gallica.bnf.fr répond 403
(Cloudflare) depuis le poste de développement (relevé du 2026-12-07, docs/presse-ancienne.md), et les réponses de
``tests/fixtures/gallica/`` sont marquées « forme documentée, non rejouée » jusqu'à leur capture réelle
(``make capture-gallica``). Aucun contournement : un blocage est rendu tel quel (``bloque_antirobot``).

Notice (``notice``) : la lecture du Dublin Core est commune à ``OAIRecord`` et à l'entrepôt OAI-PMH de la BnF
(``oai.bnf.fr``, canal de moissonnage officiel des notices des documents numérisés, « OAI-NUM »), interrogé en
repli quand ``OAIRecord`` est bloqué ou injoignable. Elle est écrite d'après des réponses réelles de cet entrepôt
(``tests/fixtures/gallica-oai/``, 2026-12-07).
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from .base import DAY, SourceContext, SourceError, envelope, error_envelope

SRU = "https://gallica.bnf.fr/SRU"
BASE = "https://gallica.bnf.fr"
# Entrepôt OAI-PMH des documents numérisés (OAI-NUM), canal de moissonnage officiel de la BnF :
# https://www.bnf.fr/fr/recuperer-des-notices-descriptives-de-documents-numerises-en-dublin-core-oai-num
# HTTP en clair, choix documenté (docs/presse-ancienne.md) : au 2026-12-07 l'entrepôt ne répond pas en HTTPS (délai
# dépassé, 30 s) et déclare lui-même cette adresse (Identify, baseURL). Métadonnées publiques, lecture seule ; seul
# l'ARK du document est envoyé. À passer en https dès que le serveur y répond.
OAI_PMH = "http://oai.bnf.fr/oai2/OAIHandler"
OAI_PREFIXE = "oai:bnf.fr:gallica/ark:/12148/"
OAI = "{http://www.openarchives.org/OAI/2.0/}"
NS = {"srw": "http://www.loc.gov/zing/srw/", "dc": "http://purl.org/dc/elements/1.1/",
      "oai_dc": "http://www.openarchives.org/OAI/2.0/oai_dc/"}
DC = "{http://purl.org/dc/elements/1.1/}"
MENTION_SOURCE = "Source gallica.bnf.fr / BnF"  # mention exigée par les conditions d'utilisation de Gallica
NON_PAGINE = {"", "NP"}  # foliotation rendue par Pagination pour une vue sans numéro imprimé
PAGES_MAX = 2000
TYPES = {"presse": "fascicule", "livre": "monographie", "carte": "carte", "image": "image", "manuscrit": "manuscrit"}


def ark_id(v: str) -> str:
    """'https://gallica.bnf.fr/ark:/12148/bpt6k123/f2.item' -> 'bpt6k123'."""
    m = re.search(r"(?:ark:/12148/)?((?:bpt6k|btv1b|cb)[0-9a-z]+)", v or "")
    if not m:
        raise ValueError(f"Identifiant ARK Gallica non reconnu : {v!r}")
    return m.group(1)


def ark_periodique(v: str) -> str:
    """ARK de la notice de titre d'un périodique : 'ark:/12148/cb32798952c/date' -> 'cb32798952c'."""
    m = re.search(r"(?:ark:/12148/)?(cb[0-9a-z]+)", v or "")
    if not m:
        raise ValueError(f"ARK de périodique non reconnu : {v!r} (attendu : ark:/12148/cb…/date, notice de titre "
                         "du catalogue général ; le champ ark_periodique de gallica_notice le donne)")
    return m.group(1)


def build_query(texte: str, type_doc: str = "", titre: str = "", debut: str = "", fin: str = "",
                exact: bool = True, lieu: str = "") -> str:
    q = f'gallica {"adj" if exact else "all"} "{texte.replace(chr(34), "")}"'
    if (lieu or "").strip():
        # Lieu : tous les mots, dans toutes les informations du document (texte OCR, titre du périodique, notice).
        q += f' and gallica all "{lieu.strip().replace(chr(34), "")}"'
    if type_doc:
        q += f' and dc.type all "{TYPES.get(type_doc, type_doc)}"'
    if titre:
        q += f' and dc.title all "{titre}"'
    if debut:
        q += f' and gallicapublication_date>="{debut}"'
    if fin:
        q += f' and gallicapublication_date<="{fin}"'
    return q


def parse_sru(xml_text: str) -> tuple[int, list[dict]]:
    root = ET.fromstring(xml_text)
    total = int(root.findtext("srw:numberOfRecords", "0", NS) or 0)
    out = []
    for rec in root.iterfind(".//srw:record", NS):
        dc = rec.find(".//oai_dc:dc", NS)
        if dc is None:
            continue

        def all_(tag, _dc=dc):
            return [e.text.strip() for e in _dc.findall(f"dc:{tag}", NS) if e.text]

        ident = next((i for i in all_("identifier") if "ark:/12148" in i), "")
        try:
            ark = ark_id(ident)
        except ValueError:
            ark = ""
        titre = " ; ".join(all_("title"))
        date = ", ".join(all_("date"))
        out.append({
            "source": "gallica", "id_externe": ark, "titre": titre, "date": date,
            "type": ", ".join(all_("type")), "editeur": ", ".join(all_("publisher")),
            "url": ident or (f"{BASE}/ark:/12148/{ark}" if ark else ""),
            "iiif_manifest": f"{BASE}/iiif/ark:/12148/{ark}/manifest.json" if ark else "",
            "citation_suggeree": {
                "titre_source": titre, "page": f"{date}, {BASE}/ark:/12148/{ark}" if ark else date,
                "type_source": "originale" if "fascicule" in ", ".join(all_("type")) else "indeterminee",
                "information": "indeterminee", "preuve": "directe", "url": ident,
                "note": "Presse/annuaire : information souvent secondaire ; préciser la page (fN) citée.",
            },
        })
    return total, out


def search(ctx: SourceContext, texte: str, type_doc: str = "", titre: str = "", debut: str = "", fin: str = "",
           exact: bool = True, nombre: int = 20, depart: int = 1, personne: str | None = None,
           lieu: str = "") -> dict:
    """Recherche SRU. Patronyme + lieu + période en une requête : texte (expression exacte), lieu (tous les
    mots), debut/fin, type_doc='presse' ; pagination explicite (depart, nombre, total, suivant)."""
    query = build_query(texte, type_doc, titre, debut, fin, exact, lieu)
    nombre = max(1, min(nombre, 50))  # maximumRecords : 50 au plus (documentation SRU Gallica)
    depart = max(1, depart)
    params = {"operation": "searchRetrieve", "version": "1.2", "query": query,
              "maximumRecords": str(nombre), "startRecord": str(depart)}
    try:
        xml_text, cached = ctx.http.get(SRU, params=params, ttl=90 * DAY, source="gallica", parse="text")
        total, records = parse_sru(xml_text)
    except Exception as exc:  # noqa: BLE001
        return error_envelope(ctx, "gallica", "sru", {"query": query}, exc, personne)
    suivant = depart + len(records) if records and depart + len(records) <= total else None
    return envelope(ctx, "gallica", "sru", {"query": query}, records, total, cached, personne,
                    pagination={"depart": depart, "nombre": nombre, "total": total, "suivant": suivant},
                    suite="gallica_recherche_document(ark, texte) pour trouver la vue et la page imprimée, "
                          "gallica_notice(ark) pour la notice du fascicule, puis gallica_texte ; résultats "
                          "suivants : même appel avec depart=pagination.suivant.")


def _lire_pagination(xml_text: str) -> tuple[dict, list[dict]]:
    """Réponse de Pagination -> (structure, pages). ``ordre`` est le numéro de vue (qualificatif fN) ; ``numero``
    la foliotation du document original. Page imprimée : ``numero`` tel que rendu par le service, ``None`` pour
    une vue non paginée (type N, « NP » ou vide) ; jamais déduite du numéro de vue."""
    root = ET.fromstring(xml_text)
    if root.tag != "livre":
        raise ValueError(f"Pagination : réponse inattendue (racine <{root.tag}>, <livre> attendu)")
    bloc = root.find("structure")
    structure = {e.tag: (e.text or "").strip() for e in (bloc if bloc is not None else [])}
    pages = []
    for p in root.iterfind("pages/page"):
        ordre = (p.findtext("ordre") or "").strip()
        if not ordre.isdigit():
            continue
        numero = (p.findtext("numero") or "").strip()
        genre = (p.findtext("pagination_type") or "").strip()
        page = {"vue": int(ordre), "numero": numero, "pagination_type": genre,
                "page_imprimee": None if genre == "N" or numero.upper() in NON_PAGINE else numero}
        legende = (p.findtext("legend") or "").strip()
        if legende:
            page["legende"] = legende
        pages.append(page)
    return structure, pages


def pagination(ctx: SourceContext, ark: str) -> dict:
    """Service Pagination de l'API Document : correspondance vue (fN) <-> page imprimée d'un document."""
    params = {"ark": ark}
    try:
        a = ark_id(ark)
        params["ark"] = a
        xml_text, cached = ctx.http.get(f"{BASE}/services/Pagination", params=params, ttl=365 * DAY,
                                        source="gallica", parse="text")
        structure, pages = _lire_pagination(xml_text)
    except Exception as exc:  # noqa: BLE001
        return error_envelope(ctx, "gallica", "pagination", params, exc)

    def entier(cle: str) -> int | None:
        v = structure.get(cle, "")
        return int(v) if v.lstrip("-").isdigit() else None

    records = [{"source": "gallica", "id_externe": f"{a}/f{p['vue']}",
                "titre": f"{a} vue {p['vue']}" + (f" (page {p['page_imprimee']})" if p["page_imprimee"] else ""),
                **p, "url": f"{BASE}/ark:/12148/{a}/f{p['vue']}.item"} for p in pages[:PAGES_MAX]]
    return envelope(ctx, "gallica", "pagination", params, records, len(pages), cached, ark=a,
                    nb_vues=entier("nbVueImages"), premiere_vue_affichee=entier("firstDisplayedPage"),
                    table_des_matieres=structure.get("hasToc") == "true", cote_numerique=structure.get("idUPN", ""),
                    tronque=len(pages) > PAGES_MAX,
                    note="vue = numéro d'ordre de l'image (fN) ; page_imprimee = foliotation relevée par Gallica "
                         "(null : vue non paginée). À confirmer sur l'image avant de citer.")


def pages_imprimees(ctx: SourceContext, ark: str) -> tuple[dict[int, str | None], str]:
    """{vue: page imprimée ou None} d'un document, et motif si Pagination n'a pas répondu ({} alors : aucune page
    n'est devinée). La requête est tracée au journal par ``pagination`` (positive, négative ou bloquée)."""
    res = pagination(ctx, ark)
    if "erreur" in res:
        return {}, res["erreur"]
    return {p["vue"]: p["page_imprimee"] for p in res["resultats"]}, ""


def issues(ctx: SourceContext, ark: str, annee: int = 0) -> dict:
    """Service Issues de l'API Document : années de parution d'un périodique (sans annee) ou fascicules d'une
    année, triés par jour de parution. ark : notice de titre du périodique (ark:/12148/cb…/date)."""
    params: dict = {"ark": ark}
    try:
        cb = ark_periodique(ark)
        params["ark"] = f"ark:/12148/{cb}/date"
        annee = int(annee or 0)
        if annee:
            if not 1500 <= annee <= date.today().year:
                raise ValueError(f"annee={annee!r} : année de parution attendue (ex. 1906), ou 0 pour la liste "
                                 "des années")
            params["date"] = str(annee)
        xml_text, cached = ctx.http.get(f"{BASE}/services/Issues", params=params, ttl=30 * DAY, source="gallica",
                                        parse="text")
        root = ET.fromstring(xml_text)
        if root.tag != "issues":
            raise ValueError(f"Issues : réponse inattendue (racine <{root.tag}>, <issues> attendu)")
    except Exception as exc:  # noqa: BLE001
        return error_envelope(ctx, "gallica", "issues", params, exc)
    extra = {"ark_periodique": params["ark"], "periodique": f"{BASE}/ark:/12148/{cb}/date"}
    if not annee:
        total = root.get("total_issues") or ""
        annees = [int(y.text.strip()) for y in root.iterfind("year") if (y.text or "").strip().isdigit()]
        records = [{"source": "gallica", "id_externe": f"{cb}/date{a}", "titre": str(a), "annee": a,
                    "url": f"{BASE}/ark:/12148/{cb}/date{a}"} for a in annees]
        return envelope(ctx, "gallica", "issues", params, records, len(records), cached, liste="annees",
                        total_fascicules=int(total) if total.isdigit() else None, **extra,
                        suite="gallica_fascicules(ark, annee) pour les fascicules d'une année.")
    records = []
    for i in root.iterfind("issue"):
        try:
            a = ark_id(i.get("ark") or "")
        except ValueError:
            continue
        jour = i.get("dayOfYear") or ""
        # dayOfYear : jour de parution dans l'année (donnée structurée) ; le texte (« précision ») est libre et la
        # documentation demande de ne pas en déduire la date.
        iso = ""
        if jour.isdigit() and 1 <= int(jour) <= 366:
            d = date(annee, 1, 1) + timedelta(days=int(jour) - 1)
            iso = d.isoformat() if d.year == annee else ""
        precision = (i.text or "").strip()
        records.append({"source": "gallica", "id_externe": a, "titre": precision or a, "precision": precision,
                        "date": iso, "jour_annee": int(jour) if jour.isdigit() else None,
                        "url": f"{BASE}/ark:/12148/{a}", "iiif_manifest": f"{BASE}/iiif/ark:/12148/{a}/manifest.json"})
    return envelope(ctx, "gallica", "issues", params, records, len(records), cached, liste="fascicules",
                    annee=annee, **extra,
                    note="date : calculée du jour de parution dans l'année (dayOfYear) ; precision : texte libre "
                         "de Gallica (date, année et numéro), à lire sur le fascicule avant de citer.",
                    suite="gallica_notice(ark) pour la notice d'un fascicule, gallica_recherche_document(ark, "
                          "texte) pour y chercher un nom, gallica_pagination(ark) pour ses pages.")


def _lieu_edition(editeurs: list[str]) -> str | None:
    """Lieu d'édition tel que la notice le porte entre parenthèses à la fin de dc:publisher (« Michel Levy
    (Paris) ») ; None si la notice ne le donne pas ainsi."""
    for e in editeurs:
        m = re.search(r"\(([^()]+)\)\s*$", e)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return None


def numero_fascicule(descriptions: list[str]) -> tuple[str | None, str]:
    """(numéro, numérotation) d'un fascicule d'après ``dc:description``. Formes relevées sur des notices réelles :
    « 1918/03/20 (N142). », « 1922/01/01 (A2,N13)-1922/01/31. », « 1811 (A1812). » : date de parution, puis entre
    parenthèses des mentions séparées par des virgules (N : numéro, A : année). Le numéro est la mention N telle
    qu'écrite ; ``None`` s'il n'y en a pas : jamais déduit de la date ni d'une autre mention. La numérotation est
    la description entière, rendue pour lecture."""
    for d in descriptions:
        m = re.match(r"\s*\d{4}(?:/\d{2}){0,2}\s*\(([^()]*)\)", d)
        if not m:
            continue
        numero = next((x.strip()[1:].strip() for x in m.group(1).split(",") if re.match(r"\s*N\s*\S", x)), None)
        return numero or None, d.strip()
    return None, ""


def _notice_dc(dc: ET.Element, a: str, ensembles: list[str]) -> dict:
    """Notice Dublin Core (``oai_dc:dc``) d'un document Gallica -> champs communs, quelle que soit la source
    (OAIRecord ou OAI-PMH). Rien n'est complété : champ absent = vide ou ``None``."""

    def tous(tag: str) -> list[str]:
        return [e.text.strip() for e in dc.findall(f"{DC}{tag}") if (e.text or "").strip()]

    editeurs = tous("publisher")  # « [s.n.] » (sans nom) est rendu tel quel
    relations = tous("relation")
    descriptions = tous("description")
    formats = tous("format")
    types = tous("type")
    catalogue = list(dict.fromkeys(m.group(0) for r in relations if (m := re.search(r"ark:/12148/cb[0-9a-z]+", r))))
    ensemble = next((m.group(0) for r in relations if re.match(r"(?i)\s*notice d'ensemble", r)
                     and (m := re.search(r"ark:/12148/cb[0-9a-z]+", r))), None)
    # Presse (forme réelle) : la notice de titre du périodique est une relation « …/ark:/12148/cb…/date », sans
    # « Notice d'ensemble ». « Notice d'ensemble » (forme documentée) reste lue, sauf pour une monographie, où elle
    # désigne l'ensemble d'une publication en plusieurs volumes et non un périodique.
    periodique = next((f"ark:/12148/{m.group(1)}" for r in relations
                       if (m := re.fullmatch(r"https?://gallica\.bnf\.fr/ark:/12148/(cb[0-9a-z]+)/date", r))), None)
    monographie = (any("monographie" in t.lower() for t in types)
                   or any(e.startswith("gallica:typedoc:monographies") for e in ensembles))
    if periodique is None and ensemble and not monographie:
        periodique = ensemble
    numero, numerotation = numero_fascicule(descriptions)
    vues = next((int(m.group(1)) for f in formats if (m := re.search(r"Nombre total de vues\s*:\s*(\d+)", f))), None)
    return {
        "source": "gallica", "id_externe": a, "titre": " ; ".join(tous("title")),
        "date": ", ".join(tous("date")), "numero": numero, "numerotation": numerotation,
        "editeur": " ; ".join(editeurs), "lieu_edition": _lieu_edition(editeurs),
        # Institution de conservation et cote, telles que la notice les donne (dc:source) : une bibliothèque
        # partenaire n'est jamais remplacée par « BnF ».
        "conservation": " ; ".join(tous("source")),
        "type": ", ".join(types), "langue": ", ".join(tous("language")),
        "droits": ", ".join(tous("rights")), "format": ", ".join(formats), "nb_vues": vues,
        "description": " ; ".join(descriptions), "relations": relations, "notices_catalogue": catalogue,
        "notice_ensemble": ensemble, "ark_periodique": f"{periodique}/date" if periodique else None,
        "ensembles": ensembles,
        "url": f"{BASE}/ark:/12148/{a}", "iiif_manifest": f"{BASE}/iiif/ark:/12148/{a}/manifest.json",
        "mention_source": MENTION_SOURCE,
    }


def _dc_et_ensembles(root: ET.Element) -> tuple[ET.Element | None, list[str]]:
    dc = next((e for e in root.iter() if e.tag.endswith("}dc")), None)
    return dc, [e.text.strip() for e in root.iter(f"{OAI}setSpec") if (e.text or "").strip()]


def _lire_oairecord(xml_text: str, a: str) -> dict | None:
    """Réponse de ``services/OAIRecord`` -> notice, avec les indications propres à ce service (OCR, provenance)."""
    root = ET.fromstring(xml_text)
    if root.tag != "results":
        raise ValueError(f"OAIRecord : réponse inattendue (racine <{root.tag}>, <results> attendu)")
    dc, ensembles = _dc_et_ensembles(root)
    if dc is None:
        return None

    def hors_dc(tag: str) -> str:
        return (root.findtext(tag) or "").strip()

    try:
        nqa = float(hors_dc("nqamoyen"))
    except ValueError:
        nqa = None
    rec = _notice_dc(dc, a, ensembles)
    rec["titre"] = rec["titre"] or hors_dc("title")
    rec["date"] = rec["date"] or hors_dc("date")
    rec["conservation"] = rec["conservation"] or hors_dc("source")
    # Documentation OAIRecord : le texte océrisé est indexé si nqamoyen >= 050.00.
    rec.update(provenance=hors_dc("provenance"), typedoc=hors_dc("typedoc"),
               mode_indexation=hors_dc("mode_indexation"), qualite_ocr=nqa,
               ocr_indexe=nqa is not None and nqa >= 50.0)
    return rec


def _lire_oai_pmh(xml_text: str, a: str) -> tuple[dict | None, dict]:
    """Réponse ``GetRecord`` (``oai_dc``) de l'entrepôt OAI-PMH -> (notice, méta). Identifiant inconnu
    (``idDoesNotExist``) : notice ``None`` et l'erreur dans ``meta`` ; toute autre erreur OAI est levée. L'OAI-PMH
    ne donne ni la qualité de l'OCR (``nqamoyen``), ni le mode d'indexation, ni la provenance : ``None``."""
    root = ET.fromstring(xml_text)
    if root.tag != f"{OAI}OAI-PMH":
        raise ValueError(f"OAI-PMH : réponse inattendue (racine <{root.tag}>, <OAI-PMH> attendu)")
    meta = {"date_reponse": (root.findtext(f"{OAI}responseDate") or "").strip()}
    erreur = root.find(f"{OAI}error")
    if erreur is not None:
        code = erreur.get("code") or ""
        if code != "idDoesNotExist":
            raise ValueError(f"OAI-PMH : erreur {code or 'sans code'} ({(erreur.text or '').strip()})")
        return None, {**meta, "erreur_oai": {"code": code, "message": (erreur.text or "").strip()}}
    dc, ensembles = _dc_et_ensembles(root)
    if dc is None:
        return None, meta
    rec = _notice_dc(dc, a, ensembles)
    typedoc = next((e.removeprefix("gallica:typedoc:") for e in ensembles if e.startswith("gallica:typedoc:")), "")
    rec.update(provenance=None, typedoc=typedoc, mode_indexation=None, qualite_ocr=None, ocr_indexe=None,
               date_notice=(root.findtext(f".//{OAI}header/{OAI}datestamp") or "").strip())
    return rec, meta


NOTE_NOTICE = ("Champs absents de la notice : vides ou null, jamais complétés. lieu_edition : relevé entre "
               "parenthèses dans dc:publisher (« [s.n.] » = sans nom, rendu tel quel). conservation : dc:source "
               "tel quel (institution et cote ; une bibliothèque partenaire n'est pas la BnF). numero : mention "
               "N de dc:description (« 1918/03/20 (N142). »), null sinon. ark_periodique : relation "
               "« …/cb…/date » de la notice, ou « notice d'ensemble » du catalogue hors monographie.")
SUITE_NOTICE = ("gallica_pagination(ark) pour la page imprimée d'une vue ; gallica_fascicules(ark_periodique, "
                "annee) pour les autres fascicules du titre ; ark_resoudre et piece_archiver pour l'identifiant "
                "pérenne et l'archivage de la vue.")
ABSENTS_OAI_PMH = ["qualite_ocr", "mode_indexation", "ocr_indexe", "provenance"]


def _repli_justifie(exc: Exception) -> bool:
    """OAIRecord a-t-il échoué pour une raison d'accès (blocage anti-robot, coupe-circuit, erreur réseau, service
    saturé ou en panne) ? Une réponse du service lui-même (400, 404 : document non indexé ; réponse illisible) et
    un refus du plugin (budget d'enquête, plafond journalier) ne déclenchent pas le repli."""
    from ..budget import BudgetEpuise, PlafondAtteint

    if not isinstance(exc, SourceError) or isinstance(exc, (BudgetEpuise, PlafondAtteint)):
        return False
    if exc.bloque_antirobot or exc.coupe_circuit:
        return True
    return exc.status is None or exc.status == 429 or exc.status >= 500


def _notice_oai_pmh(ctx: SourceContext, a: str, echec: dict) -> dict:
    """Repli de ``notice`` : ``GetRecord`` (``oai_dc``) sur l'entrepôt OAI-PMH de la BnF. ``echec`` : enveloppe
    d'erreur (déjà journalisée) du service OAIRecord ; elle est rendue telle quelle, complétée du motif, si le
    repli échoue aussi."""
    identifiant = f"{OAI_PREFIXE}{a}"
    params = {"ark": a, "identifier": identifiant}
    try:
        xml_text, cached = ctx.http.get(OAI_PMH, params={"verb": "GetRecord", "metadataPrefix": "oai_dc",
                                                         "identifier": identifiant},
                                        ttl=90 * DAY, source="gallica", parse="text")
        rec, meta = _lire_oai_pmh(xml_text, a)
    except Exception as exc:  # noqa: BLE001
        err = error_envelope(ctx, "gallica", "oai-pmh", params, exc)
        echec["repli"] = {"service": "oai-pmh", "statut": err.get("statut") or "erreur", "motif": err["erreur"],
                          "journal": err["journal"]}
        return echec
    repli = {"de": "oairecord", "vers": "oai-pmh", "statut_oairecord": echec.get("statut") or "erreur",
             "motif": echec["erreur"], "journal_oairecord": echec["journal"]}
    commun = {"ark": a, "service": "oai-pmh", "repli": repli, "entrepot": OAI_PMH, **meta}
    if rec is None:
        return envelope(ctx, "gallica", "oai-pmh", params, [], 0, cached, **commun,
                        resume="notice inconnue de l'entrepôt OAI-PMH" if "erreur_oai" in meta
                        else "notice absente de la réponse OAI-PMH")
    return envelope(ctx, "gallica", "oai-pmh", params, [rec], 1, cached, **commun,
                    champs_indisponibles=ABSENTS_OAI_PMH,
                    note=NOTE_NOTICE + " Source : entrepôt OAI-PMH de la BnF (moissonnage officiel), interrogé "
                         "parce que OAIRecord n'a pas répondu ; il ne donne ni la qualité de l'OCR, ni le mode "
                         "d'indexation, ni la provenance (null : inconnus).",
                    suite=SUITE_NOTICE)


def notice(ctx: SourceContext, ark: str) -> dict:
    """Notice Dublin Core d'un document numérique (titre, date, numéro, éditeur, lieu d'édition, institution de
    conservation) : service OAIRecord de l'API Document, puis, s'il est bloqué ou injoignable, entrepôt OAI-PMH
    de la BnF. ``service`` dit lequel a répondu ; chaque requête est journalisée, échec du premier compris."""
    params = {"ark": ark}
    try:
        a = ark_id(ark)
    except ValueError as exc:
        return error_envelope(ctx, "gallica", "oairecord", params, exc)
    params["ark"] = a
    try:
        xml_text, cached = ctx.http.get(f"{BASE}/services/OAIRecord", params=params, ttl=90 * DAY, source="gallica",
                                        parse="text")
        rec = _lire_oairecord(xml_text, a)
    except Exception as exc:  # noqa: BLE001
        echec = error_envelope(ctx, "gallica", "oairecord", params, exc)
        return _notice_oai_pmh(ctx, a, echec) if _repli_justifie(exc) else echec
    if rec is None:
        return envelope(ctx, "gallica", "oairecord", params, [], 0, cached, ark=a, service="oairecord",
                        resume="notice absente de la réponse OAIRecord")
    return envelope(ctx, "gallica", "oairecord", params, [rec], 1, cached, ark=a, service="oairecord",
                    note=NOTE_NOTICE, suite=SUITE_NOTICE)


def search_in_document(ctx: SourceContext, ark: str, texte: str) -> dict:
    params = {"ark": ark, "query": texte}
    try:
        ark = ark_id(ark)
        params["ark"] = ark
        xml_text, cached = ctx.http.get(f"{BASE}/services/ContentSearch", params=params, ttl=90 * DAY,
                                        source="gallica", parse="text")
        root = ET.fromstring(xml_text)
    except Exception as exc:  # noqa: BLE001
        return error_envelope(ctx, "gallica", "contentsearch", params, exc)
    hits = []
    for item in root.iter("item"):
        pid = item.findtext("p_id") or ""
        page = int(pid.split("_")[-1]) if pid.split("_")[-1].isdigit() else None
        content = re.sub(r"<[^>]+>", "", html.unescape(item.findtext("content") or ""))
        hits.append({"source": "gallica", "id_externe": f"{ark}/f{page}", "titre": f"{ark} page {page}",
                     "page": page, "vue": page, "page_imprimee": None, "extrait": content.strip()[:500],
                     "url": f"{BASE}/ark:/12148/{ark}/f{page}.item" if page else f"{BASE}/ark:/12148/{ark}",
                     "image": f"{BASE}/iiif/ark:/12148/{ark}/f{page}/full/full/0/native.jpg" if page else ""})
    extra = {}
    if any(h["vue"] for h in hits):
        # « page » (champ historique) et « vue » : numéro de vue Gallica (fN). La page imprimée vient du service
        # Pagination ; elle reste None s'il ne répond pas ou si la vue n'est pas paginée.
        imprimees, motif = pages_imprimees(ctx, ark)
        for h in hits:
            h["page_imprimee"] = imprimees.get(h["vue"])
        extra["pagination_document"] = ({"statut": "indisponible", "motif": motif} if motif
                                        else {"statut": "lue", "service": "Pagination"})
    return envelope(ctx, "gallica", "contentsearch", params, hits, len(hits), cached, **extra)


def text(ctx: SourceContext, ark: str, page: int | None = None, max_caracteres: int = 20000) -> dict:
    try:
        a = ark_id(ark)
    except ValueError as exc:
        return error_envelope(ctx, "gallica", "texteBrut", {"ark": ark, "page": page}, exc)
    url = f"{BASE}/ark:/12148/{a}" + (f"/f{page}" if page else "") + ".texteBrut"
    try:
        raw, cached = ctx.http.get(url, ttl=365 * DAY, source="gallica", parse="text")
    except Exception as exc:  # noqa: BLE001
        return error_envelope(ctx, "gallica", "texteBrut", {"ark": a, "page": page}, exc)
    body = re.sub(r"(?is)<(script|style).*?</\1>", "", raw)
    body = re.sub(r"<br\s*/?>|</p>", "\n", body)
    body = html.unescape(re.sub(r"<[^>]+>", "", body))
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    ctx.journal.add("gallica", "texteBrut", {"ark": a, "page": page}, "positif" if body else "negatif",
                    nb_resultats=1 if body else 0, cache=cached, references=[url])
    return {"source": "gallica", "ark": a, "page": page, "url": url, "longueur": len(body),
            "texte": body[:max_caracteres], "tronque": len(body) > max_caracteres,
            "avertissement": "Texte OCR : vérifier toute donnée sur l'image (gallica_iiif) avant de la citer."}


def alto(ctx: SourceContext, ark: str, page: int) -> dict:
    try:
        a = ark_id(ark)
    except ValueError as exc:
        return error_envelope(ctx, "gallica", "alto", {"ark": ark, "page": page}, exc)
    params = {"O": a, "E": "ALTO", "Deb": str(page)}
    try:
        raw, cached = ctx.http.get(f"{BASE}/RequestDigitalElement", params=params, ttl=365 * DAY,
                                   source="gallica", parse="text")
        root = ET.fromstring(raw)
    except Exception as exc:  # noqa: BLE001
        return error_envelope(ctx, "gallica", "alto", params, exc)
    lines = []
    for el in root.iter():
        if el.tag.endswith("TextLine"):
            words = [s.get("CONTENT", "") for s in el if s.tag.endswith("String")]
            confs = [float(s.get("WC")) for s in el if s.tag.endswith("String") and s.get("WC")]
            lines.append({"texte": " ".join(words), "confiance": round(sum(confs) / len(confs), 2) if confs else None,
                          "x": el.get("HPOS"), "y": el.get("VPOS")})
    ctx.journal.add("gallica", "alto", params, "positif" if lines else "negatif", nb_resultats=len(lines), cache=cached)
    return {"source": "gallica", "ark": a, "page": page, "lignes": lines[:2000], "nb_lignes": len(lines)}


def iiif(ark: str, page: int | None = None, region: str = "full", taille: str = "full") -> dict:
    try:
        a = ark_id(ark)
    except ValueError as exc:
        return {"erreur": str(exc), "requete": {"ark": ark, "page": page},
                "conseil": "Donner un ARK Gallica (ark:/12148/bpt6k…, btv1b…) ou une URL gallica.bnf.fr."}
    out = {"manifest": f"{BASE}/iiif/ark:/12148/{a}/manifest.json", "visionneuse": f"{BASE}/ark:/12148/{a}"}
    if page:
        out["image"] = f"{BASE}/iiif/ark:/12148/{a}/f{page}/{region}/{taille}/0/native.jpg"
        out["info"] = f"{BASE}/iiif/ark:/12148/{a}/f{page}/info.json"
        out["visionneuse"] = f"{BASE}/ark:/12148/{a}/f{page}.item"
    return out
