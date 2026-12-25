# python-service-kit — Quality Gate des Kit-Repos (Python-Paket python-service-kit, eine Bibliothek).
#
#   quality    = cs → audit → tests   (billig vor teuer; make bricht beim ersten Fehler ab)
#   quality-ci = dasselbe Gate, wie es die CI fährt: veraltete Abhängigkeiten warnen nur
#   cs-fast    = alles aus cs außer der Typprüfung — die schnelle Prüfung zwischendurch, nie ein Gate-Schritt
#
# Jeder uv- und python-Aufruf und jede Prüfung läuft im Dev-Container (`dev-up`), nie mit lokalem Python. Vorbild:
# user-data-service in my-entertainment, verkleinert auf eine Bibliothek — keine Datenbank, kein Broker, kein
# Laufzeit-Image, keine Migrationen.

# Alle Namen tragen die Kennung dieses Clones (Pfad des Verzeichnisses): zwei Clones teilen keinen Container, kein
# Image, kein Netz und keinen Builder; der Paket-Cache bleibt je Kit geteilt. Werte von der Befehlszeile gehen vor.
KENNUNG := $(shell printf %s "$(CURDIR)" | sha256sum | cut -c1-8)
PREFIX  := python-service-kit-$(KENNUNG)
DEV_IMAGE     := $(PREFIX)-build
DEV_CONTAINER := $(PREFIX)-dev
UV_VOLUME     := python-service-kit-uv
DEV_EXEC      := docker exec $(DEV_CONTAINER)
UV            := $(DEV_EXEC) uv

# Image-Builds nutzen nie den Docker-Build-Cache: er wird vor dem Build geleert und danach wieder — auch wenn der
# Build scheitert; es zählt dessen Exit-Code. Gebaut wird im eigenen Builder (Speicherlimit BUILDER_MEMORY), geleert
# nur dieser — nie der Standard-Builder „default“ von Docker. --pull: das Basis-Image immer frisch.
BUILDER        ?= $(PREFIX)-bau
BUILDER_MEMORY ?= 4g
DEV_MEMORY     ?= 2g
ENSURE_BUILDER := docker buildx inspect $(BUILDER) >/dev/null 2>&1 \
	|| docker buildx create --name $(BUILDER) --driver docker-container --driver-opt memory=$(BUILDER_MEMORY) >/dev/null
BUILD := docker buildx build --builder $(BUILDER) --load --no-cache --pull
FREE_BUILD_CACHE := docker buildx prune --builder $(BUILDER) -af >/dev/null || echo "Warnung: Build-Cache nicht geleert" >&2
LABEL_DEV := --label dev-umgebung.projekt=python-service-kit
# Das Git-Verzeichnis des Clones, nur lesend: Bei einem Submodul liegt es außerhalb des Arbeitsbaums; ohne es fände
# gitleaks null Commits und endete trotzdem mit Exit 0.
GIT_MOUNT = $(shell dir=$$(git rev-parse --absolute-git-dir 2>/dev/null) && echo "-v '$$dir':/gitdir:ro")
GIT_EXEC := docker exec -e GIT_DIR=/gitdir -e GIT_WORK_TREE=/app $(DEV_CONTAINER)
# Woraus die Dev-Umgebung entsteht: Dockerfile und pyproject.toml/uv.lock (dev-up installiert .venv/ daraus).
# Ihr Hash ist ein Label des Dev-Images; dev-ensure baut neu, wenn der laufende Container ein anderes trägt — so läuft
# keine Prüfung auf einem Image oder .venv/, das älter ist als Dockerfile oder Abhängigkeiten.
DEV_INPUTS       := Dockerfile pyproject.toml uv.lock
DEV_INPUTS_HASH   = $(shell sha256sum $(sort $(wildcard $(DEV_INPUTS))) | sha256sum | cut -c1-16)
LABEL_DEV_INPUTS  = --label dev-umgebung.eingaben=$(DEV_INPUTS_HASH)
# Das Dev-Image vor einem Neubau; dev-up entfernt es, sobald der neue Container läuft (sonst läuft die Platte voll).
DEV_IMAGE_BEFORE = $(shell docker image inspect -f '{{.Id}}' $(DEV_IMAGE) 2>/dev/null)

