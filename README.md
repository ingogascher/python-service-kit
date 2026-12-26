# python-service-kit

Python-Paket `python-service-kit` (Import `python_service_kit`) mit den Bausteinen der Python-Services aus den
Microservice-Projekten von `my-claude-template` — das Python-Gegenstück zu `go-service-kit` und `php-service-kit`.
Bausteine: die Token-Prüfung (`python_service_kit.auth`) mit den Schlüsseln des Auth-Service (`python_service_kit.jwks`)
und ihre FastAPI-Abhängigkeiten (`python_service_kit.fastapi`), dazu der Generator der Übersicht eines Service
(`python_service_kit.overview`). Geplant: Observability (Log-Vertrag), Messaging (pika)
und Vertragshelfer. Lizenz: MIT (`LICENSE`).

Python ≥ 3.14 (das Gate prüft auf 3.15).

## Einbinden

Das Paket liegt nicht auf PyPI; ein Service holt es per uv direkt aus dem Git-Repo, in einer Version `vX.Y.Z`. Mit
dem Zusatz `fastapi` kommt FastAPI für die FastAPI-Abhängigkeiten mit; ohne ihn nur PyJWT (mit Kryptografie):

```sh
uv add "python-service-kit[fastapi] @ git+https://github.com/ingogascher/python-service-kit.git@v0.5.0"
```

Das schreibt in `pyproject.toml`:

```toml
dependencies = [
    "python-service-kit[fastapi] @ git+https://github.com/ingogascher/python-service-kit.git@v0.5.0",
]
```

Ein Service ohne FastAPI (etwa ein Crawler) lässt `[fastapi]` weg. Den Zusatz `overview` bindet ein Service nur unter
seinen Werkzeugen ein (*Übersicht eines Service*).

## Token-Prüfung

`TokenVerifier` prüft das Token des Auth-Service (ein mit EdDSA signiertes JWT) nach denselben Regeln wie `tokencheck`
aus `go-service-kit`, mit zwei Unterschieden: ein Spielraum beim Ablauf, und ein fehlerhafter Eintrag in der Liste der
Schlüssel wird übersprungen, statt die ganze Liste zu verwerfen. Die öffentlichen Schlüssel holt sie selbst vom
Auth-Service, einen fest eingestellten Schlüssel gibt es nicht.

### Einrichten

```python
import os

from python_service_kit.auth import InvalidToken, KeysUnavailable, TokenVerifier

verifier = TokenVerifier.from_env(os.environ)
try:
    user = verifier.verify(token)  # User(id=…, name=…, role=…, session_id=…)
except InvalidToken:
    ...  # abgelehnt
except KeysUnavailable:
    ...  # nicht prüfbar: noch kein Schlüssel des Auth-Service bekannt
```

| Variable | Bedeutung | Vorgabe (fehlt oder leer) |
|---|---|---|
| `AUTH_SERVICE_URL` | Adresse des Auth-Service; die Schlüssel kommen von `/.well-known/jwks.json` darunter | `http://auth-service:8080` |
| `AUTH_TOKEN_ISSUER` | Aussteller der Tokens | `auth-service` |

`from_env` ruft den Auth-Service nicht auf: Der Service startet auch ohne ihn. Je Prozess genügt eine `TokenVerifier`;
Threads dürfen sie sich teilen.

**Schlüssel.** Geholt wird beim ersten Token, danach spätestens nach 5 Minuten neu und bei einer unbekannten
Schlüssel-ID höchstens einmal je Minute; ein neuer Schlüssel des Auth-Service gilt so nach spätestens einer Minute ohne
Neustart. Scheitert das Holen (keine Antwort nach 5 Sekunden, kein brauchbarer Schlüssel), steht eine Warnung im Log,
und die bekannten Schlüssel gelten weiter. Ist keiner bekannt, wirft `verify` `KeysUnavailable` und versucht es
höchstens einmal je Sekunde.

**Benutzer.** `id` aus `sub`, `name`, `role` und `session_id` aus `sid`. `verify` wirft `InvalidToken`, wenn das Token
fehlt, die Signatur nicht passt oder nicht EdDSA ist, die Schlüssel-ID (`kid`) fehlt oder unbekannt ist, der Aussteller
ein anderer ist, `exp`, `iss`, `sub`, `name`, `role` oder `sid` fehlen, `sub` keine kanonische Kennung ist (UUID in
Kleinbuchstaben, nicht die Null-UUID; `is_canonical_id`) oder die Rolle nicht zum Rollensatz gehört. Ein Token, das
höchstens 30 Sekunden abgelaufen ist (`EXPIRY_LEEWAY_SECONDS`), gilt noch — es kann auf dem Weg vom Gateway ablaufen,
erneuern kann nur das Gateway.

