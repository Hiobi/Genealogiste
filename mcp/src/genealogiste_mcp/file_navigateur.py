"""File de parcours navigateur d'une enquête (#491).

Quand un service d'archives oppose un défi anti-robot, la recherche automatisée s'arrête mais la localisation
reste connue de l'état d'enquête : tâches manuelles « à faire » et registres dont il reste des vues à lire. Ce
module en fait une file ordonnée que l'utilisateur parcourt lui-même dans son navigateur, regroupée par service
(une seule vérification par domaine) puis par registre (vues contiguës ensemble), et rapproche ensuite les images
qu'il a déposées dans un dossier.

Tout est local : état d'enquête, référentiel des services, planification du sondage. Aucune requête, aucun
contournement. Aucune adresse n'est construite : une entrée ne porte que l'adresse notée dans la tâche ou le
registre ; à défaut, le lien public du service tiré du référentiel et une consigne de navigation
(``url_exacte: false``).
"""

from __future__ import annotations

import re
from pathlib import Path

from . import acces_archives, archives, ark, sondage
from .enquetes import TERMINES, Enquetes, _soustraire, cle_source

SANS_SERVICE = "Service non précisé"
_HTTP = re.compile(r"^https?://\S+$", re.I)
_ANNEE = re.compile(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)")
_VUE = re.compile(r"^[ _-]*v(?:ue)?[ _-]*(\d{1,5})(?!\d)", re.I)


def _url(valeur) -> str:
    """Adresse http(s) notée telle quelle dans l'enquête, sinon rien : jamais d'adresse dérivée."""
    v = str(valeur or "").strip()
    return v if _HTTP.match(v) else ""


def _annee(*valeurs) -> int | None:
    for v in valeurs:
        if isinstance(v, list | tuple):
            v = " ".join(str(x) for x in v)
        if m := _ANNEE.search(str(v or "")):
            return int(m.group(1))
    return None


def _service(code: str) -> dict:
    """Ce que le référentiel local sait du service : nom, lien public, protection relevée."""
    s = archives.by_code(code) if code else None
    if not s:
        return {}
    out = {"nom": s.get("nom", ""), "lien": _url(s.get("visionneuse")) or _url(s.get("site"))}
    if manuel := acces_archives.consultation_manuelle(s):
        out["protection"] = manuel["protection"]
    return {k: v for k, v in out.items() if v}


def _piste(e: dict, pid: str) -> str:
    p = next((x for x in e.get("pistes", []) if pid and x.get("id") == pid), None)
    return (p or {}).get("question", "")


def _pages_estimees(r: dict) -> list[dict]:
    """Vue à ouvrir d'abord d'après les sondages en cours du registre (sondage.planifier, calcul local)."""
    out = []
    for s in r.get("sondages", []):
        if s.get("statut") != "en_cours" or not r.get("nb_vues"):
            continue
        try:
            plan = sondage.planifier(r["nb_vues"], s["cible"], Enquetes._lectures_sondage(r, s, []),
                                     s.get("type_acte", ""), r.get("periode"), r.get("bornes"),
                                     s.get("ordre_series"))
        except (sondage.SondageError, KeyError, TypeError, ValueError):
            continue
        vues = [plan["prochaine_vue"]] if plan.get("prochaine_vue") else list(plan.get("vues") or [])
        out += [{"vue": v, "cible": s["cible"], "type_acte": s.get("type_acte", "")} for v in vues]
    return out


def _cherche(e: dict, element: dict, sondages: list[dict] | None = None) -> str:
    if element.get("recherche"):
        return str(element["recherche"])
    if q := _piste(e, element.get("piste", "")):
        return q
    for s in sondages or []:
        if s.get("statut") == "en_cours":
            return f"Acte{' ' + s['type_acte'] if s.get('type_acte') else ''} du {s['cible']}"
    return e.get("sujet", "")


