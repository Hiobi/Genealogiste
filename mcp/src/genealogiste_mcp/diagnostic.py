"""Diagnostic d'exploitation (#147) : contrôles « contrôle, état, détail, remède », sans aucun secret.

Utilisable même quand l'application ne s'initialise pas (configuration invalide) : les contrôles qui en
dépendent sont alors sautés et la cause est rapportée."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from importlib import metadata
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import erreurs, menage, vivants_reglages
from .courrier import smtp as smtp_courrier

GO = 1024**3
GUIDE = "https://github.com/Hiobi/Genealogiste/wiki/Serveur"  # installation et exploitation sur un serveur
ESPACE_MIN = 1 * GO
# Points d'entrée publics des sources interrogées par le plugin (une requête GET chacun).
SOURCES = {
    "matchid": "https://deces.matchid.io/deces/api/v1/version",
    "wikitree": "https://api.wikitree.com/api.php",
    "gallica": "https://gallica.bnf.fr/services/engine/search/sru?operation=explain",
    "wikidata": "https://query.wikidata.org/",
    "geo": "https://geo.api.gouv.fr/departements/59",
    "ad59": "https://archivesdepartementales.lenord.fr/",
}


def version_serveur() -> str:
    try:
        return metadata.version("genealogiste-mcp")
    except metadata.PackageNotFoundError:
        return "inconnue"


def ecart_version() -> str:
    """Avertissement si le serveur en cours n'a pas la version du plugin installé sur disque, sinon ''."""
    vs, (vp, chemin) = version_serveur(), version_plugin()
    if vp and vp != vs:
        return (f"Serveur MCP en version {vs}, plugin sur disque en {vp} ({chemin}) : reconnecter le serveur MCP "
                "(/mcp dans Claude Code, ou nouvelle session) pour charger la version installée.")
    return ""


def version_plugin() -> tuple[str, str]:
    """Version du plugin sur disque (CLAUDE_PLUGIN_ROOT, sinon le dépôt contenant ce paquet)."""
    racines = [os.environ.get("CLAUDE_PLUGIN_ROOT", ""), str(Path(__file__).resolve().parents[3])]
    for racine in filter(None, racines):
        for rel in (".claude-plugin/plugin.json", "plugin.json"):
            p = Path(racine) / rel
            try:
                return json.loads(p.read_text(encoding="utf-8")).get("version", ""), str(p)
            except (OSError, ValueError):
                continue
    return "", ""


def _url_sans_identifiants(url: str) -> str:
    if not url:
        return ""
    s = urlsplit(url)
    return urlunsplit((s.scheme, s.hostname + (f":{s.port}" if s.port else "") if s.hostname else "",
                       s.path, "", ""))


def _ctl(controle: str, etat: str, detail: str = "", remede: str = "", **extra) -> dict:
    out = {"controle": controle, "etat": etat, "detail": detail}
    if remede:
        out["remede"] = remede
    out.update(extra)
    return out


