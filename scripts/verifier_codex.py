"""Recette native Codex CLI 0.166 à 0.169 et 0.172.0 : fournisseur local, aucune clé API.

Lance le vrai app-server et le vrai MCP sur une famille fictive. Simule les réponses du client aux
approbations natives ; ne démontre pas qu'une personne a cliqué dans l'interface desktop.
Usage : UV_CACHE_DIR=/tmp/sosa-uv-cache python3 scripts/verifier_codex.py
"""

from __future__ import annotations

import json
import os
import re
import runpy
import secrets
import select
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from configurer_codex import ROOT, profil

# Conserver la plage historique et n'ajouter que la version récente réellement exécutée.
VERSION_MIN = (0, 166, 0)
VERSION_MAX = (0, 170, 0)  # exclue
VERSIONS_SUPPLEMENTAIRES = {(0, 172, 0)}
PLAGE = "codex-cli >= 0.166.0, < 0.170.0 ou 0.172.0"


def version_codex(texte: str) -> tuple[int, ...] | None:
    """`codex-cli 0.169.0` -> (0, 169, 0) ; None si le format n'est pas reconnu."""
    nom, _, numero = texte.strip().partition(" ")
    parties = numero.split(".")
    if nom != "codex-cli" or len(parties) != 3 or not all(p.isdigit() for p in parties):
        return None
    return tuple(int(p) for p in parties)


def version_acceptee(texte: str) -> bool:
    version = version_codex(texte)
    return version is not None and (VERSION_MIN <= version < VERSION_MAX or version in VERSIONS_SUPPLEMENTAIRES)


def verifier_catalogue(client, thread):
    """Compare les outils du serveur dans le fil natif au catalogue partagé avec Claude."""
    reponse = client.rpc("mcpServerStatus/list", {"threadId": thread, "serverName": "genealogiste"})
    assert [serveur["name"] for serveur in reponse["data"]] == ["genealogiste"], reponse
    serveur = reponse["data"][0]
    assert not serveur.get("toolsError"), serveur["toolsError"]
    decouverts = {outil["name"] for outil in serveur["tools"].values()}
    catalogue = runpy.run_path(str(ROOT / "mcp/src/genealogiste_mcp/outils.py"))["OUTILS"]
    assert decouverts == catalogue.keys(), {
        "absents": sorted(catalogue.keys() - decouverts),
        "inattendus": sorted(decouverts - catalogue.keys()),
    }
    return sorted(decouverts)


def diff_outil(value):
    """Retrouve le diff dans l'enveloppe Responses/MCP, pour le présenter dans le chat natif."""
    if isinstance(value, str):
        try:
            return diff_outil(json.loads(value))
        except ValueError:
            return None
    if isinstance(value, dict):
        if isinstance(value.get("diff"), str):
            return value["diff"]
        value = value.values()
    elif not isinstance(value, list):
        return None
    for item in value:
        if diff := diff_outil(item):
            return diff
    return None


class Fournisseur(ThreadingHTTPServer):
    """Une sortie outil imposée par le test, puis un message final ; aucun modèle distant."""

    appel: dict
    requetes: int
    observations: list[tuple[dict, str]] | None = None