def _entree_tache(e: dict, t: dict, lien_service: str, registre: dict | None) -> dict:
    url = _url(t.get("url"))
    a = ark.find(url) if url else None
    source = registre or {}
    out = {"ref": t["id"], "type": "tache", "tache": t["id"], "registre": source.get("id"),
           "service": t.get("service") or source.get("service") or "",
           "cote": t.get("cote") or source.get("cote") or "",
           "commune": t.get("commune") or source.get("commune") or "",
           "annee": t.get("annee") or source.get("annee") or _annee(source.get("periode")),
           "vues": None, "page_estimee": a.vue if a else None,
           "cherche": (_cherche(e, t) if t.get("recherche") or _piste(e, t.get("piste", "")) or not registre
                       else _cherche(e, registre, registre.get("sondages"))),
           "description": t.get("description", ""),
           "url": url or lien_service, "url_exacte": bool(url),
           "url_origine": "tache" if url else ("service" if lien_service else ""),
           "fichier": t["id"]}
    out["consigne"] = ("Ouvrir le lien, puis enregistrer la vue demandée." if url else
                       "Adresse précise inconnue : " + ("partir de la recherche publique du service" if lien_service
                                                        else "ouvrir le site du service")
                       + " et suivre la description de la tâche"
                       + (f" (cote {out['cote']})" if out["cote"] else "") + ".")
    return out


def _entrees_registre(e: dict, r: dict, lien_service: str) -> list[dict]:
    bornes = r.get("bornes") or ([1, r["nb_vues"]] if r.get("nb_vues") else None)
    restantes = _soustraire(bornes, r.get("vues_lues", [])) if bornes else [None]
    url = _url(r.get("source"))
    estimees = _pages_estimees(r)
    commun = {"type": "registre", "tache": None, "registre": r["id"], "service": r.get("service", ""),
              "cote": r.get("cote", ""), "commune": r.get("commune", ""),
              "annee": r.get("annee") or _annee(*(s.get("cible") for s in r.get("sondages", [])
                                                  if s.get("statut") == "en_cours"), r.get("periode")),
              "cherche": _cherche(e, r, r.get("sondages")), "url": url or lien_service, "url_exacte": bool(url),
              "url_origine": "registre" if url else ("service" if lien_service else "")}
    repere = r.get("cote") or r.get("source") or r.get("titre") or r["id"]
    out = []
    for vues in restantes:
        if vues is None:
            quoi, ref = "le registre (nombre de vues inconnu : le relever)", r["id"]
            page = estimees[0]["vue"] if estimees else None
        else:
            de, a = vues
            quoi = f"la vue {de}" if de == a else f"les vues {de} à {a}"
            ref = f"{r['id']}_v{de}" if de == a else f"{r['id']}_v{de}-{a}"
            page = next((x["vue"] for x in estimees if de <= x["vue"] <= a), None)
        if url:
            consigne = f"Ouvrir le registre par le lien, puis afficher {quoi}."
        else:
            consigne = ("Adresse du registre inconnue : "
                        + ("partir de la recherche publique du service" if lien_service
                           else "ouvrir le site du service")
                        + f", retrouver le registre {repere}, puis afficher {quoi}.")
        if page:
            consigne += f" Commencer par la vue {page} (page estimée par le sondage)."
        out.append({**commun, "ref": ref, "vues": vues, "page_estimee": page, "consigne": consigne,
                    "fichier": f"{r['id']}_v<numéro de vue>"})
    return out


