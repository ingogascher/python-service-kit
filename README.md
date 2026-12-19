# python-service-kit

Python-Paket `python-service-kit` (Import `python_service_kit`) mit den Bausteinen der Python-Services aus den
Microservice-Projekten von `my-claude-template` — das Python-Gegenstück zu `go-service-kit` und `php-service-kit`.
Geplant: Observability (Log-Vertrag), Token-Prüfung über JWKS, Messaging (pika) und Vertragshelfer. Bisher steht nur
das Gerüst: das Paket ohne eigene Bausteine. Lizenz: MIT (`LICENSE`).

Python ≥ 3.14 (das Gate prüft auf 3.15).

## Einbinden

Das Paket liegt nicht auf PyPI; ein Service holt es per uv direkt aus dem Git-Repo, in einer Version `vX.Y.Z`:

```sh
uv add "python-service-kit @ git+https://github.com/ingogascher/python-service-kit.git@v0.1.1"
```

Das schreibt in `pyproject.toml`:

```toml
dependencies = [
    "python-service-kit @ git+https://github.com/ingogascher/python-service-kit.git@v0.1.1",
]
```

## Quality Gate

Alles läuft im Dev-Container (`make dev-up` baut ihn und installiert die Abhängigkeiten aus `uv.lock` nach `.venv/`,
`make dev-down` entfernt ihn), nie mit lokalem Python.

| Befehl | Was |
|---|---|
| `make quality` | komplettes Gate: cs → audit → tests — vor jedem Push und jedem Tag |
| `make quality-ci` | dasselbe Gate wie in der CI: veraltete Abhängigkeiten warnen nur |
| `make cs-fast` | schnelle Prüfung ohne Typprüfung und Tests (lint, complexity, duplication) |
| `make format` | Lint-Befunde und Format korrigieren (ruff) |
| `make lock` | `uv.lock` nach einer Änderung an `pyproject.toml` nachziehen (bei laufendem Dev-Container) |
| `make update` | alle Abhängigkeiten auf die neuesten erlaubten Versionen heben |
| `make help` | alle Ziele |

Die Schritte: `lint` (ruff check und format, `uv lock --check`, hadolint), `typecheck` (mypy strict), `complexity`
(xenon), `dead-code` (vulture), `duplication` (pylint duplicate-code), `deps-audit` (pip-audit über `uv.lock`),
`secrets` (gitleaks über die Historie), `outdated` (`uv tree --outdated`), `test-unit` (pytest mit Abdeckung),
`coverage` (Untergrenze `fail_under` in `pyproject.toml`). `architecture`, `policy`, `test-integration`,
`test-contract` und `test-e2e` entfallen vorerst; `make` nennt je den Grund.

Ändert sich `pyproject.toml`, scheitert `make dev-up` an `uv sync --locked`, bis `make lock` `uv.lock` nachgezogen
hat; danach baut das nächste `make quality` den Dev-Container neu.

Die CI (`.github/workflows/ci.yml`) fährt `make quality-ci` beim Versions-Tag (`v*`) und von Hand.
