# python-service-kit

Python-Paket `python-service-kit` (Import `python_service_kit`) mit den Bausteinen der Python-Services aus den
Microservice-Projekten von `my-claude-template` — das Python-Gegenstück zu `go-service-kit` und `php-service-kit`.
Bausteine: die Token-Prüfung (`python_service_kit.auth`) und ihre FastAPI-Abhängigkeit (`python_service_kit.fastapi`).
Geplant: Observability (Log-Vertrag), Schlüssel über JWKS, Messaging (pika) und Vertragshelfer. Lizenz: MIT (`LICENSE`).

Python ≥ 3.14 (das Gate prüft auf 3.15).

## Einbinden

Das Paket liegt nicht auf PyPI; ein Service holt es per uv direkt aus dem Git-Repo, in einer Version `vX.Y.Z`. Mit
dem Zusatz `fastapi` kommt FastAPI für die FastAPI-Abhängigkeit mit; ohne ihn nur PyJWT (mit Kryptografie):

```sh
uv add "python-service-kit[fastapi] @ git+https://github.com/ingogascher/python-service-kit.git@v0.2.0"
```

Das schreibt in `pyproject.toml`:

```toml
dependencies = [
    "python-service-kit[fastapi] @ git+https://github.com/ingogascher/python-service-kit.git@v0.2.0",
]
```

Ein Service ohne FastAPI (etwa ein Crawler) lässt `[fastapi]` weg.

## Token-Prüfung

`TokenVerifier` prüft das Token des Auth-Service: ein mit EdDSA (Ed25519) signiertes JWT mit `exp`, `iss` und `sub`.
Eingestellt wird sie mit dem öffentlichen Schlüssel des Auth-Service (Base64, DER — aus der Umgebung des Service, kein
Aufruf des Auth-Service) und dem Aussteller. Ist der Schlüssel kein Base64, kein DER oder kein Ed25519-Schlüssel,
scheitert schon das Einrichten mit `ValueError`.

```python
import os

from python_service_kit.auth import InvalidToken, TokenVerifier

verifier = TokenVerifier(os.environ["AUTH_JWT_PUBLIC_KEY"], os.environ["AUTH_JWT_ISSUER"])
try:
    user = verifier.verify(token)  # User(id=…, name=…)
except InvalidToken:
    ...  # abgelehnt
```

`verify` liefert den Benutzer: `id` aus `sub`, `name` aus `name`. Es wirft `InvalidToken`, wenn das Token fehlt, die
Signatur nicht passt, es nicht mit EdDSA signiert ist, der Aussteller ein anderer ist, `exp`, `iss` oder `sub` fehlen,
`sub` keine kanonische Kennung ist (UUID in Kleinbuchstaben, nicht die Null-UUID; `is_canonical_id`) oder `name`
fehlt oder leer ist. Ein Token, das höchstens 30 Sekunden abgelaufen ist (`EXPIRY_LEEWAY_SECONDS`), gilt noch — es
kann auf dem Weg vom Gateway ablaufen, erneuern kann nur das Gateway.

Das Modul `python_service_kit.auth` importiert kein FastAPI.

### FastAPI

Mit dem Zusatz `[fastapi]`: `current_user` ist eine FastAPI-Abhängigkeit, die den Benutzer der Anfrage aus dem Cookie
`auth_token` (`TOKEN_COOKIE`) liefert und sonst mit 401 antwortet. Sie prüft mit der `TokenVerifier`, die der
Service beim Einrichten seiner App in `app.state.verifier` hinterlegt:

```python
from typing import Annotated

from fastapi import Depends, FastAPI

from python_service_kit.auth import TokenVerifier, User
from python_service_kit.fastapi import current_user


def create_app(verifier: TokenVerifier) -> FastAPI:
    app = FastAPI()
    app.state.verifier = verifier

    @app.get("/me")
    def me(user: Annotated[User, Depends(current_user)]) -> dict[str, str]:
        return {"id": user.id, "name": user.name}

    return app
```

## Quality Gate

Alles läuft im Dev-Container (`make dev-up` baut ihn und installiert die Abhängigkeiten aus `uv.lock` nach `.venv/`,
`make dev-down` entfernt ihn), nie mit lokalem Python.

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
`secrets` (gitleaks über die Historie), `outdated` (`uv tree --outdated`), `test-unit` (pytest mit Abdeckung),
`coverage` (Untergrenze `fail_under` in `pyproject.toml`). `architecture`, `policy`, `test-integration`,
`test-contract` und `test-e2e` entfallen vorerst; `make` nennt je den Grund.

Ändert sich `pyproject.toml`, scheitert `make dev-up` an `uv sync --locked`, bis `make lock` `uv.lock` nachgezogen
hat; danach baut das nächste `make quality` den Dev-Container neu.

Die CI (`.github/workflows/ci.yml`) fährt `make quality-ci` beim Versions-Tag (`v*`) und von Hand.