def construire(e: dict, service: str = "") -> dict:
    """File ordonnée des consultations manuelles d'une enquête : tâches « à faire » et vues restantes des
    registres non terminés, par service puis par registre. ``service`` restreint la file à un service."""
    filtre = (service or "").strip().casefold()
    registres = [r for r in e.get("registres", []) if r.get("statut") not in TERMINES]
    par_cle = {r["cle"]: r for r in registres if r.get("cle")}
    services: dict[str, dict] = {}

    def groupe(code: str, registre: dict | None, tache: dict | None = None) -> dict | None:
        if filtre and (code or "").strip().casefold() != filtre:
            return None
        s = services.get(code)
        if s is None:
            info = _service(code)
            s = services[code] = {"service": code, "nom": info.get("nom", "") or (code or SANS_SERVICE),
                                  "lien_service": info.get("lien", ""), "protection": info.get("protection", ""),
                                  "groupes": []}
        cle = registre["id"] if registre else f"tache:{tache['id']}"
        g = next((x for x in s["groupes"] if x["cle"] == cle), None)
        if g is None:
            src = registre or {}
            g = {"cle": cle, "registre": src.get("id"), "cote": src.get("cote", ""), "titre": src.get("titre", ""),
                 "commune": src.get("commune", ""), "periode": src.get("periode"), "entrees": []}
            s["groupes"].append(g)
        return g

    for r in registres:  # registres d'abord : leurs groupes existent quand une tâche s'y rattache
        if (g := groupe(r.get("service", ""), r)) is not None:
            g["entrees"] += _entrees_registre(e, r, services[r.get("service", "")]["lien_service"])
    for t in e.get("taches_manuelles", []):
        if t.get("statut") != "a_faire":
            continue
        r = par_cle.get(cle_source(t["url"])) if t.get("url") else None
        code = t.get("service") or (r or {}).get("service", "")
        if (g := groupe(code, r, t)) is not None:
            g["entrees"].insert(sum(x["type"] == "tache" for x in g["entrees"]),
                                _entree_tache(e, t, services[code]["lien_service"], r))

    liste = sorted(services.values(), key=lambda s: (not s["service"], s["service"].casefold()))
    for s in liste:
        s["groupes"] = [g for g in s["groupes"] if g["entrees"]]
        s["groupes"].sort(key=lambda g: g["registre"] is None)  # registres, puis tâches sans registre (ordre stable)
        for g in s["groupes"]:
            del g["cle"]
    liste = [s for s in liste if s["groupes"]]
    entrees = [x for s in liste for g in s["groupes"] for x in g["entrees"]]
    return {"enquete": e["id"], "sujet": e.get("sujet", ""), "services": liste, "total": len(entrees),
            "url_exactes": sum(x["url_exacte"] for x in entrees),
            "sans_url_exacte": [x["ref"] for x in entrees if not x["url_exacte"]]}


# ---------------------------------------------------------------------------- livrable Markdown

def _lien(texte: str, url: str) -> str:
    if not _url(url) or re.search(r"[<>()\[\]]", url):
        return f"{texte} : `{url}`" if url else ""
    return f"[{texte}]({url})"


