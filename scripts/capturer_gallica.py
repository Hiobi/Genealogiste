"""Capture des réponses réelles de Gallica pour les tests (#430), HORS CI, depuis une connexion non bloquée.

Les analyseurs de ``sources/gallica.py`` (SRU, Issues, Pagination, OAIRecord, ContentSearch) sont testés sur les
fichiers de ``mcp/tests/fixtures/gallica/``. Tant que gallica.bnf.fr répond 403 (Cloudflare) depuis le poste de
développement, ces fichiers reprennent les exemples de la documentation officielle (api.bnf.fr) et le manifeste
les marque « forme documentée, non rejouée ». Ce script rejoue les URL du manifeste et remplace chaque fichier par
la réponse réelle.

Règles :

- lecture seule (GET), une seule tentative par URL, au moins 1 s entre deux requêtes (``--intervalle``) ;
- agent utilisateur du projet, tel quel : aucune usurpation de navigateur, aucun cookie, aucune résolution de
  défi, aucun mandataire ; ``robots.txt`` n'est pas contourné ;
- un 403, un 429 ou une page anti-robot arrête la capture : rien n'est écrit pour cette URL, les suivantes ne sont
  pas tentées, la tentative est consignée au manifeste (``derniere_tentative``) ;
- seule une réponse 200 dont la racine XML est celle attendue (champ ``racine``) remplace un fichier ; le manifeste
  reçoit alors ``origine: capture réelle``, la date, le statut, le type et l'empreinte.

Import manuel (``--depuis DOSSIER``) : si le service refuse tout client automatisé, le mainteneur ouvre lui-même
chaque URL (``--lister``) dans son navigateur et enregistre le XML affiché sous le nom du manifeste dans DOSSIER.
Le script ne fait alors **aucune requête** : il vérifie que chaque fichier est du XML à la racine attendue (pas une
page anti-robot), le copie et marque ``origine: capture manuelle``. Les fichiers absents de DOSSIER sont ignorés.

Après une capture : relancer ``make test`` ; un test qui échoue signale un écart entre la documentation et le
service réel (à corriger dans l'analyseur, pas dans la réponse capturée).

Usage : uv run python ../scripts/capturer_gallica.py [--lister] [--fichier NOM]... [--intervalle S] [--dossier D]
        [--depuis DOSSIER_DES_FICHIERS_ENREGISTRES]
Code de sortie : 0 tout est capturé (ou --lister) ; 2 blocage ou réponse inattendue ; 1 erreur d'usage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

DOSSIER = Path(__file__).resolve().parents[1] / "mcp" / "tests" / "fixtures" / "gallica"
MANIFESTE = "MANIFESTE.json"
HOTE = "gallica.bnf.fr"
UA = "genealogiste-mcp (capture des reponses Gallica pour les tests ; hors CI, lecture seule, une requete par URL)"
INTERVALLE_MIN = 1.0  # (s) plancher : limite de débit du plugin pour gallica.bnf.fr
INTERVALLE = 2.0
DELAI = 30.0
CAPTURE = "capture réelle"
MANUELLE = "capture manuelle"
REELLES = (CAPTURE, MANUELLE)
MARQUES_ANTIROBOT = ("cf-error-details", "attention required", "just a moment", "you have been blocked",
                     "cf-chl", "captcha")


def maintenant() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def antirobot(statut: int, en_tetes: dict, corps: str) -> str:
    """Motif si la réponse est un blocage ou un défi anti-robot, sinon ''. Détection seule : rien n'est tenté."""
    if statut in (403, 429):
        return f"HTTP {statut}" + (" (Cloudflare)" if "cloudflare" in (en_tetes.get("server") or "").lower() else "")
    if en_tetes.get("cf-mitigated"):
        return f"défi Cloudflare (cf-mitigated: {en_tetes['cf-mitigated']})"
    debut = corps[:4000].lower()
    if "text/html" in (en_tetes.get("content-type") or "").lower() and any(m in debut for m in MARQUES_ANTIROBOT):
        return "page anti-robot (HTML à la place de la réponse XML)"
    return ""