def _version_outil(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        return (r.stdout or r.stderr).strip().splitlines()[0] if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def _taille_dossier(d: Path) -> int:
    total = 0
    if d.is_dir():
        for p in d.rglob("*"):
            try:
                if p.is_file() and not p.is_symlink():
                    total += p.stat().st_size
            except OSError:
                continue
    return total


def _inscriptible(d: Path) -> bool:
    d = Path(d)
    while not d.exists() and d != d.parent:
        d = d.parent
    return os.access(d, os.W_OK | os.X_OK)


ETATS_CONTACT = {"configure": "configuré", "rejete": "rejeté", "ignore": "ignoré"}
REMEDE_CONTACT = {
    "rejete": "Corriger GENEALOGISTE_CONTACT (adresse ou URL, 200 caractères ASCII au plus, sans parenthèse, "
              "point-virgule, barre oblique inverse ni retour à la ligne).",
    "ignore": "Retirer GENEALOGISTE_USER_AGENT pour que le contact soit ajouté au User-Agent par défaut, ou "
              "inclure le contact dans GENEALOGISTE_USER_AGENT.",
}


def _controle_vivants_reglages(config) -> dict:
    """Recherche de personnes vivantes (lot 1) : `ok` fermée ; `attention` dès qu'un réglage est ouvert, avec les
    mises en garde et, si un dépôt distant est configuré, le rappel que le journal y est poussé."""
    reglages = vivants_reglages.etat(config)
    detail = " ".join(vivants_reglages.lignes(config))
    if not reglages["mises_en_garde"]:
        return _ctl("vivants_reglages", "ok", detail, reglages=reglages)
    return _ctl("vivants_reglages", "attention", detail,
                "Rien à corriger si l'ouverture est voulue. Pour refermer : GENEALOGISTE_VIVANTS_RECHERCHE=non et "
                "GENEALOGISTE_VIVANTS_CONTACT=non, puis redémarrer le serveur MCP.", reglages=reglages)


def controles_locaux(a, probleme: dict | None, config) -> list[dict]:
    out = []
    vs, (vp, chemin) = version_serveur(), version_plugin()
    if vp and vp != vs:
        out.append(_ctl("version", "attention", f"serveur {vs}, plugin sur disque {vp} ({chemin})",
                        "Le serveur en cours est d'une autre version que le plugin installé : redémarrer le "
                        "serveur MCP (/mcp dans Claude Code) ou mettre à jour le plugin.", serveur=vs, plugin=vp))
    else:
        out.append(_ctl("version", "ok", f"serveur {vs}" + (f", plugin {vp}" if vp else ""), serveur=vs))
    if probleme:
        out.append(_ctl("configuration", "erreur", probleme["erreur"], probleme["remede"],
                        cause=probleme["cause"]))
    elif config is not None:
        valeurs = {
            "backend": config.backend, "repertoire_donnees": str(config.data_dir),
            "cache": str(config.cache_path), "medias": str(config.media_dir), "hors_ligne": config.offline,
            "gramps_url": _url_sans_identifiants(config.gramps_url),
            "gramps_password": "défini" if config.gramps_password else "absent",
            "gramps_notes_auto": getattr(config, "gramps_notes_auto", "true"),
            "gramps_notes_liens": getattr(config, "gramps_notes_liens", False),
            "gramps_taches": getattr(config, "gramps_taches", False),
            "gramps_prive_vivants": getattr(config, "gramps_prive_vivants", "off"),
            "matchid_token": "défini" if config.matchid_token else "absent",
            "arch_be_user": "défini" if getattr(config, "arch_be_user", "") else "absent",
            "arch_be_password": "défini" if getattr(config, "arch_be_password", "") else "absent",
            "wikitree_app_id": "défini" if config.wikitree_app_id else "absent",
            "mcp_token": "défini" if os.environ.get("MCP_TOKEN") else "absent",
            # Courrier SMTP (#470) : présence seulement ; aucune valeur, pas même l'hôte ou le compte.
            "smtp": {v.removeprefix(smtp_courrier.PREFIXE).lower(): e for v, e in smtp_courrier.presence().items()},
            # Contact du User-Agent (#211, lot D) : donnée personnelle, jamais affichée en clair.
            "contact_user_agent": ETATS_CONTACT.get(getattr(config, "etat_contact", "absent"), "absent"),
        }
        details, remedes = [], []
        if retirees := getattr(config, "variables_retirees", []):
            details.append(f"variable(s) retirée(s) ignorée(s) : {', '.join(retirees)}")
            remedes.append("Les retirer de l'environnement ou du .env : le budget d'enquête ne limite plus la durée "
                           "ni le coût estimé ; plafonner le coût réel côté client (--max-budget-usd).")
        etat_contact = getattr(config, "etat_contact", "absent")
        if etat_contact in ("rejete", "ignore"):
            details.append(f"GENEALOGISTE_CONTACT ignoré : {config.contact_motif}")
            remedes.append(REMEDE_CONTACT[etat_contact])
        out.append(_ctl("configuration", "attention", f"backend {config.backend} ; " + " ; ".join(details),
                        " ".join(remedes), valeurs=valeurs) if details
                   else _ctl("configuration", "ok", f"backend {config.backend}", valeurs=valeurs))
    if a is not None and (motif := getattr(getattr(a, "notes", None), "motif", "")):
        out.append(_ctl("notes_distantes", "erreur", motif,
                        "Compléter les réglages nommés dans le .env puis redémarrer le serveur MCP, ou revenir à "
                        "GENEALOGISTE_NOTES_BACKEND=local."))
    git = _version_outil(["git", "--version"])
    out.append(_ctl("git", "ok", git) if git else _ctl(
        "git", "erreur", "git introuvable", "Installer git (ex. sudo apt install git) dans le PATH du serveur."))
    uv = _version_outil(["uv", "--version"])
    out.append(_ctl("uv", "ok", uv) if uv else _ctl(
        "uv", "attention", "uv introuvable dans le PATH du serveur",
        "Installer uv (https://docs.astral.sh/uv/) : le plugin le lance pour démarrer le serveur."))
    if config is None:
        return out
    dossiers = {"donnees": config.data_dir, "cache": Path(config.cache_path).parent, "medias": config.media_dir,
                "cache_images": config.cache_images_dir}
    refuses = [f"{n} ({d})" for n, d in dossiers.items() if not _inscriptible(d)]
    out.append(_ctl("droits", "erreur", "non inscriptibles : " + ", ".join(refuses),
                    "Donner l'écriture à l'utilisateur du serveur ou changer GENEALOGISTE_DATA_DIR / "
                    "GENEALOGISTE_CACHE / *_DIR.") if refuses else _ctl("droits", "ok", "répertoires inscriptibles"))
    try:
        libre = shutil.disk_usage(next(d for d in (config.data_dir, *config.data_dir.parents) if d.exists())).free
        out.append(_ctl("espace_disque", "ok", f"{libre / GO:.1f} Go libres") if libre >= ESPACE_MIN else _ctl(
            "espace_disque", "attention", f"{libre / GO:.2f} Go libres",
            "Libérer de l'espace ou abaisser GENEALOGISTE_CACHE_IMAGES_MAX_MO puis cache_purger()."))
    except (OSError, StopIteration):
        out.append(_ctl("espace_disque", "attention", "inconnu", "Vérifier le disque du répertoire de données."))
    sqlite_mo = (a.cache.taille() if a else 0) / menage.MO
    images_mo = _taille_dossier(config.cache_images_dir) / menage.MO
    trop = [n for n, v, cap in (("cache", sqlite_mo, config.cache_max_mo),
                                 ("cache-images", images_mo, config.cache_images_max_mo)) if cap and v > cap]
    out.append(_ctl("caches", "attention" if trop else "ok",
                    f"réponses {sqlite_mo:.1f} Mo / {config.cache_max_mo:g} ; images {images_mo:.1f} Mo / "
                    f"{config.cache_images_max_mo:g}", "cache_purger() applique les plafonds." if trop else ""))
    from . import pdf_markdown as pdf_md
    langues = pdf_md._tesseract_langues(config.tesseract)
    if langues is None:
        out.append(_ctl("ocr", "attention", "Tesseract absent : PDF scannés lus en image (plus de tokens)",
                        pdf_md.commande_installation(["fra"]).get("commande") or "voir docs/pieces.md"))
    else:
        manquantes = [x for x in ("fra", "lat") if x not in langues]
        out.append(_ctl("ocr", "attention" if manquantes else "ok",
                        "langues fra/lat présentes" if not manquantes else f"langues absentes : {', '.join(manquantes)}",
                        (pdf_md.commande_installation(manquantes).get("commande") or "") if manquantes else ""))
    from . import exploitation
    recentes = exploitation.dernieres_erreurs(config)
    out.append(_ctl("journal_exploitation", "attention" if recentes else "ok",
                    f"{exploitation.chemin_journal(config)} ({config.log_niveau}) ; "
                    f"{len(recentes)} erreur(s) récente(s)",
                    "Lire les dernières erreurs ci-dessous (outil, cause) ; corriger puis relancer l'outil concerné."
                    if recentes else "", dernieres_erreurs=recentes))
    out.append(_controle_vivants_reglages(config))
    if probleme is None:
        out.append(_controle_services_contexte(config))
    out.append(_controle_referentiels_ad59())
    if a is not None:
        out.append(_controle_debit(a))
        out.append(_controle_politique(a))
        if config.backend != "gramps":  # mode gramps : arbre lu sur Gramps Web, dans les contrôles réseau
            out.append(_controle_medias_chemins(a, "medias_chemins"))
            out.append(_controle_marqueurs(a))
        from .tree.proposals import TTL_SECONDS
        expirees = a.tokens.expirees()  # lecture seule : le diagnostic ne modifie rien
        valides = [p for p in a.tokens._lire_tous() if p[1].get("jeton") not in expirees]
        out.append(_ctl("propositions", "attention" if expirees else "ok",
                        f"{len(valides)} en attente, {len(expirees)} expirée(s) (durée de vie "
                        f"{TTL_SECONDS // 60} min)",
                        "Les propositions expirées ne sont plus applicables : elles seront purgées au prochain "
                        "arbre_info ; reformuler celles à garder (arbre_proposer)." if expirees else ""))
    return out


def _controle_referentiels_ad59(aujourdhui=None) -> dict:
    """Ancienneté des référentiels AD59 embarqués (#380 : classeur 3 E, état de collection des recensements).
    Sans réseau ; la veille en ligne (formulaires, forum, classeur millésimé) est une étape explicite."""
    from .sources import veille_ad59

    refs = veille_ad59.anciennete(aujourdhui)
    anciens = [r for r in refs if r["a_renouveler"]]
    detail = " ; ".join(f"{r['referentiel']} relevé le {r['releve_le']}"
                        + (f" ({r['age_jours']} j)" if r["age_jours"] is not None else " (date illisible)")
                        for r in refs) + f" ; seuil {veille_ad59.SEUIL_JOURS} j"
    remede = ("Référentiel(s) AD59 relevé(s) depuis plus d'un an : mises en ligne et cotes peuvent avoir changé. "
              "Lancer la veille (make veille-ad59) puis renouveler : " + " ".join(r["remede"] for r in anciens)
              if anciens else "")
    return _ctl("referentiels_ad59", "attention" if anciens else "ok", detail, remede, referentiels=refs)


def _controle_services_contexte(config) -> dict:
    """Services de contexte historique (#285) : actifs, interrogeables, motifs, état des clés (« définie » ou
    « absente », jamais la valeur). Sans réseau."""
    from .contexte import services

    d = services.description(config)
    detail = (f"{len(d['interrogeables'])} interrogeable(s) sur {len(services.codes())} "
              f"({d['selection']}) ; clés : " + ", ".join(f"{v} {e}" for v, e in d["cles"].items()))
    remedes = []
    requises = [c for c, m in d["non_interrogeables"].items() if "clé d'API requise absente" in m]
    if requises:
        remedes.append(f"Service(s) activé(s) sans leur clé requise ({', '.join(requises)}) : aucune requête n'est "
                       "émise ; définir la clé dans <données>/.env ou les retirer de GENEALOGISTE_CONTEXTE_SERVICES.")
    if d["cles_sans_activation"]:
        remedes.append(f"Clé définie pour un service non activé ({', '.join(d['cles_sans_activation'])}) : "
                       "l'ajouter à GENEALOGISTE_CONTEXTE_SERVICES (ex. « defaut,EUROPEANA »).")
    return _ctl("services_contexte", "attention" if remedes else "ok", detail, " ".join(remedes), **d)


def _controle_debit(a) -> dict:
    """Hôtes ralentis pour la journée après 429/502/503/504 (#211), partagés par tous les serveurs du cache."""
    jour = a.http.jour().isoformat()
    try:
        lents = a.cache.ralentissements(jour)
    except Exception as exc:  # noqa: BLE001
        return _ctl("debit", "attention", f"ralentissements illisibles : {exc}")
    details = {h: {**r, "intervalle": a.http.intervalle(h)} for h, r in lents.items()}
    if not details:
        return _ctl("debit", "ok", "aucun hôte ralenti aujourd'hui", ralentissements={})
    resume = ", ".join(f"{h} ({d['intervalle']:g} s, {d['incidents']} incident(s), dernier HTTP "
                       f"{d['dernier_statut']})" for h, d in details.items())
    return _ctl("debit", "attention", f"hôte(s) ralenti(s) jusqu'à minuit : {resume}",
                "Le service a signalé une surcharge (429/5xx) : le rythme est réduit pour la journée. "
                "cache_purger('ralentissement') rétablit le rythme normal si la cause est levée.",
                ralentissements=details)


def _controle_politique(a) -> dict:
    """Politique d'accès effective par service (#211) : intervalle, plafond/jour, concurrence, référence et
    provenance de chaque valeur (sourcée / historique / référentiel / environnement / défaut)."""
    pol = a.http.politique
    services = pol.table()
    try:
        consomme = a.cache.compteurs_jour(a.http.jour().isoformat())
    except Exception:  # noqa: BLE001
        consomme = {}
    for s in services:
        s["consomme_aujourd_hui"] = consomme.get(s["hote"], 0)
    resume = ", ".join(f"{s['hote']} ({s['intervalle']:g} s, {s['plafond_jour'] or 'sans'} plafond/j)"
                       for s in services)
    return _ctl("politique_acces", "ok", resume, services=services, defauts=pol.defauts(),
                consomme_aujourd_hui=consomme)


def controles_reseau(a, vivants: bool = False) -> list[dict]:
    from .http import HttpClient, SourceError

    client = HttpClient(a.cache, a.config.user_agent, timeout=8.0, politique=a.http.politique,
                        offline=False, policy=a.http.policy,
                        max_retries=1, duree_max=15.0, echec_ttl=0, coupe_circuit_ttl=a.config.coupe_circuit,
                        sleeper=a.http.sleep, jour=a.http.jour, ralentissement_max=a.http.ralentissement_max)
    out = []
    try:
        for nom, url in SOURCES.items():
            debut = time.monotonic()
            try:
                client.get(url, parse="text", use_cache=False, ttl=0, source="diagnostic")
                ctl = _ctl(f"source:{nom}", "ok", f"{urlsplit(url).hostname} joignable", verdict="joignable")
            except SourceError as exc:
                if exc.bloque_antirobot or exc.coupe_circuit:
                    ctl = _ctl(f"source:{nom}", "attention", str(exc),
                               "Protection anti-robot sur cette adresse : consultation par l'utilisateur depuis son poste ; "
                               "aucun contournement n'est tenté.", verdict="protection")
                elif exc.status and exc.status < 500 and exc.status not in (401, 403):
                    ctl = _ctl(f"source:{nom}", "ok", f"{urlsplit(url).hostname} répond (HTTP {exc.status})",
                               verdict="joignable")
                else:
                    ctl = _ctl(f"source:{nom}", "attention", str(exc),
                               "Service indisponible ou réseau sortant bloqué : réessayer plus tard, vérifier le "
                               "pare-feu / proxy du serveur.", verdict="injoignable")
            ctl["duree_ms"] = round((time.monotonic() - debut) * 1000)
            out.append(ctl)
    finally:
        client.client.close()
    a.journal.add(source="diagnostic", operation="joignabilite", parametres={"sources": list(SOURCES)},
                  statut="positif" if all(c["verdict"] == "joignable" for c in out) else "negatif",
                  nb_resultats=len(out), resume="; ".join(f"{c['controle']}={c['verdict']}" for c in out),
                  references=list(SOURCES.values()))
    if a.config.gramps_url:
        out += controles_gramps(a, vivants)
    return out


def _controle_gramps(a) -> dict:
    try:
        a.gramps().search("diagnostic", 1)
        return _ctl("gramps_web", "ok", f"{_url_sans_identifiants(a.config.gramps_url)} joignable")
    except Exception as exc:  # noqa: BLE001
        d = erreurs.decrire(exc)
        return _ctl("gramps_web", "erreur" if a.config.backend == "gramps" else "attention", d["erreur"], d["remede"])


def controles_gramps(a, vivants: bool = False) -> list[dict]:
    """Joignabilité, puis version de l'API, rôle du compte et réglages lisibles sans droit Admin (#265).

    Chaque contrôle échoue seul : un `/api/metadata/` ou `/api/users/-/` en panne donne un contrôle `attention` avec
    le motif, sans empêcher les autres. Ni identifiant, ni jeton, ni nom de personne dans la sortie."""
    out = [_controle_gramps(a)]
    gramps_actif = a.config.backend == "gramps"
    meta, injoignable = None, False
    try:
        meta = a.gramps().request("GET", "/metadata/")
        if meta.status_code >= 400:
            raise RuntimeError(f"HTTP {meta.status_code}")
        meta = meta.json()
        if not isinstance(meta, dict):
            raise ValueError("réponse inattendue")
    except Exception as exc:  # noqa: BLE001
        meta, injoignable = None, "injoignable" in str(exc)
        out.append(_ctl("gramps_version", "attention", f"version de l'API illisible : {_motif(exc)}",
                        "Gramps Web ne renseigne pas /api/metadata/ : vérifier que le compte peut se connecter "
                        "(GENEALOGISTE_GRAMPS_USER / _PASSWORD) puis relancer le diagnostic."))
        out.append(_ctl("gramps_reglages", "attention", f"réglages illisibles : {_motif(exc)}",
                        "Relancer le diagnostic une fois /api/metadata/ rétabli."))
    if meta is not None:
        out.append(_controle_version_gramps(meta, gramps_actif))
    if injoignable:  # inutile de rejouer trois essais et leurs attentes pour chaque contrôle
        out.append(_ctl("gramps_role", "attention", "rôle non vérifié : Gramps Web injoignable",
                        "Rétablir l'accès à Gramps Web puis relancer le diagnostic."))
    else:
        out.append(_controle_role_gramps(a, gramps_actif))
    if meta is not None:
        reglages = _controle_reglages_gramps(a, meta)
        out.append(reglages)
        out.append(_controle_chercheur(a, meta))
        if not injoignable:
            out.append(_controle_personne_reference(a, meta, gramps_actif))
            # vivants (#264) : comptes et gramps_id seulement ; contrôle explicite (vivants=True), sinon une ligne
            from . import diagnostic_vivants
            inscription = (reglages.get("valeurs") or {}).get("inscription_libre")
            out += (diagnostic_vivants.controles(a, inscription) if vivants
                    else diagnostic_vivants.non_lance(a, inscription))
    if gramps_actif and not injoignable:
        out.append(_controle_medias_chemins(a, "gramps_medias_chemins"))
        out.append(_controle_marqueurs(a, lire=vivants))
    return out


def _controle_marqueurs(a, lire: bool = True) -> dict:
    """#311 : marqueurs à valeur unique en double (Genealogiste-Vivant contradictoires, Genealogiste-UID…) et, en mode
    gramps, fiches de preuve restées sur une autre personne après une fusion native. Identifiants seulement (I…, F…),
    aucun nom ; lecture seule. Mode gramps : lecture complète de l'arbre, donc lancé seulement avec
    ``diagnostic(vivants=true)`` (comme le contrôle des vivants) ; sinon une ligne « non lancé »."""
    from . import coherence
    if not lire:
        return _ctl("marqueurs", "ok", "contrôle des marqueurs en double non lancé (diagnostic(vivants=true) le lance : "
                    "lecture complète de l'arbre ; arbre_coherence le fait aussi)", lance=False)
    try:
        alertes = coherence.marqueurs_en_double(a.tree())
        orphelines = []
        if a.config.backend == "gramps":
            from .gramps.mapping import notes_preuve_orphelines
            orphelines = notes_preuve_orphelines(a.backend.snapshot(fresh=False))
    except Exception as exc:  # noqa: BLE001
        return _ctl("marqueurs", "attention", f"arbre illisible : {_motif(exc)}", "Relancer après correction.")
    if not alertes and not orphelines:
        return _ctl("marqueurs", "ok", "aucun marqueur en double")
    vivants = sorted({x["personne"] for x in alertes if x["code"] == "vivant_contradictoire"})
    objets = sorted({x["personne"] or x.get("famille", "") for x in alertes})
    details = []
    if vivants:
        details.append(f"Genealogiste-Vivant contradictoire : {', '.join(vivants)} (lu vivant si l'une des valeurs "
                       "est Y)")
    if objets:
        details.append(f"{len(alertes)} marqueur(s) en double : {', '.join(objets[:20])}"
                       + (" …" if len(objets) > 20 else ""))
    if orphelines:
        details.append(f"fiche(s) de preuve sur une autre personne : {', '.join(x['personne'] for x in orphelines)}")
    return _ctl("marqueurs", "attention", " ; ".join(details),
                "arbre_coherence pour le détail ; correction par arbre_proposer (marquer_vivant, "
                "dedoublonner_marqueurs ; gramps_recalculer_notes pour les fiches de preuve), puis accord explicite. "
                "Rien n'est corrigé automatiquement.",
                personnes_vivant_contradictoire=vivants, objets=objets,
                fiches_orphelines=[x["personne"] for x in orphelines])


_CAUSES_MEDIAS = {"introuvables": "fichier introuvable",
                  "ambigus": "chemin ambigu (fichiers différents sous plusieurs racines)",
                  "hors_racines": "hors des racines autorisées",
                  "nom_serveur": "nom attribué par Gramps Web, sans fichier ici"}
_REMEDE_MEDIAS = (
    "Retrouver le fichier sous le vault (ou GENEALOGISTE_MEDIA_DIR) puis gramps_relocaliser_medias(ancien_prefixe, "
    "nouveau_prefixe) pour réécrire le chemin ; un doublon différent sous deux racines se supprime ; un média "
    "créé par l'interface de Gramps Web n'a pas de fichier local (docs/gramps.md, « Chemin de base des médias »).")


def _controle_medias_chemins(a, nom: str) -> dict:
    """Chemins de médias qui ne se résolvent pas dans le vault ni les racines autorisées (#280), par la règle commune.

    Comptes par cause et identifiants (`gramps_id`) en échantillon : ni titre, ni nom de personne, ni chemin. Au plus
    `LIMITE_MEDIAS` médias examinés ; aucune sortie des racines, aucun contenu de fichier lu hors le contrôle
    d'ambiguïté. Un arbre illisible donne `attention`, sans faire échouer le diagnostic."""
    from .chemins import CAUSES_MEDIAS, bilan_chemins_medias

    try:
        if a.config.backend == "gramps":  # lecture ciblée des seuls médias : l'arbre entier n'est pas chargé
            from .gramps.mapping import A_FICHIER, _attr_value
            medias = a.gramps().list("Media", keys="gramps_id,path,attribute_list")
            entrees = sorted((m.get("gramps_id") or "?", _attr_value(m, A_FICHIER) or m.get("path") or "")
                             for m in medias)
        else:
            entrees = [(i, m.fichier) for i, m in sorted(a.tree().medias.items())]
        b = bilan_chemins_medias(entrees, a.config.media_racines, a.config.pieces_root)
    except Exception as exc:  # noqa: BLE001
        return _ctl(nom, "attention", f"chemins des médias non vérifiés : {_motif(exc)}",
                    "Relancer le diagnostic une fois l'arbre lisible.")
    if not b["total"]:
        return _ctl(nom, "ok", "aucun média dans l'arbre", bilan=b)
    mauvais = {c: b[c] for c in (*CAUSES_MEDIAS, "nom_serveur") if b[c]}
    detail = (f"{b['resolus']} chemin(s) résolu(s) sur {b['total']} média(s) ; {b['desktop_direct']} retrouvé(s) "
              "directement par un Gramps Desktop dont le chemin de base est la racine du vault")
    if b["non_verifies"]:
        detail += f" ; {b['non_verifies']} non vérifié(s) (plafond de {b['examines']} examinés)"
    if not mauvais:
        return _ctl(nom, "ok", detail, bilan=b)
    detail += " ; non résolus : " + ", ".join(f"{n} {_CAUSES_MEDIAS[c]}" for c, n in mauvais.items())
    return _ctl(nom, "attention", detail, _REMEDE_MEDIAS, bilan=b)


def _motif(exc: BaseException) -> str:
    return (str(exc) or type(exc).__name__)[:200]


def _controle_version_gramps(meta: dict, gramps_actif: bool) -> dict:
    from .gramps import compatibilite as cp

    api = str((meta.get("gramps_webapi") or {}).get("version") or "")
    gramps = str((meta.get("gramps") or {}).get("version") or "")
    plage = f"{cp.texte_version(cp.API_TESTEE_MIN)} à {cp.texte_version(cp.API_TESTEE_MAX)}"
    verdict = cp.verdict_api(api)
    v = cp.version_api(api)
    conditionnelles = {n: m for n, m in cp.FONCTIONS_API.items() if m > cp.API_TESTEE_MIN}
    dispo = sorted(n for n, m in conditionnelles.items() if v and v >= m)
    absentes = sorted((n for n, m in conditionnelles.items() if v and v < m), key=lambda n: conditionnelles[n])
    fonctions = {n: bool(v and v >= m) for n, m in conditionnelles.items()} if v else {}
    detail = f"API {api or 'inconnue'}, Gramps {gramps or 'inconnu'} ; plage testée {plage}"
    if v:
        detail += f" ; fonctions optionnelles disponibles : {', '.join(dispo) or 'aucune'}"
        if absentes:
            detail += f" ; absentes (API plus ancienne) : {', '.join(absentes)}"
    extra = {"api": api, "gramps": gramps, "verdict": verdict, "plage_testee": plage, "fonctions": fonctions}
    if verdict == "testee":
        return _ctl("gramps_version", "ok", detail, **extra)
    if verdict == "trop_ancienne":
        return _ctl("gramps_version", "erreur" if gramps_actif else "attention", detail,
                    f"API {api} sous la plage testée : le paramètre « message » des transactions est refusé (HTTP 422), "
                    f"aucune écriture n'est possible. Mettre à jour Gramps Web (API {cp.texte_version(cp.API_TESTEE_MIN)} "
                    "au moins ; docs/gramps-web.md, « Compatibilité des versions »).", **extra)
    if verdict == "plus_recente":
        return _ctl("gramps_version", "attention", detail,
                    f"API {api} plus récente que la plage testée ({plage}) : lectures et écritures probablement "
                    "compatibles, non vérifiées. Contrôler le diff d'une première proposition avant de l'appliquer ; "
                    "signaler tout écart.", **extra)
    return _ctl("gramps_version", "attention", detail,
                "Version de l'API non reconnue dans /api/metadata/ : compatibilité non vérifiable ; "
                "docs/gramps-web.md, « Compatibilité des versions ».", **extra)


def _controle_role_gramps(a, gramps_actif: bool) -> dict:
    from .gramps.client import ROLE_ECRITURE, nom_role

    try:
        role = a.gramps().role()
    except Exception as exc:  # noqa: BLE001
        return _ctl("gramps_role", "attention", f"rôle du compte illisible : {_motif(exc)}",
                    "Vérifier que le compte peut se connecter puis relancer le diagnostic ; le rôle requis pour "
                    "écrire est Editor.")
    if role is None:
        return _ctl("gramps_role", "attention", "rôle du compte non renseigné par le serveur",
                    "Rôle non vérifiable : s'assurer que le compte dédié est Editor (docs/gramps-web.md).")
    nom = nom_role(role)
    if role < ROLE_ECRITURE:
        return _ctl("gramps_role", "erreur" if gramps_actif else "attention",
                    f"rôle {nom} ({role}) : lecture seule pour Genealogiste, aucune écriture possible",
                    "Donner au compte dédié le rôle Editor dans Gramps Web (Paramètres, Administration, Gérer les "
                    "utilisateurs), puis relancer le diagnostic.", role=role, role_nom=nom, ecriture=False)
    if role > ROLE_ECRITURE:
        return _ctl("gramps_role", "attention",
                    f"rôle {nom} ({role}) : l'écriture est possible, mais le rôle dépasse le besoin",
                    "Déconseillé : préférer un compte Editor (un compte Owner ou Admin gère aussi les utilisateurs, "
                    "les sauvegardes et les réglages ; la fuite des identifiants serait plus grave).",
                    role=role, role_nom=nom, ecriture=True)
    return _ctl("gramps_role", "ok", f"rôle {nom} ({role}) : écriture possible, privilège minimal",
                role=role, role_nom=nom, ecriture=True)


def _controle_reglages_gramps(a, meta: dict) -> dict:
    """Réglages lisibles sans droit Admin (`/api/config/` leur est réservé : jamais appelé)."""
    from .gramps import compatibilite as cp

    serveur = meta.get("server") or {}
    file_taches = serveur.get("task_queue")
    multi = serveur.get("multi_tree")
    v = cp.version_api(str((meta.get("gramps_webapi") or {}).get("version") or ""))
    inscription: bool | None = None
    if v and v >= cp.FONCTIONS_API["inscription_libre"]:
        try:
            tree = a.gramps().tree_id if multi else ""
            r = a.gramps().request("GET", "/register/config/", params={"tree": tree} if tree else None)
            if r.status_code == 200 and isinstance((d := r.json()), dict) and isinstance(d.get("enabled"), bool):
                inscription = d["enabled"]
        except Exception:  # noqa: BLE001
            inscription = None
    if v is None or v < cp.FONCTIONS_API["inscription_libre"]:
        texte_inscription = "non vérifiable sur cette version (API < 3.26.0)"
    elif inscription is None:
        texte_inscription = "illisible"
    else:
        texte_inscription = "ouverte" if inscription else "fermée"
    def oui_non(b):
        return "inconnu" if b is None else "oui" if b else "non"
    detail = (f"file de tâches : {oui_non(file_taches)} ; multi-arbres : {oui_non(multi)} ; "
              f"inscription libre : {texte_inscription}")
    valeurs = {"file_de_taches": file_taches, "multi_arbres": multi, "inscription_libre": inscription}
    if inscription:
        return _ctl("gramps_reglages", "attention", detail,
                    "L'inscription libre est ouverte : toute personne atteignant l'instance peut demander un compte. "
                    "La fermer (REGISTRATION_DISABLED=True) si l'instance n'est pas publique.", valeurs=valeurs)
    note = "" if file_taches else (
        "Sans file de tâches, les grosses transactions s'exécutent dans la requête (délai plus long, pas d'échec).")
    return _ctl("gramps_reglages", "ok", detail + (f" ({note})" if note else ""), valeurs=valeurs)


_PROCEDURE_REFERENCE = (
    "Gramps Web n'offre aucun point d'API pour la modifier (docs/gramps-web.md, « Personne de référence »). "
    "Gramps Desktop : sélectionner la personne puis Édition > Définir la personne de référence ; ou exporter avec "
    "arbre_exporter (format gramps, la racine Sosa devient <people home>) et importer dans un arbre vide. Le réglage "
    "« Home person » de l'interface Gramps Web est propre à chaque navigateur et n'est pas lu ici.")
_ID_SIMPLE = re.compile(r"^[A-Za-z0-9_.\-]{1,60}$")


def _gramps_id_de(a, cls: str, **params) -> str | None:
    """`gramps_id` d'un objet par lecture ciblée (`keys=gramps_id`), jamais l'arbre entier ni un nom. `None` : absent."""
    chemin = f"/{cls}/{params.pop('handle')}" if "handle" in params else f"/{cls}/"
    r = a.gramps().request("GET", chemin, params={**params, "keys": "gramps_id"})
    if r.status_code == 404:
        return None
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}")
    d = r.json()
    if isinstance(d, list):  # serveur ignorant `gramps_id` : liste (légère) des identifiants
        wanted = params.get("gramps_id")
        return wanted if any(isinstance(o, dict) and o.get("gramps_id") == wanted for o in d) else None
    return d.get("gramps_id") if isinstance(d, dict) else None