def _ligne(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


def markdown(file: dict, jour: str) -> str:
    """Livrable remis à l'utilisateur : cases à cocher, liens cliquables, nom de fichier attendu au retour."""
    n = file["total"]
    out = [f"# File de parcours navigateur : {_ligne(file['sujet'])}", "",
           f"Enquête `{file['enquete']}`, file établie le {jour} : {n} consultation{'s' if n > 1 else ''} "
           f"dans {len(file['services'])} service{'s' if len(file['services']) > 1 else ''}.", "",
           "Ces consultations n'ont pas pu être faites automatiquement. Ouvrez chaque lien dans votre navigateur : "
           "la vérification du service se passe une fois par site, puis les liens suivants du même service "
           "s'ouvrent directement. Enregistrez chaque vue dans un même dossier, sous le nom indiqué, puis cochez "
           "la ligne. Quand le dossier est prêt, indiquez-le pour la reprise en lot.", "",
           "Une ligne marquée « adresse à retrouver » ne porte pas l'adresse précise de la vue : le lien mène à "
           "la recherche publique du service et la consigne dit comment y arriver.", ""]
    for s in file["services"]:
        titre = s["nom"] if s["nom"] in (s["service"], SANS_SERVICE) else f"{s['service']} ({s['nom']})"
        out += [f"## {_ligne(titre)}", ""]
        if s["lien_service"]:
            out += [_lien("Site du service", s["lien_service"])
                    + (f" (protection relevée : {s['protection']})" if s["protection"] else ""), ""]
        for g in s["groupes"]:
            if g["registre"]:
                details = [_ligne(v) for v in (g["cote"], g["titre"], g["commune"]) if v]
                if g["periode"]:
                    details.append("période " + _ligne(" à ".join(str(v) for v in g["periode"])
                                                        if isinstance(g["periode"], list) else g["periode"]))
                out += [f"### Registre {g['registre']}" + (" : " + ", ".join(details) if details else ""), ""]
            for x in g["entrees"]:
                if x["vues"]:
                    de, a = x["vues"]
                    objet = f"vue {de}" if de == a else f"vues {de} à {a}"
                elif x["type"] == "registre":
                    objet = "registre entier"
                else:
                    objet = "tâche " + x["tache"]
                contexte = [str(v) for v in (x["commune"], x["annee"]) if v]
                if x["type"] == "tache" and x["cote"]:
                    contexte.insert(0, f"cote {x['cote']}")
                if x["page_estimee"]:
                    contexte.append(f"page estimée {x['page_estimee']}")
                tete = f"- [ ] **{x['ref']}** : {objet}" + (f" ({_ligne(', '.join(contexte))})" if contexte else "")
                if not x["url_exacte"]:
                    tete += " (adresse à retrouver)"
                out.append(tete)
                if x["url"]:
                    libelle = {"tache": "Ouvrir la page", "registre": "Ouvrir le registre"}.get(
                        x["url_origine"], "Recherche publique du service")
                    out.append("  - " + _lien(libelle, x["url"]))
                out.append(f"  - Recherché : {_ligne(x['cherche'])}")
                if x["type"] == "tache" and x["description"]:
                    out.append(f"  - Tâche : {_ligne(x['description'])}")
                out.append(f"  - Consigne : {x['consigne']}")
                out.append(f"  - Enregistrer sous : `{x['fichier']}` (extension du fichier conservée)")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------------------- retour : dossier d'images

def rapprocher(file: dict, dossier: Path) -> dict:
    """Rapproche par leur nom les fichiers déposés dans ``dossier`` des entrées de la file : ``t1.jpg`` pour la
    tâche t1, ``r1_v12.jpg`` pour la vue 12 du registre r1 (casse indifférente, suite du nom libre). Lecture
    seule : rend les notes d'enquête à passer à enquete_noter une fois les pièces archivées et lues."""
    entrees = [x for s in file["services"] for g in s["groupes"] for x in g["entrees"]]
    taches = {x["tache"] for x in entrees if x["type"] == "tache"}
    registres = {x["registre"] for x in entrees if x["type"] == "registre"}
    ids = sorted(taches | registres, key=len, reverse=True)  # t10 avant t1
    rapproches, inconnus, ambigus = [], [], []
    for f in sorted(p for p in dossier.iterdir() if p.is_file() and not p.name.startswith(".")):
        stem = f.stem.casefold()
        i = next((i for i in ids if stem.startswith(i.casefold())
                  and not stem[len(i):len(i) + 1].isalnum()), None)
        if i is None:
            inconnus.append(f.name)
            continue
        if i in taches and i in registres:
            ambigus.append(f.name)
            continue
        if i in taches:
            rapproches.append({"fichier": f.name, "tache": i})
            continue
        m = _VUE.match(stem[len(i):])
        rapproches.append({"fichier": f.name, "registre": i, "vue": int(m.group(1)) if m else None})
    a_noter = [{"tache": {"id": t, "statut": "faite",
                          "resultat": "Vue déposée par l'utilisateur : "
                                      + ", ".join(x["fichier"] for x in rapproches if x.get("tache") == t)}}
               for t in sorted({x["tache"] for x in rapproches if x.get("tache")})]
    for r in sorted({x["registre"] for x in rapproches if x.get("registre")}):
        vues = sorted({x["vue"] for x in rapproches if x.get("registre") == r and x["vue"]})
        if vues:
            a_noter.append({"registre": {"id": r, "vues_lues": vues}})
    vus_t = {x["tache"] for x in rapproches if x.get("tache")}
    vus_r = {x["registre"] for x in rapproches if x.get("registre")}
    return {"dossier": str(dossier), "rapproches": rapproches, "non_rapproches": inconnus, "ambigus": ambigus,
            "sans_fichier": [x["ref"] for x in entrees
                             if (x["tache"] not in vus_t if x["type"] == "tache" else x["registre"] not in vus_r)],
            "a_noter": a_noter,
            "consigne": ("Reprendre le dossier en lot : pieces_inventaire, pieces_proposer (renommages), accord, "
                         "pieces_appliquer. Une fois chaque pièce archivée et lue, passer les éléments de a_noter à "
                         "enquete_noter (tâche faite ; vues lues du registre, avec la lecture de chaque vue). Un "
                         "fichier non rapproché ou ambigu se rattache avec l'utilisateur ; une vue de registre "
                         "sans numéro (vue : null) se note après lecture.")}
