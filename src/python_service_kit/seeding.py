"""Testdaten eines Service (Zusatz `[database]`): nur in `dev` und `test`, wiederholbar und immer gleich."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from random import Random
from uuid import UUID, uuid5

import psycopg

from python_service_kit.database import Connection

_NAMESPACE = UUID("6f1c7a52-2f5e-4d0b-9a3c-8f7d1b0e4c21")
_ENVIRONMENTS = ("dev", "test")
_SEED = 20260101


class SeedingRefused(Exception):
    """Die Umgebung erlaubt keine Testdaten; geschrieben wurde nichts."""


@dataclass(frozen=True)
class Seed:
    """Womit ein Lauf seine Daten baut: Zwei Läufe mit demselben Bezugsdatum bauen dieselben."""

    connection: Connection
    reference: datetime
    random: Random = field(default_factory=lambda: Random(_SEED))  # noqa: S311 — Testdaten, kein Geheimnis

    def id(self, name: str) -> UUID:
        """Die feste Kennung zu einem Namen."""
        return uuid5(_NAMESPACE, name)

    def ago(self, distance: timedelta) -> datetime:
        """Ein Zeitpunkt so lange vor dem Bezugsdatum."""
        return self.reference - distance


def fill(url: str, env: Mapping[str, str], reference: datetime, write: Callable[[Seed], None]) -> None:
    """Schreibt die Testdaten in einer Transaktion, wenn die Umgebung `dev` oder `test` ist."""
    require_seedable(env)
    with psycopg.connect(url) as connection:
        write(Seed(connection, reference))


def require_seedable(env: Mapping[str, str]) -> None:
    """Wirft `SeedingRefused` außerhalb von `dev` und `test`.

    `DEPLOYMENT_ENVIRONMENT_NAME` muss es sagen, und `OTEL_RESOURCE_ATTRIBUTES` darf nichts anderes nennen.
    """
    named = [env.get("DEPLOYMENT_ENVIRONMENT_NAME", "")]
    for pair in env.get("OTEL_RESOURCE_ATTRIBUTES", "").split(","):
        key, _, value = pair.partition("=")
        if key.strip() == "deployment.environment.name":
            named.append(value.strip())
    if any(name not in _ENVIRONMENTS for name in named):
        raise SeedingRefused("test data only with DEPLOYMENT_ENVIRONMENT_NAME dev or test; nothing written")