entfaellt = @echo "  $@: entfällt — $(1)"

.PHONY: help test-namen quality quality-ci cs cs-fast audit tests lint format typecheck complexity dead-code duplication \
	architecture policy deps-audit secrets outdated test-unit test-integration test-contract test-e2e coverage \
	dev-ensure dev-up dev-down dev-shell lock update

help: ## Diese Hilfe
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# --- Gate ---------------------------------------------------------------------------------------

quality: cs audit tests ## Komplettes Gate — vor jedem Push und jedem Tag

quality-ci: export GATE_CI := 1
quality-ci: cs audit tests ## Dasselbe Gate, wie es die CI fährt (outdated nur Warnung)

# Ohne die Typprüfung (mypy) und ohne Tests.
cs-fast: test-namen lint complexity duplication architecture ## Schnelle Prüfung ohne Typprüfung und Tests

cs: lint typecheck complexity dead-code duplication architecture policy ## Statische Prüfung

lint: dev-ensure ## ruff (Lint und Format), uv.lock passt zu pyproject.toml, hadolint über das Dockerfile
	$(DEV_EXEC) ruff check .
	$(DEV_EXEC) ruff format --check .
	$(UV) lock --check
	$(DEV_EXEC) hadolint Dockerfile

format: dev-ensure ## ruff korrigiert Lint-Befunde und Format (kein Gate-Schritt)
	$(DEV_EXEC) ruff check --fix .
	$(DEV_EXEC) ruff format .

typecheck: dev-ensure ## mypy, strict
	$(DEV_EXEC) mypy

complexity: dev-ensure ## radon-Grenzen über xenon
	$(DEV_EXEC) xenon --max-absolute B --max-modules A --max-average A src

dead-code: dev-ensure ## vulture (min_confidence in pyproject.toml)
	$(DEV_EXEC) vulture

duplication: dev-ensure ## pylints Prüfung auf doppelten Code
	$(DEV_EXEC) pylint --disable=all --enable=duplicate-code src tests

architecture:
	$(call entfaellt,nur ein Modul — import-linter prüft erst etwas bei mehreren Teilen in src/)

policy:
	$(call entfaellt,keine eigene Regel)

audit: deps-audit secrets outdated ## Abhängigkeiten und Geheimnisse

# Braucht das Netz (Advisory-Datenbank). Geprüft wird uv.lock samt den Werkzeugen des Gates, ohne das Kit selbst.
deps-audit: dev-ensure ## Bekannte Lücken der Abhängigkeiten aus uv.lock (pip-audit)
	$(DEV_EXEC) sh -c 'uv export --frozen --no-emit-project --format requirements-txt \
		| pip-audit --disable-pip --require-hashes -r /dev/stdin'

secrets: dev-ensure ## gitleaks über die ganze Git-Historie; ohne lesbare Historie rot
	@$(GIT_EXEC) git rev-parse --verify -q HEAD >/dev/null \
		|| { echo "secrets: keine lesbare Git-Historie im Dev-Container (/gitdir) — make dev-up" >&2; exit 1; }
	$(GIT_EXEC) gitleaks git /app --no-banner --redact

# Braucht das Netz. Eine neuere Version zählt erst, wenn sie mindestens sieben Tage alt ist; in der CI (GATE_CI) nur Warnung.
outdated: dev-ensure ## Direkte Abhängigkeiten hinter der neuesten Version ab sieben Tagen (scripts/outdated.sh)
	@$(DEV_EXEC) scripts/outdated.sh; status=$$?; \
		if [ $$status -eq 1 ] && [ "$(GATE_CI)" = 1 ]; then \
			echo "Warnung: veraltete Abhängigkeiten (CI)" >&2; exit 0; \
		fi; exit $$status