def controler(entree: dict) -> None:
    url = urlsplit(entree["url"])
    if url.scheme != "https" or url.hostname != HOTE:
        raise ValueError(f"{entree['fichier']} : URL hors de https://{HOTE} ({entree['url']})")
    if entree.get("methode", "GET") != "GET":
        raise ValueError(f"{entree['fichier']} : seule la méthode GET est rejouée")
    if Path(entree["fichier"]).name != entree["fichier"]:
        raise ValueError(f"{entree['fichier']} : nom de fichier simple attendu")


def capturer(dossier: Path, obtenir: Callable[[str], httpx.Response], fichiers: list[str] | None = None,
             intervalle: float = INTERVALLE, dormir: Callable[[float], None] = time.sleep,
             sortie: Callable[[str], None] = print) -> int:
    """Rejoue les URL du manifeste de ``dossier`` avec ``obtenir`` ; écrit les réponses 200 conformes et met à
    jour le manifeste. Renvoie le code de sortie."""
    if intervalle < INTERVALLE_MIN:
        raise ValueError(f"intervalle={intervalle} : au moins {INTERVALLE_MIN} s entre deux requêtes")
    chemin = dossier / MANIFESTE
    manifeste = json.loads(chemin.read_text(encoding="utf-8"))
    entrees = [e for e in manifeste["reponses"] if not fichiers or e["fichier"] in fichiers]
    inconnus = set(fichiers or ()) - {e["fichier"] for e in entrees}
    if inconnus:
        raise ValueError(f"fichier(s) absent(s) du manifeste : {', '.join(sorted(inconnus))}")
    for e in entrees:
        controler(e)
    code = 0
    for n, e in enumerate(entrees):
        if n:
            dormir(intervalle)
        quand = maintenant()
        try:
            rep = obtenir(e["url"])
        except httpx.HTTPError as exc:
            e["derniere_tentative"] = {"date": quand, "statut": None, "motif": f"aucune réponse ({type(exc).__name__})"}
            sortie(f"AVERT  {e['fichier']} : aucune réponse ({type(exc).__name__}) ; capture arrêtée")
            code = 2
            break
        en_tetes = {k.lower(): v for k, v in rep.headers.items()}
        motif = antirobot(rep.status_code, en_tetes, rep.text)
        if motif:
            e["derniere_tentative"] = {"date": quand, "statut": rep.status_code, "motif": motif}
            sortie(f"BLOQUE {e['fichier']} : {motif} ; capture arrêtée, aucun contournement (relancer depuis une "
                   "connexion non bloquée)")
            code = 2
            break
        probleme = ""
        if rep.status_code != 200:
            probleme = f"HTTP {rep.status_code}"
        else:
            try:
                racine = ET.fromstring(rep.content).tag
                if racine != e.get("racine", racine):
                    probleme = f"racine <{racine}> au lieu de <{e['racine']}>"
            except ET.ParseError as exc:
                probleme = f"XML illisible ({exc})"
        if probleme:
            e["derniere_tentative"] = {"date": quand, "statut": rep.status_code, "motif": probleme}
            sortie(f"ECART  {e['fichier']} : {probleme} ; fichier laissé tel quel")
            code = 2
            continue
        (dossier / e["fichier"]).write_bytes(rep.content)
        e.update(origine=CAPTURE, date=quand, statut=200, type=en_tetes.get("content-type", ""),
                 octets=len(rep.content), empreinte="sha256:" + hashlib.sha256(rep.content).hexdigest(),
                 client="scripts/capturer_gallica.py, User-Agent du projet, sans clé ni cookie")
        e.pop("derniere_tentative", None)
        sortie(f"OK     {e['fichier']} : {len(rep.content)} octets")
    _conclure(chemin, manifeste, sortie)
    return code


