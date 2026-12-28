"""Wo der Cache liegt (Redis oder Speicher) und eine nachgestellte Quelle für die Tests des Caches."""

import os
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import timedelta
from threading import Lock

import redis

from python_service_kit.cache import Cache, CacheConfig, Fresh, _MemoryEntries

USER = "notes-service"
HOUR = timedelta(hours=1)


def config(address: str | None = None) -> CacheConfig:
    """Zugang des Beispiel-Service, auf Wunsch über eine Zwischenstelle."""
    url = os.environ["TEST_CACHE_URL"] if address is None else f"redis://{address}"
    return CacheConfig(url=url, user=USER, password=os.environ["TEST_CACHE_PASSWORD"])


def redis_itself() -> redis.Redis:
    """Redis ohne das Kit, mit allen Rechten."""
    return redis.Redis.from_url(
        os.environ["TEST_CACHE_URL"], username="default", password=os.environ["TEST_CACHE_PASSWORD"]
    )


class Clock:
    """Eine gestellte Uhr."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Place(ABC):
    """Ein Ablageort des Caches, zu Beginn leer."""

    @abstractmethod
    def cache(self) -> Cache:
        """Der Cache eines frisch gestarteten Service, mit allem, was schon abgelegt ist."""

    @abstractmethod
    def entries(self) -> list[bytes]:
        """Die Namen aller Einträge."""

    @abstractmethod
    def remaining(self) -> float:
        """Restdauer des einzigen Eintrags in Sekunden."""

    @abstractmethod
    def let_expire(self) -> None:
        """Der einzige Eintrag läuft jetzt ab."""


class RedisPlace(Place):
    """Das Wegwerf-Redis (`make test-integration`)."""

    def __init__(self) -> None:
        redis_itself().flushall()

    def cache(self) -> Cache:
        return Cache(config())

    def entries(self) -> list[bytes]:
        return sorted(redis_itself().scan_iter())

    def remaining(self) -> float:
        (name,) = self.entries()
        return float(redis_itself().pttl(name)) / 1000

    def let_expire(self) -> None:
        (name,) = self.entries()
        redis_itself().pexpire(name, 1)
        time.sleep(0.01)
        assert self.entries() == []


class MemoryPlace(Place):
    """Der Speicher des Prozesses, mit gestellter Uhr."""

    def __init__(self) -> None:
        self._clock = Clock()
        self._shared = _MemoryEntries(self._clock)

    def cache(self) -> Cache:
        started = Cache(CacheConfig(url="", user=USER, password="", in_memory=True), self._clock)
        started._entries = self._shared
        return started

    def _lifetimes(self) -> dict[str, float]:
        """Die Restdauer jedes gültigen Eintrags in Sekunden."""
        now = self._clock.now
        return {name: until - now for name, (_, _, until) in self._shared.stored.items() if until > now}

    def entries(self) -> list[bytes]:
        return sorted(name.encode() for name in self._lifetimes())

    def remaining(self) -> float:
        (seconds,) = self._lifetimes().values()
        return seconds

    def let_expire(self) -> None:
        self._clock.now += self.remaining()


class Source:
    """Eine Quelle, die zählt, wie oft sie gefragt wird."""

    def __init__(self, content: bytes = b"new", lifetime: timedelta = HOUR) -> None:
        self.requests = 0
        self.failure: Exception | None = None
        self.before_answer: Callable[[], object] = lambda: None
        self._content, self._lifetime = content, lifetime
        self._lock = Lock()

    def load(self) -> Fresh:
        """Eine Anfrage an die Quelle."""
        with self._lock:
            self.requests += 1
        self.before_answer()
        if self.failure is not None:
            raise self.failure
        return Fresh(content=self._content, lifetime=self._lifetime)