def _controle_chercheur(a, meta: dict) -> dict:
    """Fiche du chercheur de la base Gramps (#282) : renseignée ou vide, JAMAIS son contenu (nom, adresse, courriel
    sont des données personnelles) ni le nombre ou le nom des champs. Indique si le compte peut la modifier (droit
    EditTree, rôle Owner). Informatif : une fiche vide n'est pas une anomalie."""
    from .gramps.reglages import chercheur_normalise, chercheur_renseigne

    renseignee = chercheur_renseigne(chercheur_normalise(meta.get("researcher")))
    try:
        perms = a.gramps().permissions()
        modifiable = None if perms is None else "EditTree" in perms
    except Exception:  # noqa: BLE001 — le contrôle reste informatif
        modifiable = None
    detail = "fiche du chercheur renseignée" if renseignee else (
        "fiche du chercheur vide (les exports privés n'ont pas de soumetteur SUBM ni de <researcher>)")
    if modifiable is False:
        detail += " ; modification par Genealogiste : rôle Owner requis (le compte est au-dessous)"
    return _ctl("gramps_chercheur", "ok", detail, renseigne=renseignee, modifiable=modifiable)


def _sans_zeros(gid: str) -> str:
    """`I0003` -> `I3` : Gramps complète par des zéros le numéro des identifiants importés (`id2user_format`)."""
    m = re.match(r"^(\D*)(\d+)$", gid)
    return f"{m[1]}{int(m[2])}" if m else gid


