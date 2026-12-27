"""Testdaten eines Service (Zusatz `[database]`): nur in `dev` und `test`, wiederholbar und immer gleich."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from random import Random
from uuid import UUID

from python_service_kit.database import Connection


class SeedingRefused(Exception):
    """Die Umgebung erlaubt keine Testdaten; geschrieben wurde nichts."""


@dataclass(frozen=True)
class Seed:
    """Womit ein Lauf seine Daten baut: Zwei Läufe mit demselben Bezugsdatum bauen dieselben."""

    connection: Connection
    reference: datetime
    random: Random

    def id(self, name: str) -> UUID:
        """Die feste Kennung zu einem Namen."""
        raise NotImplementedError("id")

    def ago(self, distance: timedelta) -> datetime:
        """Ein Zeitpunkt so lange vor dem Bezugsdatum."""
        raise NotImplementedError("ago")


def fill(url: str, env: Mapping[str, str], reference: datetime, write: Callable[[Seed], None]) -> None:
    """Schreibt die Testdaten in einer Transaktion, wenn die Umgebung `dev` oder `test` ist."""
    raise NotImplementedError("fill")


def require_seedable(env: Mapping[str, str]) -> None:
    """Wirft `SeedingRefused` außerhalb von `dev` und `test`.

    `DEPLOYMENT_ENVIRONMENT_NAME` muss es sagen, und `OTEL_RESOURCE_ATTRIBUTES` darf nichts anderes nennen.
    """
    raise NotImplementedError("require_seedable")
