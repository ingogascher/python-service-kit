# python-service-kit — Quality Gate des Kit-Repos (Python-Paket python-service-kit, eine Bibliothek).
#
#   quality    = cs → audit → tests   (billig vor teuer; make bricht beim ersten Fehler ab)
#   quality-ci = dasselbe Gate, wie es die CI fährt: veraltete Abhängigkeiten warnen nur
#   cs-fast    = alles aus cs außer der Typprüfung — die schnelle Prüfung zwischendurch, nie ein Gate-Schritt
#
# Jeder uv- und python-Aufruf und jede Prüfung läuft im Dev-Container (`dev-up`), nie mit lokalem Python. Vorbild:
# user-data-service in my-entertainment, verkleinert auf eine Bibliothek — kein Laufzeit-Image;
# Wegwerf-PostgreSQL neben dem Dev-Container und Wegwerf-RabbitMQ je Lauf nur für `test-integration`.

# Alle Namen tragen die Kennung dieses Clones (Pfad des Verzeichnisses): zwei Clones teilen keinen Container, kein
# Image, kein Netz und keinen Builder; der Paket-Cache bleibt je Kit geteilt. Werte von der Befehlszeile gehen vor.
KENNUNG := $(shell printf %s "$(CURDIR)" | sha256sum | cut -c1-8)
PREFIX  := python-service-kit-$(KENNUNG)
DEV_IMAGE     := $(PREFIX)-build
DEV_CONTAINER := $(PREFIX)-dev
TEST_DB       := $(PREFIX)-test-db
TEST_NETWORK  := $(PREFIX)-dev
# Dieselbe Version wie die Datenbanken der Service-Vorlage in my-claude-template.
TEST_DB_IMAGE := postgres:17.12
# Das Wegwerf-RabbitMQ von test-integration: Version des Stacks, Aufbau mit rabbitmq-setup aus go-service-kit.
BROKER_IMAGE  := rabbitmq:4.4.1-management
BROKER        := $(PREFIX)-rabbitmq
BROKER_MEMORY ?= 512m
# Das Wegwerf-Redis von test-integration.
CACHE_IMAGE   := redis:8.12.2-alpine
CACHE         := $(PREFIX)-redis
CACHE_MEMORY  ?= 256m
TEST_REGISTRY := tests/testdata/contracts/schemas/event-registry.yaml
SETUP_IMAGE   ?= $(PREFIX)-rabbitmq-setup:v0.14.0
SETUP_SOURCE  := https://github.com/ingogascher/go-service-kit.git\#v0.14.0
UV_VOLUME     := python-service-kit-uv
DEV_EXEC      := docker exec $(DEV_CONTAINER)
UV            := $(DEV_EXEC) uv

# Image-Builds nutzen nie den Docker-Build-Cache: er wird vor dem Build geleert und danach wieder — auch wenn der
# Build scheitert; es zählt dessen Exit-Code. Gebaut wird im eigenen Builder (Speicherlimit BUILDER_MEMORY), geleert
# nur dieser — nie der Standard-Builder „default“ von Docker. --pull: das Basis-Image immer frisch.
BUILDER        ?= $(PREFIX)-bau
BUILDER_MEMORY ?= 4g
DEV_MEMORY     ?= 2g
TEST_DB_MEMORY ?= 512m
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
	rabbitmq-setup-image dev-ensure dev-up dev-down dev-shell lock update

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
	$(call entfaellt,dass jeder Teil ohne die Pakete der anderen lädt prüfen tests/test_dependencies.py und tests/test_extras.py)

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

test-unit: dev-ensure ## pytest ohne Datenbank, RabbitMQ und Redis (beginnt die Abdeckung)
	$(DEV_EXEC) pytest -m "not database and not postgres and not broker and not cache" --cov --cov-report= --cov-fail-under=0

# RabbitMQ entsteht je Lauf neu, mit Warteschlangen, Benutzern und Rechten wie im Stack und zufälligen Passwörtern; danach
# geht es wieder weg, auch wenn die Tests scheitern: Es zählt deren Exit-Code. TESTS wählt einzelne (`TESTS='-k 003_014'`).
test-integration: dev-ensure rabbitmq-setup-image ## pytest gegen Wegwerf-PostgreSQL, -RabbitMQ und -Redis (ergänzt die Abdeckung)
	@admin=$$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n'); service=$$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n'); \
	docker rm -fv $(BROKER) $(CACHE) >/dev/null 2>&1; \
	docker run -d --name $(CACHE) $(LABEL_DEV) --memory=$(CACHE_MEMORY) --network $(TEST_NETWORK) $(CACHE_IMAGE) \
		redis-server --save "" --requirepass $$service --user notes-service on ">$$service" "~notes-service:*" +get +set >/dev/null \
	&& docker run -d --name $(BROKER) $(LABEL_DEV) --memory=$(BROKER_MEMORY) --network $(TEST_NETWORK) \
		-e RABBITMQ_DEFAULT_USER=admin -e RABBITMQ_DEFAULT_PASS=$$admin $(BROKER_IMAGE) >/dev/null \
	&& docker run --rm $(LABEL_DEV) --network $(TEST_NETWORK) \
		-v "$(CURDIR)/$(TEST_REGISTRY):/registry/event-registry.yaml:ro" -e EVENT_REGISTRY=/registry/event-registry.yaml \
		-e RABBITMQ_MANAGEMENT_URL=http://$(BROKER):15672 -e RABBITMQ_DEFAULT_USER=admin -e RABBITMQ_DEFAULT_PASS=$$admin \
		-e RABBITMQ_STACK_SERVICES="notes-service reader-service" -e RABBITMQ_SETUP_TIMEOUT=120s \
		-e NOTES_SERVICE_RABBITMQ_PASSWORD=$$service -e READER_SERVICE_RABBITMQ_PASSWORD=$$service \
		-e OTEL_SERVICE_NAME=rabbitmq-setup -e OTEL_TRACES_EXPORTER=none \
		-e OTEL_RESOURCE_ATTRIBUTES=deployment.environment.name=test $(SETUP_IMAGE) \
	&& docker exec -e TEST_RABBITMQ_URL=amqp://$(BROKER):5672/ -e TEST_RABBITMQ_PASSWORD=$$service \
		-e TEST_RABBITMQ_MANAGEMENT_URL=http://$(BROKER):15672 -e TEST_RABBITMQ_ADMIN_PASSWORD=$$admin \
		-e TEST_CACHE_URL=redis://$(CACHE):6379 -e TEST_CACHE_PASSWORD=$$service $(DEV_CONTAINER) \
		pytest -m "database or postgres or broker or cache" --cov --cov-append --cov-report= --cov-fail-under=0 $(TESTS); \
	status=$$?; docker rm -fv $(BROKER) $(CACHE) >/dev/null 2>&1; exit $$status

