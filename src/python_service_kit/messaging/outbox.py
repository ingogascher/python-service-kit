"""Events, die zu einer Änderung in der Datenbank gehören (Zusätze `[messaging,database]`).

`add` speichert ein Event in der Transaktion der Änderung, `OutboxSender` sendet es danach mindestens einmal.
Jeder sendende Service hat beide Tabellen in seinen Migrationen, die zweite mit ihrer einen Zeile:

    op.create_table(
        "event_outbox",
        sa.Column("position", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", sa.JSON(), nullable=False),
        sa.Column("trace", sa.JSON(), nullable=False),
    )
    sender = op.create_table("event_outbox_sender", sa.Column("id", sa.Integer(), primary_key=True))
    op.bulk_insert(sender, [{"id": 1}])
"""

import json
import logging
from datetime import datetime
from uuid import UUID

import pika
from opentelemetry import propagate, trace
from pika.exceptions import AMQPError
from pydantic import AwareDatetime, BaseModel, JsonValue
from sqlalchemy import JSON, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from python_service_kit.database import Database, Transaction, UtcDateTime
from python_service_kit.messaging.connection import ConnectionThread, RabbitConfig
from python_service_kit.messaging.events import EVENTS_EXCHANGE, Event
from python_service_kit.messaging.publisher import Publisher
from python_service_kit.repository import Repository

_LOG = logging.getLogger(__name__)
_TRACER = trace.get_tracer(__name__)
_BATCH = 100
_SENDER = 1


class _Base(DeclarativeBase):
    """Die Tabellen des Kits in der Datenbank eines Service."""


class _WaitingRow(_Base):
    __tablename__ = "event_outbox"

    position: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    id: Mapped[UUID] = mapped_column(unique=True)
    name: Mapped[str]
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime)
    body: Mapped[JsonValue] = mapped_column(JSON)
    trace: Mapped[dict[str, str]] = mapped_column(JSON)


class _SenderRow(_Base):
    """Wer diese Zeile gesperrt hat, sendet: Zwei zugleich brächten die Reihenfolge durcheinander."""

    __tablename__ = "event_outbox_sender"

    id: Mapped[int] = mapped_column(primary_key=True)


class _Waiting(BaseModel, frozen=True, hide_input_in_errors=True):
    """Ein gespeichertes Event an seiner Stelle in der Reihe."""

    position: int
    id: UUID
    name: str
    occurred_at: AwareDatetime
    body: JsonValue
    trace: dict[str, str]

    def event(self) -> Event:
        """Das Event, wie es hinausgeht."""
        body = json.dumps(self.body, ensure_ascii=False).encode()
        return Event(id=self.id, name=self.name, occurred_at=self.occurred_at, body=body, trace=self.trace)


class _Outbox(Repository[_WaitingRow, _Waiting, int]):
    """Die wartenden Events."""

    table = _WaitingRow
    model = _Waiting

    def append(self, event: Event) -> None:
        """Stellt das Event hinten an; die Stelle vergibt die Datenbank."""
        self._session.add(
            _WaitingRow(
                id=event.id,
                name=event.name,
                occurred_at=event.occurred_at,
                body=json.loads(event.body),
                trace=dict(event.trace),
            )
        )
        self._session.flush()

    def oldest(self, count: int) -> list[_Waiting]:
        """Die ältesten, höchstens so viele, das älteste zuerst."""
        found = self._session.scalars(select(_WaitingRow).order_by(_WaitingRow.position).limit(count))
        return [self._model_of(row) for row in found]

    def reserve_sending(self) -> bool:
        """Ob diese Transaktion ab jetzt allein senden darf."""
        free = select(_SenderRow).where(_SenderRow.id == _SENDER).with_for_update(skip_locked=True)
        if self._session.scalars(free).one_or_none() is not None:
            return True
        if self._session.get(_SenderRow, _SENDER) is None:
            raise MissingSenderRow("event_outbox_sender has no row; the migration of the outbox creates it")
        return False


class MissingSenderRow(Exception):
    """Die Migration des Service hat die Sperrzeile nicht angelegt: Kein Event ginge je hinaus."""


def add(session: Transaction, event: Event) -> None:
    """Speichert das Event in der laufenden Transaktion; gesendet wird es erst, wenn sie bestätigt ist."""
    _Outbox(session).append(event)


class OutboxSender(ConnectionThread):
    """Sendet die gespeicherten Events in ihrer Reihenfolge; jedes verschwindet erst nach der Bestätigung.

    `wake` nach dem Bestätigen einer Transaktion sendet sofort statt nach `retry_interval`.
    """

    transient = (*ConnectionThread.transient, SQLAlchemyError)

    def __init__(self, database: Database, config: RabbitConfig) -> None:
        super().__init__(config, "outbox-sender")
        self._database = database

    def _serve(self, connection: pika.Connection) -> None:
        publisher = Publisher(connection)
        while not self._stopped.is_set():
            if self._send_batch(publisher) < _BATCH:
                self._pause(connection, self._config.retry_interval.total_seconds())

    def _send_batch(self, publisher: Publisher) -> int:
        """Sendet die ältesten Events und nennt ihre Zahl; Bestätigtes ist gelöscht, auch wenn ein späteres
        scheitert.
        """
        with self._database.transaction() as session:
            outbox = _Outbox(session)
            if not outbox.reserve_sending():
                return 0
            waiting = outbox.oldest(_BATCH)
            failure: AMQPError | None = None
            for stored in waiting:
                failure = self._send(publisher, stored.event())
                if failure is not None:
                    break
                outbox.delete(stored.position)
        if failure is not None:
            raise failure
        return len(waiting)

    def _send(self, publisher: Publisher, event: Event) -> AMQPError | None:
        """Sendet ein Event und wartet auf die Bestätigung; sonst der Fehler, mit Name und Kennung im Log."""
        with _TRACER.start_as_current_span(
            f"send {event.name}",
            context=propagate.extract(event.trace),
            kind=trace.SpanKind.PRODUCER,
            attributes=_span_attributes(event),
        ) as span:
            headers: dict[str, str] = {}
            propagate.inject(headers)
            try:
                publisher.publish(
                    EVENTS_EXCHANGE, event.name, event.body, _properties(event, self._config.user, headers)
                )
            except AMQPError as error:
                span.set_status(trace.StatusCode.ERROR, type(error).__name__)
                _LOG.error(
                    "event not sent; it waits with all that follow",
                    extra={
                        "event.name": "messaging.publish_failed",
                        "messaging.message.id": str(event.id),
                        "messaging.destination.name": EVENTS_EXCHANGE,
                        "event": event.name,
                        "error.type": type(error).__name__,
                    },
                )
                return error
        return None


def _span_attributes(event: Event) -> dict[str, str]:
    return {
        "messaging.system": "rabbitmq",
        "messaging.destination.name": EVENTS_EXCHANGE,
        "messaging.message.id": str(event.id),
    }


def _properties(event: Event, user: str, headers: dict[str, str]) -> pika.BasicProperties:
    return pika.BasicProperties(
        message_id=str(event.id),
        type=event.name,
        timestamp=int(event.occurred_at.timestamp()),
        delivery_mode=pika.DeliveryMode.Persistent.value,
        content_type="application/json",
        user_id=user,
        headers=headers,
    )
