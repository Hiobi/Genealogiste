"""Recette Codex sur un projet Compose privé, avec contrôle indépendant via l'API Gramps."""

import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx
from verifier_codex import ROOT, verifier

from genealogiste_mcp.gramps.client import GrampsClient
from genealogiste_mcp.gramps.mapping import GENDER


def scenario(appeler, client, api, password):
    def outil(*args, **kwargs):
        resultat = appeler(*args, **kwargs)
        assert password not in json.dumps(resultat), "Mot de passe exposé par le MCP"
        return resultat

    def etat():
        return client.load_all().objects

    def intact():
        assert etat() == avant

    def proposer(sexe):
        p = outil("arbre_proposer", {
            "operations": [{"op": "modifier_personne", "id": "I1", "sexe": sexe}],
            "titre": "Recette Codex", "justification": "Famille fictive"})
        assert p["jeton"] and p["diff"]
        return p

    def importer():
        p = outil("arbre_importer_gedcom", {"mode": "remplacer",
                  "chemin": str(ROOT / "mcp/tests/fixtures/famille.ged")})
        assert p["jeton"] and p["diff"]
        intact()
        return p

    info = outil("arbre_info")
    assert info["backend"] == "gramps" and info["personnes"] == 0
    avant = etat()
    p = importer()
    outil("arbre_appliquer", {"jeton": p["jeton"]}, action="decline", avant=intact)
    intact()
    outil("arbre_annuler_proposition", {"jeton": p["jeton"]})
    p = importer()
    accord = outil("arbre_appliquer", {"jeton": p["jeton"]}, avant=intact)
    assert "erreur" not in accord, accord
    avant = etat()
    assert len(avant["Person"]) == outil("arbre_info")["personnes"] == 8
    vivant = outil("matchid_recherche", {"personne": "I9", "nom": "MARTIN", "prenom": "Lucas"})
    assert "refus" in vivant and "vivant" in json.dumps(vivant).lower()
    personne = next(h for h, obj in avant["Person"].items() if obj["gramps_id"] == "I1")
    assert avant["Person"][personne]["gender"] == GENDER["M"]
    obsolete = proposer("U")
    concurrent = proposer("F")
    intact()
    accord = outil("arbre_appliquer", {"jeton": concurrent["jeton"]}, avant=intact)
    assert "erreur" not in accord, accord
    apres = etat()
    assert apres["Person"][personne]["gender"] == GENDER["F"]
    avant = apres
    conflit = outil("arbre_appliquer", {"jeton": obsolete["jeton"]}, avant=intact)
    assert "conflit" in conflit["erreur"].lower(), conflit
    # La comparaison complète inclut la valeur F acceptée pour I1.
    intact()
    return {"gramps_webapi": api, "resultat": "OK"}


def main():
    matrice = json.loads((ROOT / "compatibilite-gramps.json").read_text())
    image = next(row for row in matrice["gramps_web"] if row["role"] == "epinglee")
    projet = "genealogiste-codex-" + secrets.token_hex(8)
    env = {**os.environ, "GRAMPSWEB_IMAGE": image["image"], "GRAMPSWEB_TEST_PORT": "0"}

    def compose(*args, **kwargs):
        return subprocess.run(["docker", "compose", "-p", projet, "-f", str(ROOT / "docker-compose.test.yml"),
                               *args], env=env, check=True, text=True, **kwargs)

    try:
        compose("up", "-d", "--wait")
        adresse = compose("port", "grampsweb", "5000", capture_output=True).stdout.strip()
        host, port = adresse.rsplit(":", 1)
        assert host == "127.0.0.1" and int(port) > 0
        url = f"http://{adresse}"
        user, password = "sosa-codex", secrets.token_hex(24)
        try:
            compose("exec", "-T", "grampsweb", "python3", "-m", "gramps_webapi", "user", "add",
                    user, password, "--role", "3", capture_output=True)
        except subprocess.CalledProcessError:
            raise RuntimeError("Échec de la création du compte Editor jetable.") from None
        client = GrampsClient(url, user, password, transport=httpx.HTTPTransport(trust_env=False))
        # Le fournisseur de test et Gramps écoutent uniquement sur la boucle locale.
        bypass = ",".join(filter(None, (os.environ.get("NO_PROXY"), os.environ.get("no_proxy"),
                                        "127.0.0.1", "localhost", "::1")))
        os.environ.update(NO_PROXY=bypass, no_proxy=bypass)
        api = client.request("GET", "/metadata/").json()["gramps_webapi"]["version"]
        assert api == image["api"]
        with tempfile.TemporaryDirectory(prefix=projet) as dossier:
            verifier(Path(dossier), environnement_mcp={"GENEALOGISTE_BACKEND": "gramps",
                     "GENEALOGISTE_GRAMPS_URL": url, "GENEALOGISTE_GRAMPS_USER": user,
                     "GENEALOGISTE_GRAMPS_PASSWORD": password, "GENEALOGISTE_GRAMPS_TTL": "0",
                     "NO_PROXY": bypass, "no_proxy": bypass},
                     parcours=lambda outil: scenario(outil, client, api, password))
    finally:
        erreur = sys.exception()
        try:
            compose("down", "-v")
        except (OSError, subprocess.SubprocessError) as nettoyage:
            if erreur is None:
                raise
            erreur.add_note(f"Le nettoyage du projet {projet} a aussi échoué : {nettoyage}")


if __name__ == "__main__":
    main()
