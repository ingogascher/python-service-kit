"""Fragt noch einmal, wenn ein anderes System nicht erreichbar ist: nach 10 und nach weiteren 20 Sekunden.

Nur für Arbeit, auf die niemand wartet, und nur bei dem, der sie angefangen hat: Wiederholten zwei Services
ineinander, würden aus drei Versuchen neun.
"""

import logging
from collections.abc import Collection
from http import HTTPStatus
from http.client import HTTPException

from python_service_kit.clock import Clock
from python_service_kit.http_client import HttpAnswer, HttpRequest, send

_LOG = logging.getLogger(__name__)
# Sekunden vor dem zweiten und vor dem dritten Versuch.
PAUSES = (10.0, 20.0)


class Attempts:
    """Die Versuche einer Arbeit, für alle Systeme, die sie fragt; je Thread ein eigenes Objekt.

    War ein System dreimal nicht zu erreichen, bekommt jede weitere Frage an es nur noch einen Versuch, bis
    `begin` den nächsten Lauf beginnt: Sonst kostete ein längerer Ausfall bei jeder Frage eine halbe Minute.
    """

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._away: set[str] = set()

    def begin(self) -> None:
        """Ein neuer Lauf: Wer im vorigen nicht zu erreichen war, bekommt wieder alle Versuche."""
        self._away.clear()

    def at(self, system: str) -> Turn:
        """Eine neue Frage an dieses System; sein Name steht im Log."""
        return Turn(system, self._clock, self._away)

    def send(self, system: str, request: HttpRequest, *, final: Collection[int] = ()) -> HttpAnswer:
        """Wie `http_client.send`, mit Wiederholung ohne Antwort und bei einem Status ab 500, außer einem aus
        `final` oder mit `Retry-After`: Dann nennt das System seine Frist selbst. Am Ende steht, was der
        letzte Versuch ergab.
        """
        turn = self.at(system)
        while True:
            try:
                answer = send(request)
            except (OSError, HTTPException) as error:
                if not turn.goes_on(type(error).__name__):
                    raise
            else:
                is_away = answer.status >= HTTPStatus.INTERNAL_SERVER_ERROR and answer.status not in final
                names_its_time = "retry-after" in answer.headers
                if not is_away or names_its_time or not turn.goes_on(f"status {answer.status}"):
                    return answer


class Turn:
    """Eine Frage an ein System, mit ihren Versuchen."""

    def __init__(self, system: str, clock: Clock, away: set[str]) -> None:
        self._system = system
        self._clock = clock
        self._away = away
        self._made = 1

    def goes_on(self, reason: str) -> bool:
        """Ob nach diesem Ausfall noch ein Versuch folgt; wartet vorher die Pause ab. `reason` steht im Log
        und nennt nie Inhalt der Anfrage.
        """
        if self._system in self._away or self._made > len(PAUSES):
            self._away.add(self._system)
            return False
        self._clock.wait(PAUSES[self._made - 1])
        self._made += 1
        _LOG.warning(
            "%s is not reachable (%s), attempt %d",
            self._system,
            reason,
            self._made,
            extra={
                "event.name": "attempt.repeated",
                "system": self._system,
                "reason": reason,
                "attempt": self._made,
            },
        )
        return True