def _conclure(chemin: Path, manifeste: dict, sortie: Callable[[str], None]) -> None:
    restants = [e["fichier"] for e in manifeste["reponses"] if e.get("origine") not in REELLES]
    if not restants:
        manifeste["etat"] = f"capture réelle ({maintenant()[:10]}) : toutes les réponses viennent de gallica.bnf.fr"
    chemin.write_text(json.dumps(manifeste, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sortie(f"{len(manifeste['reponses']) - len(restants)}/{len(manifeste['reponses'])} réponses réelles"
           + (f" ; restent en forme documentée : {', '.join(restants)}" if restants else ""))


def importer(dossier: Path, depuis: Path, fichiers: list[str] | None = None,
             sortie: Callable[[str], None] = print) -> int:
    """Import, sans aucune requête, des réponses que le mainteneur a enregistrées lui-même dans son navigateur
    (fichiers nommés comme au manifeste dans ``depuis``). Une page anti-robot, un HTML ou une racine inattendue
    est refusé. Renvoie le code de sortie (0, ou 2 si un fichier est refusé ou si aucun n'est trouvé)."""
    chemin = dossier / MANIFESTE
    manifeste = json.loads(chemin.read_text(encoding="utf-8"))
    entrees = [e for e in manifeste["reponses"] if not fichiers or e["fichier"] in fichiers]
    inconnus = set(fichiers or ()) - {e["fichier"] for e in entrees}
    if inconnus:
        raise ValueError(f"fichier(s) absent(s) du manifeste : {', '.join(sorted(inconnus))}")
    if not depuis.is_dir():
        raise ValueError(f"{depuis} : dossier introuvable")
    for e in entrees:
        controler(e)
    code, importes = 0, 0
    for e in entrees:
        source = depuis / e["fichier"]
        if not source.is_file():
            sortie(f"ABSENT {e['fichier']} : non trouvé dans {depuis} ; laissé tel quel")
            continue
        contenu = source.read_bytes()
        texte = contenu[:4000].decode("utf-8", "replace").lower()
        probleme = ""
        if any(m in texte for m in MARQUES_ANTIROBOT) or "<html" in texte:
            probleme = "page HTML ou anti-robot, pas la réponse XML"
        else:
            try:
                racine = ET.fromstring(contenu).tag
                if racine != e.get("racine", racine):
                    probleme = f"racine <{racine}> au lieu de <{e['racine']}>"
            except ET.ParseError as exc:
                probleme = f"XML illisible ({exc})"
        if probleme:
            sortie(f"ECART  {e['fichier']} : {probleme} ; fichier laissé tel quel")
            code = 2
            continue
        (dossier / e["fichier"]).write_bytes(contenu)
        e.update(origine=MANUELLE, date=maintenant(), statut=200, type="enregistrement du navigateur (XML)",
                 octets=len(contenu), empreinte="sha256:" + hashlib.sha256(contenu).hexdigest(),
                 client="consultation manuelle du mainteneur dans son navigateur, fichier enregistré puis importé "
                        "par scripts/capturer_gallica.py --depuis (aucune requête automatisée)")
        e.pop("derniere_tentative", None)
        importes += 1
        sortie(f"OK     {e['fichier']} : {len(contenu)} octets (capture manuelle)")
    _conclure(chemin, manifeste, sortie)
    if not importes and not code:
        code = 2
    return code


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lister", action="store_true", help="affiche les URL du manifeste sans rien interroger")
    ap.add_argument("--fichier", action="append", help="ne rejouer que ce fichier (répétable)")
    ap.add_argument("--intervalle", type=float, default=INTERVALLE, help=f"secondes entre deux requêtes (>= {INTERVALLE_MIN})")
    ap.add_argument("--dossier", type=Path, default=DOSSIER)
    ap.add_argument("--depuis", type=Path, help="importe sans requête les réponses enregistrées à la main dans ce dossier")
    args = ap.parse_args(argv)
    if args.lister:
        for e in json.loads((args.dossier / MANIFESTE).read_text(encoding="utf-8"))["reponses"]:
            print(f"{e.get('origine', '?'):32} {e['fichier']}\n    {e['url']}")
        return 0
    try:
        if args.depuis:
            return importer(args.dossier, args.depuis, args.fichier)
        with httpx.Client(headers={"User-Agent": UA, "Accept": "application/xml, text/xml;q=0.9, */*;q=0.1"},
                          timeout=DELAI, follow_redirects=False) as client:
            return capturer(args.dossier, client.get, args.fichier, args.intervalle)
    except ValueError as exc:
        print(f"erreur : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
