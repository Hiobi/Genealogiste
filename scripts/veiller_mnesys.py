"""Veille des formulaires des services Mnesys hors AD59 (#392) : étape réseau explicite, hors `make test` et hors
outils MCP.

    make veille-mnesys                    # ou :
    uv --directory mcp run python ../scripts/veiller_mnesys.py [--services AD14,AD91] [--budget 20]
        [--sortie veille.json]
    uv --directory mcp run python ../scripts/veiller_mnesys.py --enregistrer-contrat --services AD91

Un passage émet au plus ``--budget`` requêtes (20 par défaut), une par formulaire déclaré dans le référentiel,
espacées, par le client HTTP du plugin (politique réseau, intervalle et plafond par hôte, configuration de
l'utilisateur) ; les formulaires jamais vérifiés ou vérifiés le plus anciennement passent d'abord (journal, source
``veille_mnesys``) : des passages successifs couvrent tous les services. Aucune recherche, aucune image, aucun nom
de personne. ``--enregistrer-contrat`` relit les formulaires des services demandés (sans budget : une requête par
formulaire) et réécrit ``referentiels/mnesys_formulaires.json`` : à lancer après avoir vérifié une dérive.

Code de sortie : 0 si rien n'est à signaler, 1 s'il y a une dérive, un formulaire non vérifié ou un échec de
relevé. Détail : docs/veille-ad59.md, section « Services Mnesys ».
"""

from __future__ import annotations

import argparse
import json

from genealogiste_mcp import server
from genealogiste_mcp.sources import veille_mnesys


def main(argv: list[str] | None = None, app=None) -> int:
    """``app`` : application déjà construite (tests) ; par défaut celle de la configuration de l'utilisateur."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--services", default="", help="codes séparés par des virgules (défaut : tous)")
    parser.add_argument("--budget", type=int, default=veille_mnesys.BUDGET, help="requêtes au plus par passage")
    parser.add_argument("--enregistrer-contrat", action="store_true",
                        help="relire les formulaires et réécrire le contrat (étape du mainteneur)")
    parser.add_argument("--sortie", help="fichier JSON du résultat complet")
    args = parser.parse_args(argv)
    services = [c.strip().upper() for c in args.services.split(",") if c.strip()] or None
    fournie = app is not None
    app = app or server.App()
    try:
        if args.enregistrer_contrat:
            resultat = veille_mnesys.releve_contrat(app.sctx, services)
            veille_mnesys.ecrire_contrat(resultat["contrat"])
        else:
            resultat = veille_mnesys.sonder(app.sctx, services, args.budget)
    finally:
        if not fournie:
            app.http.client.close()
    if args.sortie:
        with open(args.sortie, "w", encoding="utf-8") as f:
            json.dump(resultat, f, ensure_ascii=False, indent=1)
    if args.enregistrer_contrat:
        print(f"contrat réécrit ({veille_mnesys.PATH.name}) : {resultat['requetes']} requête(s) ; "
              f"{len(resultat['echecs'])} échec(s).")
        for e in resultat["echecs"]:
            print("ÉCHEC : " + json.dumps(e, ensure_ascii=False))
        return int(bool(resultat["echecs"]))
    print(f"formulaires : {resultat['resume']}")
    for f in resultat["formulaires"]:
        if f["etat"] not in ("conforme", "reporte"):
            print("  " + json.dumps(f, ensure_ascii=False))
    if resultat.get("remede"):
        print("REMÈDE : " + resultat["remede"])
    return int(resultat["etat"] != "conforme")


if __name__ == "__main__":
    raise SystemExit(main())