def _controle_personne_reference(a, meta: dict, gramps_actif: bool) -> dict:
    """Racine Sosa (`GENEALOGISTE_SOSA_RACINE`) et personne de référence de Gramps (`default_person`), #274.

    Seuls des `gramps_id` sont affichés (jamais un nom). Lectures ciblées ; aucune ne fait échouer le diagnostic."""
    racine = (a.config.sosa_racine or "").strip()
    handle = meta.get("default_person") or ""
    ref: str | None = None
    try:
        if isinstance(handle, str) and handle:
            ref = _gramps_id_de(a, "people", handle=handle)
            if ref is None:
                return _ctl("gramps_personne_reference", "attention",
                            "la personne de référence de Gramps n'existe plus dans l'arbre", _PROCEDURE_REFERENCE,
                            racine_sosa=racine or None, personne_reference=None)
        if not racine:
            detail = ("racine Sosa non définie (GENEALOGISTE_SOSA_RACINE) ; "
                      + (f"personne de référence de Gramps : {ref}" if ref else "Gramps n'a pas de personne de référence"))
            extra = {"suggestion": f"GENEALOGISTE_SOSA_RACINE={ref}"} if ref else {}
            return _ctl("gramps_personne_reference", "ok", detail, racine_sosa=None, personne_reference=ref, **extra)
        if ref == racine:
            return _ctl("gramps_personne_reference", "ok",
                        f"la racine Sosa et la personne de référence de Gramps sont la même personne ({racine})",
                        racine_sosa=racine, personne_reference=ref)
        existe = bool(_ID_SIMPLE.match(racine)) and _gramps_id_de(a, "people", gramps_id=racine) is not None
    except Exception as exc:  # noqa: BLE001
        return _ctl("gramps_personne_reference", "attention", f"personne de référence non vérifiée : {_motif(exc)}",
                    "Relancer le diagnostic une fois Gramps Web rétabli.", racine_sosa=racine or None)
    zeros = ref is not None and _sans_zeros(racine) == _sans_zeros(ref)  # I3 écrit I0003 par Gramps
    explication = ("Même numéro, écrit autrement : Gramps complète les identifiants numériques à l'import "
                   f"(I3 devient I0003, ou I00003 avec Gramps 6.1). Régler GENEALOGISTE_SOSA_RACINE={ref}, l'identifiant que porte Gramps. "
                   if zeros else "")
    if not existe:
        return _ctl("gramps_personne_reference", "erreur" if gramps_actif else "attention",
                    f"la racine Sosa {racine} est introuvable dans l'arbre Gramps",
                    explication + "Corriger GENEALOGISTE_SOSA_RACINE : les notes ne peuvent pas être numérotées "
                    "sans elle.", racine_sosa=racine, personne_reference=ref)
    if ref is None:
        return _ctl("gramps_personne_reference", "attention",
                    f"racine Sosa {racine} ; Gramps n'a pas de personne de référence (rapports et numéros Sosa "
                    "natifs sans point de départ)", _PROCEDURE_REFERENCE, racine_sosa=racine, personne_reference=None)
    remede = explication + _PROCEDURE_REFERENCE
    return _ctl("gramps_personne_reference", "attention",
                f"racine Sosa {racine} différente de la personne de référence de Gramps {ref} : les numéros Sosa "
                "des notes et ceux des rapports Gramps divergent", remede, racine_sosa=racine, personne_reference=ref)


