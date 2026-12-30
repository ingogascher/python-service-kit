"""Die Zeit, wie ein Service sie sieht: Tests stellen die Uhr, sein Ende beendet jedes Warten."""

import time
from datetime import UTC, datetime
from threading import Event
from typing import Protocol


class Stopped(Exception):
    """Der Service endet; was gerade läuft, hört ohne Spuren auf."""


class Clock(Protocol):
    """Die Zeit und der einzige Weg zu warten."""

    def now(self) -> datetime:
        """Die Tageszeit in UTC, für alles, was gespeichert wird."""

    def monotonic(self) -> float:
        """Sekunden, um Abstände zu messen."""

    def wait(self, seconds: float) -> None:
        """Wartet so lange; wirft `Stopped`, sobald der Service endet, auch wenn es nichts zu warten gibt."""


class SystemClock:
    """Die echte Zeit; `stop` beendet jedes Warten, auch das laufende."""

    def __init__(self) -> None:
        self._stopped = Event()

    def now(self) -> datetime:
        """Die Tageszeit in UTC."""
        return datetime.now(UTC)

    def monotonic(self) -> float:
        """Sekunden seit irgendeinem Zeitpunkt."""
        return time.monotonic()

    def wait(self, seconds: float) -> None:
        """Wartet so lange oder bis `stop`."""
        if self._stopped.wait(seconds):
            raise Stopped

    def stop(self) -> None:
        """Ab jetzt wirft jedes Warten `Stopped`."""
        self._stopped.set()