class Reponse(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        fixture = self.server
        fixture.requetes += 1
        if fixture.requetes > 3:
            self.send_error(500, "Boucle inattendue")
            return
        item = fixture.appel
        output = next((i for i in body["input"] if i.get("type") == "function_call_output"
                       and i.get("call_id") == item["call_id"]), None)
        if output:
            diff = diff_outil(output.get("output"))
            text = "Diff à relire avant application :\n" + diff if diff else "Recette terminée."
            item = {"type": "message", "id": "msg_final", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": text}]}
        response_id = f"resp_{fixture.appel['call_id']}_{fixture.requetes}"
        if fixture.observations is not None:
            fixture.observations.append((body, response_id))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        events = [
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": {"id": response_id, "status": "completed",
             "output": [item], "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}}},
        ]
        for event in events:
            self.wfile.write(("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n").encode())
            self.wfile.flush()


class Client:
    def __init__(self, env, cwd, log):
        self.log = log
        cmd = ["codex", "app-server", "--stdio", "--strict-config"]
        self.process = subprocess.Popen(cmd, env=env,
                                        cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        self.buffer = b""
        self.numero = 0
        self.approbations = []

    def send(self, message):
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        self.process.stdin.flush()

    def receive(self, timeout=60):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.process.stdout], [], [], remaining)[0]:
                raise TimeoutError("Codex n'a pas répondu dans le délai")
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise RuntimeError("Arrêt inattendu de Codex : " + Path(self.log.name).read_text()[-3000:])
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        return json.loads(line)

    def rpc(self, method, params):
        self.numero += 1
        identifiant = self.numero
        self.send({"id": identifiant, "method": method, "params": params})
        while True:
            message = self.receive()
            if message.get("id") == identifiant:
                if "error" in message:
                    raise RuntimeError(str(message["error"]) + "\n" + Path(self.log.name).read_text()[-6000:])
                return message["result"]

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    def outil(self, provider, thread, name, arguments, action="accept", avant=None, entrees=None):
        """Le tool call vient du tour natif ; jamais de mcpServer/tool/call (RPC sans approbation)."""
        call = f"recette_{self.numero}"
        provider.appel = {"type": "function_call", "namespace": "mcp__genealogiste", "name": name,
                          "id": call, "call_id": call, "arguments": json.dumps(arguments), "status": "completed"}
        provider.requetes = 0
        provider.observations = [] if entrees is not None else None
        if entrees is None:
            entrees = [{"type": "text", "text": f"Recette {name}"}]
        self.rpc("turn/start", {"threadId": thread, "input": entrees})
        prompts = 0
        result = None
        presentation = []
        while True:
            message = self.receive()
            if message.get("method") == "mcpServer/elicitation/request":
                params = message["params"]
                assert params["_meta"]["codex_approval_kind"] == "mcp_tool_call", params
                assert params["_meta"]["tool_params"] == arguments, params
                assert f'"{name}"' in params["message"], params
                prompts += 1
                if avant:
                    avant()
                self.approbations.append({"outil": name, "decision": action})
                self.send({"id": message["id"], "result": {"action": action, "content": {} if action == "accept" else None}})
            elif "id" in message and "method" in message:
                raise AssertionError(f"Demande native inattendue : {message['method']}")
            elif message.get("method") == "item/completed":
                item = message["params"]["item"]
                if item["type"] == "agentMessage":
                    presentation.append(item["text"])
                if item["type"] == "mcpToolCall":
                    result = item
            elif message.get("method") == "turn/completed":
                assert message["params"]["turn"]["status"] == "completed", message
                assert prompts == 1, (name, prompts)
                assert result is not None, name
                if action != "accept":
                    assert result["error"], result
                    return result
                assert not result["error"], result
                content = result["result"]["content"]
                payload = json.loads(next(c["text"] for c in content if c["type"] == "text"))
                if payload.get("diff"):
                    assert payload["diff"] in "\n".join(presentation), "Diff absent des messages assistant"
                return payload


def verifier_isolation(client, provider, base, chercheur, skill, arbre):
    marqueur = "conclusion-fixture-" + secrets.token_hex(16)
    avant = arbre.read_bytes()
    personne = client.outil(provider, chercheur, "arbre_personne", {"id": "I1"},
                            entrees=[{"type": "text", "text": f"Conclusion fictive du chercheur : {marqueur}"}])
    assert personne["id"] == "I1"
    assert marqueur in json.dumps(provider.observations)
    assert arbre.read_bytes() == avant

    verificateur = client.rpc("thread/start", {"cwd": str(base), "ephemeral": True})["thread"]["id"]
    assert verificateur != chercheur
    fait = "I1 : naissance le 12 mars 1820 à Rochefort."
    selection = {"type": "skill", "name": skill["name"], "path": skill["path"]}
    personne = client.outil(provider, verificateur, "arbre_personne", {"id": "I1"},
                            entrees=[{"type": "text", "text": fait}, selection])
    # Contrôler le corps effectivement distribué, hors description de l'inventaire des skills.
    corps = Path(skill["path"]).read_text(encoding="utf-8").split("---", 2)[2].strip()
    assert corps
    requete_initiale = json.dumps(provider.observations[0][0]["input"], ensure_ascii=False)
    assert json.dumps(corps, ensure_ascii=False)[1:-1] in requete_initiale, "Corps du skill absent"
    assert fait in requete_initiale
    precedentes = {None}
    for requete, response_id in provider.observations:
        assert marqueur not in json.dumps(requete), "Conclusion du premier fil transmise au second"
        assert requete.get("previous_response_id") in precedentes, "Réponse étrangère au fil"
        precedentes.add(response_id)
    assert personne["id"] == "I1" and arbre.read_bytes() == avant


def verifier(base: Path, *, environnement_mcp=None, parcours=None):
    home = base / "codex"
    home.mkdir()
    data = base / "donnees"
    env = {k: v for k, v in os.environ.items() if not k.startswith("GENEALOGISTE_")
           and k not in {"OPENAI_API_KEY", "OPENAI_BASE_URL", "MCP_TOKEN"}}
    env.update(CODEX_HOME=str(home), XDG_CACHE_HOME=str(base / "cache"), UV_CACHE_DIR=os.environ.get(
        "UV_CACHE_DIR", str(base / "uv-cache")))
    version = subprocess.check_output(["codex", "--version"], env=env, text=True).strip()
    if not version_acceptee(version):
        raise RuntimeError(f"Recette validée pour {PLAGE} ; version reçue : {version}")
    for command in (["marketplace", "add", str(ROOT)], ["add", "genealogiste@genealogiste"]):
        subprocess.run(["codex", "plugin", *command, "--json"], env=env, check=True, capture_output=True)
    provider = Fournisseur(("127.0.0.1", 0), Reponse)
    worker = threading.Thread(target=provider.serve_forever, daemon=True)
    worker.start()
    common = f'''model = "fixture-codex"
model_provider = "fixture"
[model_providers.fixture]
name = "Recette locale sans modèle"
base_url = "http://127.0.0.1:{provider.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
'''
    # Le paquet seul expose les skills, jamais le serveur Claude ou ses hooks.
    (home / "config.toml").write_text(common + '\n[plugins."genealogiste@genealogiste"]\nenabled = true\n')
    with (base / "codex-stderr.log").open("wb") as log:
        client = Client(env, base, log)
        try:
            client.rpc("initialize", {"clientInfo": {"name": "genealogiste_recette", "version": "1"},
                                      "capabilities": {"experimentalApi": True}})
            client.send({"method": "initialized"})
            skills = client.rpc("skills/list", {"cwds": [str(base)], "forceReload": True})
            installes = {
                s["name"].removeprefix("genealogiste:"): s
                for row in skills["data"] for s in row["skills"]
                if s["enabled"] and Path(s["path"]).is_relative_to(home / "plugins" / "cache")
            }
            attendus = {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}
            assert attendus == installes.keys(), (attendus, installes)
            skill_verification = installes["genealogiste-verifier"]
            routeur = Path(installes["genealogiste"]["path"])
            liens = re.findall(r"\]\((\.\./\.\./(?:commands|agents)/[^)]+)\)", routeur.read_text())
            assert {Path(lien).parent.name for lien in liens} == {"commands", "agents"}, liens
            for lien in liens:
                assert (routeur.parent / lien).is_file(), lien
            verificateur = Path(skill_verification["path"])
            cible = "../methodologie-gps/references/verification-independante.md"
            assert f"]({cible})" in verificateur.read_text()
            assert (verificateur.parent / cible).is_file()
            inventory = client.rpc("mcpServerStatus/list", {})
            assert not inventory["data"], inventory
        finally:
            client.close()
    # La même politique que le profil public, avec chemins de cache/notes exclusivement jetables.
    (home / "config.toml").write_text(common)
    (home / "genealogiste.config.toml").write_text(profil(data) +
        f'GENEALOGISTE_NOTES_DIR = {json.dumps(str(base / "notes"))}\nGENEALOGISTE_OFFLINE = "1"\n'
        f'GENEALOGISTE_CACHE = {json.dumps(str(base / "cache.sqlite"))}\n'
        f'UV_CACHE_DIR = {json.dumps(env["UV_CACHE_DIR"])}\n' +
        "".join(f"{key} = {json.dumps(value)}\n" for key, value in (environnement_mcp or {}).items()))
    # app-server n'accepte pas -p ; valider le profil via la CLI, puis matérialiser sa même config.
    subprocess.run(["codex", "-p", "genealogiste", "mcp", "get", "genealogiste", "--json"],
                   env=env, check=True, capture_output=True)
    config_profile = (home / "genealogiste.config.toml").read_text()
    (home / "config.toml").write_text(config_profile.replace("[plugins.", common + "\n[plugins.", 1))
    with (base / "codex-stderr.log").open("ab") as log:
        client = Client(env, base, log)
        try:
            client.rpc("initialize", {"clientInfo": {"name": "genealogiste_recette", "version": "1"},
                                      "capabilities": {"experimentalApi": True}})
            client.send({"method": "initialized"})
            thread = client.rpc("thread/start", {"cwd": str(base), "ephemeral": True})["thread"]["id"]
            catalogue = verifier_catalogue(client, thread)
            def outil(name, args=None, **kwargs):
                return client.outil(provider, thread, name, args or {}, **kwargs)
            if parcours is not None:
                bilan = parcours(outil)
                print(json.dumps({"codex": version, "approbations_natives": client.approbations, **bilan},
                                 ensure_ascii=False, indent=2))
                return
            assert outil("arbre_info")["personnes"] == 0
            arbre = data / "arbre.ged"
            original = arbre.read_bytes()
            def intact():
                assert arbre.read_bytes() == original
            def importer():
                p = outil("arbre_importer_gedcom", {"chemin": str(ROOT / "mcp/tests/fixtures/famille.ged"), "mode": "remplacer"})
                assert p["diff"] and p["jeton"], p
                intact()
                return p
            p = importer()
            outil("arbre_appliquer", {"jeton": p["jeton"]}, action="decline", avant=intact)
            intact()
            assert (data / ".propositions" / (p["jeton"] + ".json")).is_file()
            outil("arbre_annuler_proposition", {"jeton": p["jeton"]})
            ancien_jeton = p["jeton"]
            p = importer()
            assert p["jeton"] != ancien_jeton
            applied = outil("arbre_appliquer", {"jeton": p["jeton"]}, avant=intact)
            assert "erreur" not in applied, applied
            assert arbre.read_bytes() != original
            original = arbre.read_bytes()
            assert "déjà utilisé" in outil("arbre_appliquer", {"jeton": p["jeton"]})["erreur"]
            intact()
            assert outil("arbre_info")["personnes"] == 8
            # Token expiré puis conflit : injection d'état synthétique, pas de permission simulée côté MCP.
            args = {"operations": [{"op": "modifier_personne", "id": "I1", "sexe": "U"}],
                    "titre": "Recette", "justification": "Test fictif"}
            p = outil("arbre_proposer", args)
            token = data / ".propositions" / (p["jeton"] + ".json")
            record = json.loads(token.read_text())
            record["cree"] = 0
            token.write_text(json.dumps(record))
            assert "expirée" in outil("arbre_appliquer", {"jeton": p["jeton"]})["erreur"]
            intact()
            p = outil("arbre_proposer", args)
            arbre.write_bytes(original + b"\n")
            modified = arbre.read_bytes()
            err = outil("arbre_appliquer", {"jeton": p["jeton"]})
            assert "arbre a changé" in err.get("erreur", ""), err
            assert arbre.read_bytes() == modified
            arbre.write_bytes(original)
            living = outil("matchid_recherche", {"personne": "I9", "nom": "MARTIN", "prenom": "Lucas"})
            assert "vivant" in json.dumps(living).lower(), living
            # Le nouvel outil réseau garde la confirmation native, même si le hook Claude autorise la lecture.
            journal = data / "journal.jsonl"
            trace = journal.read_bytes() if journal.exists() else b""
            recherche = {"service": "AD59", "commune": "Commune-Fictive", "annee": 1860}
            outil("archives_registres", recherche, action="decline")
            assert (journal.read_bytes() if journal.exists() else b"") == trace
            vivant = outil("archives_registres", {**recherche, "personne": "I9"})
            assert "refus" in vivant and "vivant" in json.dumps(vivant).lower(), vivant
            export = outil("arbre_exporter")
            public = Path(export["fichier"]).read_text()
            assert "Lucas" not in public and "Vivant" in public
            for name, arguments, destination in [
                ("notes_ajouter", {"id": "I1", "texte": "Note fictive de recette"}, base / "notes"),
                ("media_enregistrer", {"chemin": str(base / "acte.pdf")}, data / "medias"),
            ]:
                (base / "acte.pdf").write_bytes(b"%PDF-1.4\nrecette fictive\n")
                before = {str(p): p.read_bytes() for p in destination.rglob("*") if p.is_file()}
                outil(name, arguments, action="decline")
                assert before == {str(p): p.read_bytes() for p in destination.rglob("*") if p.is_file()}
                res = outil(name, arguments)
                assert "erreur" not in res, res
                assert {str(p): p.read_bytes() for p in destination.rglob("*") if p.is_file()} != before
            intact()
            verifier_isolation(client, provider, base, thread, skill_verification, arbre)
            print(json.dumps({"codex": version, "skills": sorted(attendus), "outils_mcp": catalogue,
                              "isolation_verificateur": "OK", "approbations_natives": client.approbations,
                              "resultat": "OK"}, ensure_ascii=False, indent=2))
        finally:
            client.close()
            provider.shutdown()
            provider.server_close()


if __name__ == "__main__":
    if not shutil.which("codex") or not shutil.which("uv"):
        raise SystemExit(f"Codex CLI ({PLAGE}) et uv sont nécessaires")
    with tempfile.TemporaryDirectory(prefix="genealogiste-codex-") as folder:
        verifier(Path(folder))