Die Module `python_service_kit.auth` und `python_service_kit.jwks` importieren kein FastAPI.

### Eigener Rollensatz

Ohne Angabe gilt `admin`, `user`, `guest` (`DEFAULT_ROLES`). Ein Projekt mit eigenen Rollen nennt denselben Satz wie in
Gateway und Auth-Service; er ersetzt die Vorgabe:

```python
verifier = TokenVerifier.from_env(os.environ, roles=("admin", "editor"))
```

### FastAPI

Mit dem Zusatz `[fastapi]`. Beide Abhängigkeiten prüfen mit der `TokenVerifier`, die der Service beim Einrichten seiner
App in `app.state.verifier` hinterlegt, und liefern den Benutzer: `current_user` für jeden angemeldeten,
`require_roles(…)` nur für die genannten Rollen.

```python
from typing import Annotated

from fastapi import Depends, FastAPI

from python_service_kit.auth import TokenVerifier, User
from python_service_kit.fastapi import current_user, require_roles


def create_app(verifier: TokenVerifier) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.verifier = verifier

    @app.get("/me")
    def me(user: Annotated[User, Depends(current_user)]) -> dict[str, str]:
        return {"id": user.id, "name": user.name, "role": user.role}

    @app.delete("/entries")
    def clear(user: Annotated[User, Depends(require_roles("admin"))]) -> dict[str, str]:
        return {"cleared_by": user.name}

    return app
```

Die drei `None` schalten Schema und Oberflächen von FastAPI ab: Der Vertrag liegt im Vertrags-Repo, eigene Services
liefern keine Oberfläche.

Das Token kommt nur aus dem Header `Authorization: Bearer <token>`, den das Gateway setzt; ein Cookie zählt nicht.

| Antwort | Wann | Inhalt |
|---|---|---|
| 401 | kein `Bearer`-Token, oder es ist abgelehnt | `{"detail": "authentication required"}` |
| 403 | die Rolle des Benutzers ist für den Weg nicht genannt | `{"detail": "role not allowed"}` |
| 503 | noch kein Schlüssel des Auth-Service bekannt | `{"detail": "token keys unavailable"}` |

Das ist die Fehlerform von FastAPI, nicht die des Gateways (`{"error": …}`). Nennt ein Weg nur Rollen außerhalb des
Rollensatzes, antwortet er jedem Angemeldeten mit 403.

## Übersicht eines Service

`python -m python_service_kit.overview` schreibt und prüft die Übersicht eines Service mit FastAPI unter `docs/overview/`:
Zweck, Slices mit Diagramm, Wege mit Zugang, Events, Datenmodell und Tests mit Testverweis. Aufbau und Marken sind
dieselben wie bei den Go-Services (`overview` in `go-service-kit`), die Übersicht des Haupt-Repos liest beide.

| Befehl | Was | Braucht |
|---|---|---|
| `… generate <verzeichnis>` | Übersicht neu schreiben; ohne Änderung bleibt jede Datei gleich | mit Migrationen ein Wegwerf-PostgreSQL unter `TEST_DATABASE_URL`, dessen Benutzer Datenbanken anlegen darf |
| `… check <verzeichnis>` | Exit 1, wenn die eingecheckte Übersicht veraltet ist; noch keine eingecheckt: Exit 0 mit Hinweis | keine Datenbank; ändert keine Datei |

### Einrichten

Der Zusatz `overview` gehört zu den Werkzeugen des Service, nicht in sein Laufzeit-Image:

```toml
[project.optional-dependencies]
dev = [
    "python-service-kit[overview] @ git+https://github.com/ingogascher/python-service-kit.git@v0.5.0",
]
```

Im `Makefile` laufen beide Befehle im Dev-Container, neben dem das Wegwerf-PostgreSQL steht:

```make
OVERVIEW := $(DEV_EXEC) python -m python_service_kit.overview
cs cs-fast: docs-check

docs: dev-ensure ## Übersicht unter docs/overview/ neu erzeugen
	$(OVERVIEW) generate /app

docs-check: dev-ensure ## Übersicht aktuell? Ohne Datenbank (Teil von cs und cs-fast)
	@$(OVERVIEW) check /app
```

Mit Datenbank wartet `dev-up` nach dem Start der Container, bis PostgreSQL bereit ist; sonst scheitert `make docs` direkt
nach einem Neubau:

```make
	@i=0; until docker exec $(TEST_DB) pg_isready -h 127.0.0.1 -U test -d test -q; do \
		i=$$((i + 1)); [ $$i -lt 60 ] || { echo "Wegwerf-Datenbank nicht bereit" >&2; exit 1; }; sleep 1; done
```

Was vom Üblichen abweicht, steht in der `pyproject.toml`:

```toml
[tool.python-service-kit.overview]
name = "user-data-service"               # Name in den Verträgen, wenn er nicht [project] name ist
app = "app:create_app"                   # die FastAPI-App oder die Funktion, die sie baut (Vorgabe: main:app)
migrations-table = "schema_migration"    # Tabelle der Migrations-Buchhaltung (Vorgabe: schema_migrations)
```

Die App wird geladen, aber nie gestartet. Eine Funktion bekommt für jeden Parameter ohne Vorgabe einen Platzhalter; sie
passt besser als ein Modul, das beim Laden die Umgebung liest oder eine Verbindung öffnet.

### Woher die Angaben kommen

| Angabe | Quelle | Fehlt sie |
|---|---|---|
| Zweck | `description` in `pyproject.toml` | „Lücke: keine Beschreibung“ |
| Slices | Pakete unter `features/` (in `src/`, wenn es das gibt), je der erste Satz des Docstrings in `__init__.py` | „Lücke: kein Paketkommentar“ |
| Wege | die geladene App, ohne `/healthz`, gemountete Anwendungen und WebSockets; Beschreibung aus `schemas/schemas/http/<name>.openapi.yaml` | „Lücke: nicht im Vertrag“ |
| Zugang | `require_roles` (die Rollen) und `current_user` („angemeldet“) am Weg, an seinem Router oder in einer Abhängigkeit | „ohne eigene Prüfung“ |
| Events | `schemas/schemas/event-registry.yaml`, Felder aus `events/<event>.schema.json`; ein Slice nutzt ein Event, dessen Name in seinem Code oder in gemeinsam genutztem Code steht, den er aufruft | „Lücke: kein Schema“ |
| Tabellen eines Slice | Namen der Tabellen aus den Migrationen in den Zeichenketten seines Codes und des gemeinsam genutzten, den er aufruft (Näherung) | „keine“ |
| Datenmodell | die `.sql`-Dateien in `migrations/`, der Reihe nach auf eine frische Datenbank angewandt, die danach wieder verschwindet | „keine Datenbank“ |
| Tests | pytest-Tests mit `NNN TC-###` im Test oder im Kommentar darüber oder `tc_NNN_###` im Namen | „keine“ |

Ein Datenobjekt ist eine Klasse mit der Zeile `# overview:data` unmittelbar darüber, bei Dekoratoren über dem ersten; die
Tabelle zeigt ihre eigenen Felder mit Typ, keine geerbten:

```python
# overview:data
class SavedSearch(BaseModel):
    id: str
    name: str
```

## Quality Gate

Alles läuft im Dev-Container (`make dev-up` baut ihn und installiert die Abhängigkeiten aus `uv.lock` nach `.venv/`,
startet daneben ein Wegwerf-PostgreSQL; `make dev-down` entfernt beide), nie mit lokalem Python.

| Befehl | Was |
|---|---|
| `make quality` | komplettes Gate: cs → audit → tests — vor jedem Push und jedem Tag |
| `make quality-ci` | dasselbe Gate wie in der CI: veraltete Abhängigkeiten warnen nur |
| `make cs-fast` | schnelle Prüfung ohne Typprüfung und Tests (lint, complexity, duplication) |
| `make test-namen` | Namen je Clone: alles, was `make` anlegt, trägt die Kennung des Clones (ohne Container) |
| `make format` | Lint-Befunde und Format korrigieren (ruff) |
| `make lock` | `uv.lock` nach einer Änderung an `pyproject.toml` nachziehen (bei laufendem Dev-Container) |
| `make update` | alle Abhängigkeiten auf die neuesten erlaubten Versionen heben |
| `make help` | alle Ziele |

Die Schritte: `lint` (ruff check und format, `uv lock --check`, hadolint), `typecheck` (mypy strict), `complexity`
(xenon), `dead-code` (vulture), `duplication` (pylint duplicate-code), `deps-audit` (pip-audit über `uv.lock`),
`secrets` (gitleaks über die Historie), `outdated` (`scripts/outdated.sh`: neuere Versionen ab sieben Tagen Alter),
`test-unit` (pytest mit Abdeckung), `test-integration` (pytest gegen das Wegwerf-PostgreSQL), `coverage` (Untergrenze
`fail_under` in `pyproject.toml`). `architecture`, `policy`, `test-contract` und `test-e2e` entfallen vorerst; `make`
nennt je den Grund.

Ändert sich `pyproject.toml`, scheitert `make dev-up` an `uv sync --locked`, bis `make lock` `uv.lock` nachgezogen
hat; danach baut das nächste `make quality` den Dev-Container neu.

Die CI (`.github/workflows/ci.yml`) fährt `make quality-ci` beim Versions-Tag (`v*`) und von Hand.
