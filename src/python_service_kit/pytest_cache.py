"""Jeder Test mit Cache im Speicher und in Redis (Zusatz `[cache]`; pytest bringt der Service mit).

    @pytest.fixture(params=CACHE_PLACES)
    def remembered(request: pytest.FixtureRequest) -> CachePlace:
        return empty_cache(request.param, "shop-service")

Beispiele mit Redis tragen den Marker `cache` und brauchen `TEST_CACHE_URL` und `TEST_CACHE_PASSWORD`.
"""

import os
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping

import pytest
import redis

from python_service_kit.cache import Cache, CacheConfig, _MemoryEntries

CACHE_PLACES = [pytest.param("memory"), pytest.param("redis", marks=pytest.mark.cache)]


class CachePlace(ABC):
    """Ein Ablageort des Caches, zu Beginn leer; `environment` führt einen Service dorthin."""

    environment: Mapping[str, str]

    @abstractmethod
    def cache(self) -> Cache:
        """Der Cache eines frisch gestarteten Service, mit allem, was schon abgelegt ist."""

    @abstractmethod
    def entries(self) -> dict[str, float]:
        """Die Namen aller gültigen Einträge und ihre Restdauer in Sekunden."""

    def remaining(self) -> float:
        """Restdauer des einzigen Eintrags in Sekunden."""
        (seconds,) = self.entries().values()
        return seconds

    @abstractmethod
    def let_expire(self) -> None:
        """Alle Einträge laufen jetzt ab."""


class _Memory(CachePlace):
    """Der Speicher des Prozesses; seine Uhr steht, bis die Einträge ablaufen sollen."""

    environment = {"CACHE_LOCATION": "memory"}

    def __init__(self, user: str) -> None:
        self._config = CacheConfig(url="", user=user, password="", in_memory=True)
        self._now = 0.0
        self._shared = _MemoryEntries(self._clock)

    def _clock(self) -> float:
        return self._now

    def cache(self) -> Cache:
        started = Cache(self._config, self._clock)
        started._entries = self._shared
        return started

    def entries(self) -> dict[str, float]:
        lifetimes = {name: until - self._now for name, (_, _, until) in self._shared.stored.items()}
        return {name: seconds for name, seconds in lifetimes.items() if seconds > 0}

    def let_expire(self) -> None:
        self._now += max(self.entries().values(), default=0)


class _Redis(CachePlace):
    """Das Wegwerf-Redis (`make test-integration`)."""

    def __init__(self, user: str) -> None:
        url, password = os.environ["TEST_CACHE_URL"], os.environ["TEST_CACHE_PASSWORD"]
        self.environment = {"CACHE_URL": url, "CACHE_USER": user, "CACHE_PASSWORD": password}
        self._config = CacheConfig(url=url, user=user, password=password)
        self._redis = redis_itself()
        self._redis.flushdb()

    def cache(self) -> Cache:
        return Cache(self._config)

    def entries(self) -> dict[str, float]:
        return {name.decode(): self._redis.pttl(name) / 1000 for name in self._redis.scan_iter()}

    def let_expire(self) -> None:
        for name in self._redis.scan_iter():
            self._redis.pexpire(name, 1)
        while self.entries():
            time.sleep(0.001)


def empty_cache(place: str, user: str) -> CachePlace:
    """Der Ablageort `memory` oder `redis` für diesen Service, geleert."""
    return _Memory(user) if place == "memory" else _Redis(user)


def redis_itself() -> redis.Redis:
    """Das Wegwerf-Redis ohne den Cache des Kits, mit allen Rechten."""
    return redis.Redis.from_url(
        os.environ["TEST_CACHE_URL"], username="default", password=os.environ["TEST_CACHE_PASSWORD"]
    )
