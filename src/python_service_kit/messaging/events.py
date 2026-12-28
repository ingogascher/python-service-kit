"""Was gesendet und empfangen wird: Event, Zustellung, Namen des Aufbaus und Plan der Versuche."""

import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from opentelemetry import propagate
from pydantic import BaseModel, ValidationError
from pydantic.errors import PydanticInvalidForJsonSchema

EVENTS_EXCHANGE = "events"
RETRY_EXCHANGE = "events.retry"


class Unreadable(Exception):
    """Ein Event ist nicht lesbar oder folgt seinem Vertrag nicht: ohne weiteren Versuch in die
    Fehler-Warteschlange.

    Die Meldung steht im Log und nennt nie den Inhalt.
    """


class Event(BaseModel, frozen=True, hide_input_in_errors=True):
    """Ein Event, wie es gespeichert und gesendet wird; `new_event` baut eines."""

    id: UUID
    name: str
    occurred_at: datetime
    body: bytes
    trace: Mapping[str, str] = {}


class Delivery(BaseModel, frozen=True, hide_input_in_errors=True):
    """Eine Zustellung beim Empfänger; `attempt` zählt dessen Versuche ab 1."""

    id: str
    name: str
    occurred_at: datetime | None
    attempt: int
    body: bytes


type Handler = Callable[[Delivery], None]


def new_event(name: str, payload: BaseModel | Mapping[str, object]) -> Event:
    """Ein Event mit neuer Kennung, jetzt entstanden, im Trace des laufenden Aufrufs.

    Ein Feld ohne Wert (`None`) fehlt im Inhalt; verlangt der Vertrag dort `null`, den Inhalt als Mapping
    übergeben.
    """
    trace: dict[str, str] = {}
    propagate.inject(trace)
    if isinstance(payload, BaseModel):
        body = payload.model_dump_json(by_alias=True, exclude_none=True)
    else:
        body = json.dumps(payload, ensure_ascii=False)
    return Event(id=uuid4(), name=name, occurred_at=datetime.now(UTC), body=body.encode(), trace=trace)


def typed[P: BaseModel](model: type[P], handle: Callable[[Delivery, P], None]) -> Handler:
    """Ein Handler, der den Inhalt als `model` liest: Unbekannte Felder zählen nicht, alles andere ist
    unlesbar.
    """

    fields = _field_names(model)

    def read_and_handle(delivery: Delivery) -> None:
        try:
            payload = model.model_validate_json(delivery.body, strict=True)
        except ValidationError as error:
            raise Unreadable(_places(error, fields)) from None
        handle(delivery, payload)

    return read_and_handle


def _field_names(model: type[BaseModel]) -> frozenset[str]:
    """Die Namen aller Felder, auch der eingebetteten, wie sie im Inhalt stehen."""
    try:
        schema = model.model_json_schema()
    except PydanticInvalidForJsonSchema:  # lesbar, aber nicht beschreibbar: dann heißt jede Stelle `*`
        return frozenset()
    parts = (schema, *schema.get("$defs", {}).values())
    return frozenset(name for part in parts for name in part.get("properties", {}))


def _places(error: ValidationError, fields: frozenset[str]) -> str:
    """Welche Stellen warum nicht passen, ohne ihre Werte; ein Name, den nicht das Modell vergibt, ist Inhalt
    und wird zu `*`.
    """
    problems = error.errors(include_url=False, include_context=False, include_input=False)
    places = (".".join(_step(step, fields) for step in problem["loc"]) or "body" for problem in problems)
    return ", ".join(f"{place}: {problem['type']}" for place, problem in zip(places, problems, strict=True))


def _step(step: int | str, fields: frozenset[str]) -> str:
    return str(step) if isinstance(step, int) or step in fields else "*"


class RetryPlan(BaseModel, frozen=True):
    """Wann ein gescheitertes Event erneut kommt: erst nach `first`, dann nach jeweils doppelter Zeit.

    `rabbitmq-setup` baut die Warteschlangen für die Vorgabe: Ein eigener Plan darf kürzer warten, nicht
    länger, und höchstens so oft versuchen.
    """

    first: timedelta = timedelta(seconds=30)
    attempts: int = 5

    def delay(self, attempt: int) -> timedelta | None:
        """Die Wartezeit vor diesem Versuch (ab 2); None, wenn es ihn nicht mehr gibt."""
        return self.first * 2 ** (attempt - 2) if attempt <= self.attempts else None


def queue_name(service: str, event: str) -> str:
    """Die Warteschlange eines Empfängers für ein Event."""
    return f"{service}.{event}"


def wait_queue_name(service: str, event: str, attempt: int) -> str:
    """Wo ein Event vor diesem Versuch wartet."""
    return f"{queue_name(service, event)}.wait.{attempt}"
