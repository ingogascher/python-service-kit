"""Zugang zum Wegwerf-Redis, eine gestellte Uhr und eine nachgestellte Quelle für die Tests des Caches."""

import os
from collections.abc import Callable
from datetime import timedelta
from threading import Lock

from python_service_kit.cache import CacheConfig, Fresh

USER = "notes-service"
HOUR = timedelta(hours=1)


def config(address: str | None = None) -> CacheConfig:
    """Zugang des Beispiel-Service, auf Wunsch über eine Zwischenstelle."""
    url = os.environ["TEST_CACHE_URL"] if address is None else f"redis://{address}"
    return CacheConfig(url=url, user=USER, password=os.environ["TEST_CACHE_PASSWORD"])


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