def executer(app_ou_exc, probleme: dict | None, reseau: bool = True, vivants: bool = False) -> dict:
    a = app_ou_exc if not isinstance(app_ou_exc, BaseException) else None
    if a is None and isinstance(app_ou_exc, BaseException) and not probleme:
        probleme = erreurs.decrire(app_ou_exc)
    controles = controles_locaux(a, probleme, a.config if a else None)
    if reseau and a is not None and not a.config.offline:
        controles += controles_reseau(a, vivants)
    if a is not None:
        from . import simple_sync

        if simple_sync.configure():
            controle = simple_sync.controle(a.config, reseau=reseau)
            controles.append(controle)
            if controle["reseau_effectue"]:
                a.journal.add(source="simple_sync", operation="qualification_mcp", parametres={},
                              statut="positif" if controle.get("connexion") == "ok" else "negatif",
                              nb_resultats=sum(controle.get("outils", {}).values()),
                              resume="Qualification MCP sans lecture ni écriture de notes", references=[])
    etats = {c["etat"] for c in controles}
    etat = "erreur" if "erreur" in etats else "attention" if "attention" in etats else "ok"
    return {"etat": etat, "version": version_serveur(), "guide": GUIDE, "controles": controles,
            "a_corriger": [f"{c['controle']} : {c['remede']}" for c in controles if c["etat"] != "ok"]}
