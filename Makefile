# Plugin Claude Code « genealogiste »
MCP := mcp
UV  := uv --directory $(MCP)

.PHONY: version help install hooks profil-campagne test sauvegarde restauration test-aleatoire test-archives banc-gramps test-contexte test-cassini test-gramps test-gramps-matrice test-gramps-desktop test-codex lint format check run run-http docker-build docker-up docker-gramps docker-down validate clean enregistrer-contexte verifier-archives verifier-telechargements veille-ad59 veille-mnesys capture-gallica

help: ## Liste des cibles
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

install: ## Installe les dépendances du serveur MCP (uv)
	$(UV) sync

test: ## Lance les tests pytest (APIs mockées, aucun accès réseau)
	$(UV) run pytest

test-aleatoire: ## Tests en ordre aléatoire (graine affichée ; rejouer avec SEED=N)
	@graine=$(or $(SEED),$$(od -An -N2 -tu2 /dev/urandom | tr -d ' ')); \
	echo "Ordre aléatoire, graine $$graine (rejouer : make test-aleatoire SEED=$$graine)"; \
	$(UV) run pytest --random-order-seed=$$graine

test-codex: ## Recette native Codex CLI 0.166 à 0.169, fournisseur local et données fictives
	python3 scripts/verifier_codex.py

# Image : GRAMPSWEB_IMAGE (défaut : l'image épinglée de docker-compose.test.yml) ; GRAMPSWEB_API = version d'API
# attendue (vérifiée par le test). Port et projet Compose isolables : GW_PORT=5067 COMPOSE_PROJECT_NAME=…
GW_PORT ?= 5056
GW_TEST = GRAMPSWEB_TEST_PORT=$(GW_PORT) $(if $(GRAMPSWEB_IMAGE),GRAMPSWEB_IMAGE=$(GRAMPSWEB_IMAGE)) \
	docker compose -f docker-compose.test.yml

test-gramps: ## Tests d'intégration sur un Gramps Web jetable (Docker, données fictives ; GRAMPSWEB_IMAGE=…)
	$(GW_TEST) up -d --wait
	$(GW_TEST) exec -T grampsweb python3 -m gramps_webapi user add sosa-test sosa-test --role 3 || true
	$(GW_TEST) exec -T grampsweb python3 -m gramps_webapi user add sosa-membre sosa-membre --role 1 || true
	$(GW_TEST) exec -T grampsweb python3 -m gramps_webapi user add sosa-contributeur sosa-contributeur --role 2 || true
	$(GW_TEST) exec -T grampsweb python3 -m gramps_webapi user add sosa-owner sosa-owner --role 4 || true
	$(GW_TEST) exec -T grampsweb python3 -m gramps_webapi user add sosa-invite sosa-invite --role 0 || true
	GENEALOGISTE_TEST_GRAMPS_URL=http://127.0.0.1:$(GW_PORT) GENEALOGISTE_TEST_GRAMPS_API=$(GRAMPSWEB_API) \
	  $(UV) run pytest -m gramps_live tests/test_gramps_live.py; \
	  status=$$?; $(GW_TEST) down -v; exit $$status

GW_VISAGES_PORT ?= 5057

test-gramps-visages: ## Recette des rattachements de visages sur un Gramps Web jetable et isolé
	@set -eu; project=genealogiste-visages-$$$$; \
	  nettoyage() { GRAMPSWEB_TEST_PORT=$(GW_VISAGES_PORT) docker compose -p "$$project" -f docker-compose.test.yml down -v; }; \
	  trap nettoyage EXIT INT TERM; \
	  GRAMPSWEB_TEST_PORT=$(GW_VISAGES_PORT) docker compose -p "$$project" -f docker-compose.test.yml up -d --wait; \
	  GRAMPSWEB_TEST_PORT=$(GW_VISAGES_PORT) docker compose -p "$$project" -f docker-compose.test.yml exec -T grampsweb \
	    python3 -m gramps_webapi user add sosa-test sosa-test --role 3; \
	  GENEALOGISTE_TEST_GRAMPS_URL=http://127.0.0.1:$(GW_VISAGES_PORT) \
	    $(UV) run pytest -m gramps_live tests/test_visages_gramps_live.py

test-gramps-matrice: ## test-gramps sur chaque image de compatibilite-gramps.json (ROLES="plancher plafond" pour filtrer)
	python3 scripts/matrice_gramps.py web $(ROLES)

test-gramps-desktop: ## Export Gramps XML relu par Gramps Desktop 5.2/6.0/6.1 sans interface (GRAMPS_DESKTOP=6.0, GI=systeme)
	$(UV) run python ../scripts/verifier_gramps_desktop.py $(foreach v,$(GRAMPS_DESKTOP),--version $(v)) \
	  --gi $(or $(GI),auto) $(if $(PYTHON),--python $(PYTHON))

banc-gramps: ## Micro-banc du backend gramps (#447) : arbre synthétique, faux Gramps Web (ARGS="--personnes 2100 --profil")
	$(UV) run python scripts/banc_gramps.py $(ARGS)

test-archives: ## Recette de contrat sur les services d'archives réels (réseau, quelques requêtes par service)
	GENEALOGISTE_TEST_ARCHIVES=1 GENEALOGISTE_RECETTE_ECRIRE=$(or $(ECRIRE),1) $(UV) run pytest -m archives_live tests/test_archives_live.py -rs

