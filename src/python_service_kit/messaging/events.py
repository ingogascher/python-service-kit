"""Was gesendet und empfangen wird: Event, Zustellung, Namen des Aufbaus und Plan der Versuche."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from pydantic import BaseModel

EVENTS_EXCHANGE = "events"
RETRY_EXCHANGE = "events.retry"


class Unreadable(Exception):
    """Ein Event ist nicht lesbar oder folgt seinem Vertrag nicht: ohne weiteren Versuch in die
    Fehler-Warteschlange.

    Die Meldung steht im Log und nennt nie den Inhalt.
    """


@dataclass(frozen=True)
class Event:
    """Ein Event, wie es gespeichert und gesendet wird; `new_event` baut eines."""

    id: UUID
    name: str
    occurred_at: datetime
    body: bytes
    trace: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Delivery:
    """Eine Zustellung beim Empfänger; `attempt` zählt dessen Versuche ab 1."""

    id: str
    name: str
    occurred_at: datetime | None
    attempt: int
    body: bytes


type Handler = Callable[[Delivery], None]


def new_event(name: str, payload: BaseModel | Mapping[str, object]) -> Event:
    """Ein Event mit neuer Kennung, jetzt entstanden, im Trace des laufenden Aufrufs."""
    raise NotImplementedError("new_event")


def typed[P: BaseModel](model: type[P], handle: Callable[[Delivery, P], None]) -> Handler:
    """Ein Handler, der den Inhalt als `model` liest: Unbekannte Felder zählen nicht, alles andere ist
    unlesbar.
    """

    raise NotImplementedError("typed")


@dataclass(frozen=True)
class RetryPlan:
    """Wann ein gescheitertes Event erneut kommt: erst nach `first`, dann nach jeweils doppelter Zeit.

    `rabbitmq-setup` baut die Warteschlangen für die Vorgabe: Ein eigener Plan darf kürzer warten, nicht
    länger, und höchstens so oft versuchen.
    """

    first: timedelta = timedelta(seconds=30)
    attempts: int = 5

    def delay(self, attempt: int) -> timedelta | None:
        """Die Wartezeit vor diesem Versuch (ab 2); None, wenn es ihn nicht mehr gibt."""
        raise NotImplementedError("delay")


def queue_name(service: str, event: str) -> str:
    """Die Warteschlange eines Empfängers für ein Event."""
    raise NotImplementedError("queue_name")


def wait_queue_name(service: str, event: str, attempt: int) -> str:
    """Wo ein Event vor diesem Versuch wartet."""
    raise NotImplementedError("wait_queue_name")
