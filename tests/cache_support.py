"""Wegwerf-Redis und nachgestellte Quelle für die Tests des Caches (`make test-integration`)."""

import os
import time
from collections.abc import Callable
from datetime import timedelta
from threading import Lock

import redis

from python_service_kit.cache import CacheConfig, Fresh

USER = "notes-service"
HOUR = timedelta(hours=1)


def config(address: str | None = None) -> CacheConfig:
    """Zugang des Beispiel-Service, auf Wunsch über eine Zwischenstelle."""
    url = os.environ["TEST_CACHE_URL"] if address is None else f"redis://{address}"
    return CacheConfig(url, USER, os.environ["TEST_CACHE_PASSWORD"])


def redis_itself() -> redis.Redis:
    """Redis ohne das Kit, mit allen Rechten."""
    return redis.Redis.from_url(
        os.environ["TEST_CACHE_URL"], username="default", password=os.environ["TEST_CACHE_PASSWORD"]
    )


def entries() -> list[bytes]:
    """Die Namen aller Einträge."""
    return sorted(redis_itself().scan_iter())


def remaining() -> float:
    """Restdauer des einzigen Eintrags in Sekunden."""
    (name,) = entries()
    return float(redis_itself().pttl(name)) / 1000


def let_expire() -> None:
    """Der einzige Eintrag läuft jetzt ab."""
    (name,) = entries()
    redis_itself().pexpire(name, 1)
    time.sleep(0.01)
    assert entries() == []


class Clock:
    """Eine gestellte Uhr."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Source:
    """Eine Quelle, die zählt, wie oft sie gefragt wird."""

    def __init__(self, content: bytes = b"new", lifetime: timedelta = HOUR) -> None:
        self.requests = 0
        self.failure: Exception | None = None
        self.before_answer: Callable[[], object] = lambda: None
        self._fresh = content, lifetime
        self._lock = Lock()

    def load(self) -> Fresh:
        """Eine Anfrage an die Quelle."""
        with self._lock:
            self.requests += 1
        self.before_answer()
        if self.failure is not None:
            raise self.failure
        return Fresh(*self._fresh)