test-contexte: ## Recette de contrat sur les services de contexte historique réels (réseau, une à deux requêtes par service ; AVERT si protégé)
	GENEALOGISTE_TEST_CONTEXTE=1 $(UV) run pytest -m contexte_live tests/test_contexte_live.py -rs

# REFERENTIELS=dossier des référentiels où cassini_installer a rangé le fichier (défaut : celui du plugin).
test-cassini: ## Recette sur la base Cassini réelle installée par l'utilisateur (sans réseau ; ignorée si elle n'est pas installée)
	GENEALOGISTE_TEST_CASSINI=1 \
	GENEALOGISTE_TEST_CASSINI_DIR="$(or $(REFERENTIELS),$(or $(GENEALOGISTE_REFERENTIELS_DIR),$(or $(XDG_DATA_HOME),$(HOME)/.local/share)/genealogiste-referentiels))" \
	  $(UV) run pytest -m cassini_local tests/test_cassini_reel.py -rs -s

enregistrer-contexte: ## Réponses de contexte : compare la forme (défaut) ; ECRIRE=1 réécrit les réponses et manifestes (réseau, hors CI)
	$(UV) run python scripts/enregistrer_contexte.py $(if $(ECRIRE),--ecrire,--verifier) $(foreach s,$(SERVICE),--service $(s))

sauvegarde: ## Archive datée des données, médias et notes (SORTIE=dossier ; secrets exclus, droits 600)
	$(UV) run python -m genealogiste_mcp.sauvegarde sauvegarder --sortie $(or $(SORTIE),$(HOME)/sauvegardes-genealogiste)

restauration: ## Restaure une archive dans un dossier vide et la vérifie (ARCHIVE=… VERS=…)
	$(UV) run python -m genealogiste_mcp.sauvegarde restaurer $(ARCHIVE) --vers $(VERS)

hooks: ## Régénère hooks/hooks.json depuis le catalogue des outils (outils.py)
	$(UV) run python ../scripts/generer_hooks.py

profil-campagne: ## Affiche le profil de permissions d'une campagne sans surveillance (PREFIXE=… pour le serveur HTTP)
	@$(UV) run python ../scripts/generer_hooks.py --profil-campagne $(if $(PREFIXE),--prefixe $(PREFIXE),)

lint: ## Vérifie le style (ruff)
	$(UV) run ruff check src tests scripts ../scripts

format: ## Formate le code (ruff)
	$(UV) run ruff check --fix src tests scripts ../scripts

check: ## Vérifie la configuration et l'arbre de travail
	$(UV) run genealogiste-mcp --check

run: ## Lance le serveur MCP en stdio (comme Claude Code)
	$(UV) run genealogiste-mcp

run-http: ## Lance le serveur MCP en HTTP streamable sur :8765
	$(UV) run genealogiste-mcp --transport streamable-http --port 8765

docker-build: ## Construit l'image du serveur MCP
	docker compose build

docker-up: ## Démarre le serveur MCP (HTTP :8765)
	docker compose up -d

docker-gramps: ## Démarre le serveur MCP + Gramps Web (:5055)
	docker compose --profile gramps up -d

docker-down: ## Arrête la pile
	docker compose --profile gramps down

version: ## Affiche la version, ou la fixe partout : make version V=0.3.0 (à faire à chaque publication)
	@python3 scripts/version.py $(V)
	@if [ -n "$(V)" ]; then $(UV) lock -q && echo "uv.lock mis à jour"; fi

validate: ## Valide le manifeste du plugin (nécessite la CLI claude)
	claude plugin validate .

clean: ## Supprime caches et environnements
	rm -rf $(MCP)/.venv $(MCP)/.pytest_cache $(MCP)/.ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

verifier-archives: ## Vérifie que les sites des référentiels (archives, sites tiers, services de contexte) répondent (HEAD, repli GET sans lecture du corps)
	$(UV) run python scripts/verifier_archives.py

verifier-telechargements: ## Recette réseau explicite sur une vue publique (SERVICE=ad59|ad59_td|suisse|loc|tous)
	$(UV) run python ../scripts/verifier_telechargements.py --service $(or $(SERVICE),ad59)

# FORUM=flux|html|non ; OPTIONS="--sans-formulaires --sans-classeur --sortie veille.json"
veille-ad59: ## Veille AD59 (réseau, ~15 requêtes espacées) : dérive des formulaires, fils d'ajouts du forum, classeur 3 E
	$(UV) run python ../scripts/veiller_ad59.py --forum $(or $(FORUM),flux) $(OPTIONS)

# SERVICES=AD14,AD91 ; BUDGET=20 ; OPTIONS="--sortie veille.json" ou "--enregistrer-contrat"
veille-mnesys: ## Veille des formulaires Mnesys hors AD59 (réseau, au plus BUDGET requêtes espacées, rotation)
	$(UV) run python ../scripts/veiller_mnesys.py --budget $(or $(BUDGET),20) $(if $(SERVICES),--services $(SERVICES)) $(OPTIONS)

# FICHIER=nom.xml pour une seule réponse ; OPTIONS="--lister" pour voir les URL sans rien interroger.
capture-gallica: ## Réponses Gallica réelles pour les tests (réseau, 6 requêtes espacées, depuis une connexion non bloquée)
	$(UV) run python ../scripts/capturer_gallica.py $(foreach f,$(FICHIER),--fichier $(f)) $(OPTIONS)