# Einmal aus dem Tag von go-service-kit gebaut (ohne Cache, räumt auf wie jeder Build), danach wiederverwendet.
rabbitmq-setup-image: ## Image von rabbitmq-setup (go-service-kit) für die Tests bauen, wenn es fehlt
	@docker image inspect $(SETUP_IMAGE) >/dev/null 2>&1 || { $(ENSURE_BUILDER); $(FREE_BUILD_CACHE); \
		$(BUILD) $(LABEL_DEV) --target runtime -f cmd/rabbitmq-setup/Dockerfile -t $(SETUP_IMAGE) '$(SETUP_SOURCE)'; \
		status=$$?; $(FREE_BUILD_CACHE); exit $$status; }

test-contract:
	$(call entfaellt,die Verträge laufen in test-unit (tests/test_contract.py und tests/test_contracts.py))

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

dev-ensure: ## Dev-Container und Wegwerf-PostgreSQL (neu) starten, wenn eines fehlt oder das Image veraltet ist
	@docker ps --filter name=^/$(DEV_CONTAINER)$$ --filter label=dev-umgebung.eingaben=$(DEV_INPUTS_HASH) \
		--format '{{.Names}}' | grep -q . \
		&& docker ps --filter name=^/$(TEST_DB)$$ --format '{{.Names}}' | grep -q . \
		|| $(MAKE) dev-up

# Das Wegwerf-PostgreSQL hält seine Daten im tmpfs (zählt zum Speicherlimit): kein Volume bleibt liegen.
dev-up: ## Dev-Container bauen, mit Wegwerf-PostgreSQL (neu) starten, Abhängigkeiten aus uv.lock installieren
	$(ENSURE_BUILDER); $(FREE_BUILD_CACHE); $(BUILD) $(LABEL_DEV) $(LABEL_DEV_INPUTS) -t $(DEV_IMAGE) .; \
		status=$$?; $(FREE_BUILD_CACHE); exit $$status
	-docker rm -fv $(DEV_CONTAINER) $(TEST_DB) 2>/dev/null
	-docker network create $(LABEL_DEV) $(TEST_NETWORK) 2>/dev/null
	docker volume create $(LABEL_DEV) $(UV_VOLUME) >/dev/null
	docker run -d --name $(TEST_DB) --network $(TEST_NETWORK) --memory=$(TEST_DB_MEMORY) \
		--security-opt no-new-privileges $(LABEL_DEV) --tmpfs /var/lib/postgresql/data \
		-e POSTGRES_USER=test -e POSTGRES_PASSWORD=test -e POSTGRES_DB=test $(TEST_DB_IMAGE)
	docker run -d --name $(DEV_CONTAINER) --network $(TEST_NETWORK) --memory=$(DEV_MEMORY) \
		--security-opt no-new-privileges $(LABEL_DEV) \
		--user "$$(id -u):$$(id -g)" -e HOME=/tmp -v $(UV_VOLUME):/uv-cache \
		-e TEST_DATABASE_URL=postgresql://test:test@$(TEST_DB):5432/test \
		$(GIT_MOUNT) -v "$(CURDIR)":/app -w /app $(DEV_IMAGE) sleep infinity
	@i=0; until docker exec $(TEST_DB) pg_isready -h 127.0.0.1 -U test -d test -q; do \
		i=$$((i + 1)); [ $$i -lt 60 ] || { echo "Wegwerf-PostgreSQL nicht bereit" >&2; exit 1; }; sleep 1; done
	@before='$(DEV_IMAGE_BEFORE)'; now=$$(docker image inspect -f '{{.Id}}' $(DEV_IMAGE)); \
		if [ -n "$$before" ] && [ "$$before" != "$$now" ]; then \
			docker rmi "$$before" >/dev/null && echo "vorheriges Dev-Image $$before entfernt" \
				|| echo "vorheriges Dev-Image $$before bleibt (noch in Gebrauch)"; \
		fi
	$(UV) sync --locked
	@echo "Dev-Container '$(DEV_CONTAINER)' läuft — weiter mit: make quality"

dev-down: ## Dev-Container und Wegwerf-PostgreSQL entfernen (uvs Cache bleibt)
	-docker rm -fv $(DEV_CONTAINER) $(TEST_DB) 2>/dev/null
	-docker network rm $(TEST_NETWORK) 2>/dev/null

dev-shell: dev-ensure ## Shell im Dev-Container
	docker exec -it $(DEV_CONTAINER) bash