# --- Tests: offline und deterministisch; die Suite läuft je Gate einmal, coverage liest diesen Lauf ----------

tests: test-namen test-unit test-integration test-contract test-e2e coverage ## Alle Tests

test-namen: ## Namen je Clone (tests/clone-namen.sh, auf dem Host, ohne Container)
	@bash tests/clone-namen.sh

test-unit: dev-ensure ## pytest (schreibt die Abdeckung)
	$(DEV_EXEC) pytest --cov --cov-report= --cov-fail-under=0

test-integration:
	$(call entfaellt,noch kein Messaging — der Wegwerf-Broker kommt mit dem Vorhaben dazu)

test-contract:
	$(call entfaellt,noch keine Events; der Vertrag mit dem Auth-Service läuft in test-unit (tests/test_contract.py))

test-e2e:
	$(call entfaellt,Bibliothek ohne laufende Anwendung)

coverage: dev-ensure ## Abdeckung aus dem Lauf oben; rot unter fail_under in pyproject.toml
	$(DEV_EXEC) coverage report

# --- Abhängigkeiten -----------------------------------------------------------------------------
# lock und update brauchen nur den laufenden Container, nicht dev-ensure: nach einer Änderung an pyproject.toml
# scheitert dev-up an `uv sync --locked`, bis `make lock` uv.lock nachgezogen hat.

lock: ## uv.lock nach einer Änderung an pyproject.toml nachziehen und installieren
	$(UV) lock
	$(UV) sync --locked

update: ## Alle Abhängigkeiten in uv.lock auf die neuesten erlaubten Versionen heben und installieren
	$(UV) lock --upgrade
	$(UV) sync --locked

# --- Dev-Container ------------------------------------------------------------------------------
# Läuft als Benutzer des Hosts; .venv/ liegt im Arbeitsbaum (Bind-Mount), uvs Cache in einem benannten Volume.

dev-ensure: ## Dev-Container (neu) starten, wenn er fehlt oder sein Image veraltet ist
	@docker ps --filter name=^/$(DEV_CONTAINER)$$ --filter label=dev-umgebung.eingaben=$(DEV_INPUTS_HASH) \
		--format '{{.Names}}' | grep -q . \
		|| $(MAKE) dev-up

dev-up: ## Dev-Container bauen und (neu) starten, Abhängigkeiten aus uv.lock installieren
	$(ENSURE_BUILDER); $(FREE_BUILD_CACHE); $(BUILD) $(LABEL_DEV) $(LABEL_DEV_INPUTS) -t $(DEV_IMAGE) .; \
		status=$$?; $(FREE_BUILD_CACHE); exit $$status
	-docker rm -fv $(DEV_CONTAINER) 2>/dev/null
	docker volume create $(LABEL_DEV) $(UV_VOLUME) >/dev/null
	docker run -d --name $(DEV_CONTAINER) --memory=$(DEV_MEMORY) --security-opt no-new-privileges $(LABEL_DEV) \
		--user "$$(id -u):$$(id -g)" -e HOME=/tmp -v $(UV_VOLUME):/uv-cache \
		$(GIT_MOUNT) -v "$(CURDIR)":/app -w /app $(DEV_IMAGE) sleep infinity
	@before='$(DEV_IMAGE_BEFORE)'; now=$$(docker image inspect -f '{{.Id}}' $(DEV_IMAGE)); \
		if [ -n "$$before" ] && [ "$$before" != "$$now" ]; then \
			docker rmi "$$before" >/dev/null && echo "vorheriges Dev-Image $$before entfernt" \
				|| echo "vorheriges Dev-Image $$before bleibt (noch in Gebrauch)"; \
		fi
	$(UV) sync --locked
	@echo "Dev-Container '$(DEV_CONTAINER)' läuft — weiter mit: make quality"

dev-down: ## Dev-Container entfernen (uvs Cache bleibt)
	-docker rm -fv $(DEV_CONTAINER) 2>/dev/null

dev-shell: dev-ensure ## Shell im Dev-Container
	docker exec -it $(DEV_CONTAINER) bash
