"""Gallica (BnF) : SRU, API Document (Issues, Pagination, OAIRecord, ContentSearch), texte brut, ALTO, IIIF.

Documentation officielle : https://api.bnf.fr/fr/api-gallica-de-recherche (SRU) et
https://api.bnf.fr/fr/api-document-de-gallica (API Document). Les analyseurs de ``Issues``, ``Pagination`` et
``OAIRecord`` (#430) sont écrits d'après les exemples de cette documentation : gallica.bnf.fr répond 403
(Cloudflare) depuis le poste de développement (relevé du 2026-12-07, docs/presse-ancienne.md), et les réponses de
``tests/fixtures/gallica/`` sont marquées « forme documentée, non rejouée » jusqu'à leur capture réelle
(``make capture-gallica``). Aucun contournement : un blocage est rendu tel quel (``bloque_antirobot``).
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from .base import DAY, SourceContext, envelope, error_envelope

SRU = "https://gallica.bnf.fr/SRU"
BASE = "https://gallica.bnf.fr"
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


def notice(ctx: SourceContext, ark: str) -> dict:
    """Service OAIRecord de l'API Document : notice Dublin Core d'un document numérique (titre, date, éditeur,
    lieu d'édition, fonds de conservation, provenance) et indications techniques (OCR)."""
    params = {"ark": ark}
    try:
        a = ark_id(ark)
        params["ark"] = a
        xml_text, cached = ctx.http.get(f"{BASE}/services/OAIRecord", params=params, ttl=90 * DAY, source="gallica",
                                        parse="text")
        root = ET.fromstring(xml_text)
        if root.tag != "results":
            raise ValueError(f"OAIRecord : réponse inattendue (racine <{root.tag}>, <results> attendu)")
    except Exception as exc:  # noqa: BLE001
        return error_envelope(ctx, "gallica", "oairecord", params, exc)
    dc = next((e for e in root.iter() if e.tag.endswith("}dc")), None)
    if dc is None:
        return envelope(ctx, "gallica", "oairecord", params, [], 0, cached, ark=a,
                        resume="notice absente de la réponse OAIRecord")

    def tous(tag: str) -> list[str]:
        return [e.text.strip() for e in dc.findall(f"{DC}{tag}") if (e.text or "").strip()]

    def hors_dc(tag: str) -> str:
        return (root.findtext(tag) or "").strip()

    editeurs = tous("publisher")
    relations = tous("relation")
    catalogue = [m.group(0) for r in relations if (m := re.search(r"ark:/12148/cb[0-9a-z]+", r))]
    ensemble = next((m.group(0) for r in relations if re.match(r"(?i)\s*notice d'ensemble", r)
                     and (m := re.search(r"ark:/12148/cb[0-9a-z]+", r))), None)
    try:
        nqa = float(hors_dc("nqamoyen"))
    except ValueError:
        nqa = None
    rec = {
        "source": "gallica", "id_externe": a, "titre": " ; ".join(tous("title")) or hors_dc("title"),
        "date": ", ".join(tous("date")) or hors_dc("date"),
        "editeur": " ; ".join(editeurs), "lieu_edition": _lieu_edition(editeurs),
        "conservation": " ; ".join(tous("source")) or hors_dc("source"), "provenance": hors_dc("provenance"),
        "type": ", ".join(tous("type")), "typedoc": hors_dc("typedoc"), "langue": ", ".join(tous("language")),
        "droits": ", ".join(tous("rights")), "format": ", ".join(tous("format")),
        "description": " ; ".join(tous("description")), "relations": relations, "notices_catalogue": catalogue,
        "ark_periodique": f"{ensemble}/date" if ensemble else None,
        "mode_indexation": hors_dc("mode_indexation"), "qualite_ocr": nqa,
        # Documentation OAIRecord : le texte océrisé est indexé si nqamoyen >= 050.00.
        "ocr_indexe": nqa is not None and nqa >= 50.0,
        "url": f"{BASE}/ark:/12148/{a}", "iiif_manifest": f"{BASE}/iiif/ark:/12148/{a}/manifest.json",
        "mention_source": MENTION_SOURCE,
    }
    return envelope(ctx, "gallica", "oairecord", params, [rec], 1, cached, ark=a,
                    note="Champs absents de la notice : vides ou null, jamais complétés. lieu_edition : relevé "
                         "entre parenthèses dans dc:publisher. ark_periodique : seulement si la notice renvoie à "
                         "une « notice d'ensemble » du catalogue.",
                    suite="gallica_pagination(ark) pour la page imprimée d'une vue ; gallica_fascicules("
                          "ark_periodique, annee) pour les autres fascicules du titre ; ark_resoudre et "
                          "piece_archiver pour l'identifiant pérenne et l'archivage de la vue.")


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
