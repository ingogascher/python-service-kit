"""Merkt sich Antworten fremder Quellen in Redis (Zusatz `[cache]`)."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

LONGEST_LIFETIME = timedelta(weeks=1)
FAILURE_LIFETIME = timedelta(seconds=10)
# So lange fragt der Dienst nach einem Ausfall gar nicht erst nach Redis.
PAUSE = timedelta(seconds=30)


class SourceFailed(Exception):
    """Die Quelle wurde gefragt und hat nicht geliefert; `reason` sagt es dem Dienst, etwa `not-found`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class CacheConfig:
    """Zugang eines Service; seine Einträge beginnen mit dem Namen des Benutzers."""

    url: str
    user: str
    password: str


@dataclass(frozen=True)
class Fresh:
    """Was die Quelle geliefert hat und wie lange es gilt, höchstens `LONGEST_LIFETIME`."""

    content: bytes
    lifetime: timedelta


class Cache:
    """Der Zugang eines Service zu Redis. Ohne Redis arbeitet er weiter, er merkt sich nur nichts."""

    def __init__(self, config: CacheConfig, clock: Callable[[], float] = time.monotonic) -> None:
        raise NotImplementedError

    def area(self, name: str, version: int) -> Area:
        """Einträge einer Art; eine höhere Version lässt die bisherigen nicht mehr gelten."""
        raise NotImplementedError


class Area:
    """Einträge einer Art, siehe `Cache.area`."""

    def fetch(self, key: str, load: Callable[[], Fresh]) -> bytes:
        """Der gemerkte Inhalt, sonst der von `load`.

        Wirft `load` `SourceFailed`, gilt das `FAILURE_LIFETIME` lang; andere Ausnahmen werden nicht gemerkt.
        """
        raise NotImplementedError
