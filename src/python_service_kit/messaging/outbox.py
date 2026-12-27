"""Events, die zu einer Änderung in der Datenbank gehören (Zusätze `[messaging,database]`).

`add` speichert ein Event in der Transaktion der Änderung, `OutboxSender` sendet es danach mindestens einmal.
Die Tabelle ist dieselbe wie im go-service-kit; jeder sendende Service hat sie in seinen Migrationen:

    CREATE TABLE event_outbox (
        position    bigserial PRIMARY KEY,
        id          uuid NOT NULL UNIQUE,
        name        text NOT NULL,
        occurred_at timestamptz NOT NULL,
        body        jsonb NOT NULL,
        trace       jsonb NOT NULL DEFAULT '{}'
    );
"""

import json
import logging

import pika
import psycopg
from opentelemetry import propagate, trace
from pika.exceptions import AMQPError
from psycopg_pool import PoolTimeout

from python_service_kit.database import Connection, Pool
from python_service_kit.messaging.connection import ConnectionThread, RabbitConfig
from python_service_kit.messaging.events import EVENTS_EXCHANGE, Event
from python_service_kit.messaging.publisher import Publisher

_LOG = logging.getLogger(__name__)
_TRACER = trace.get_tracer(__name__)
_BATCH = 100
# Nur eine Instanz sendet zur selben Zeit, sonst ginge die Reihenfolge verloren.
_SENDER_LOCK = 3700038


def add(connection: Connection, event: Event) -> None:
    """Speichert das Event in der laufenden Transaktion; gesendet wird es erst, wenn sie bestätigt ist."""
    connection.execute(
        "INSERT INTO event_outbox (id, name, occurred_at, body, trace)"
        " VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)",
        (event.id, event.name, event.occurred_at, event.body.decode(), json.dumps(dict(event.trace))),
    )


class OutboxSender(ConnectionThread):
    """Sendet die gespeicherten Events in ihrer Reihenfolge; jedes verschwindet erst nach der Bestätigung.

    `wake` nach dem Bestätigen einer Transaktion sendet sofort statt nach `retry_interval`.
    """

    transient = (*ConnectionThread.transient, psycopg.Error, PoolTimeout)

    def __init__(self, pool: Pool, config: RabbitConfig) -> None:
        super().__init__(config, "outbox-sender")
        self._pool = pool

    def _serve(self, connection: pika.Connection) -> None:
        publisher = Publisher(connection)
        while not self._stopped.is_set():
            if self._send_batch(publisher) < _BATCH:
                self._pause(connection, self._config.retry_interval.total_seconds())

    def _send_batch(self, publisher: Publisher) -> int:
        """Sendet die ältesten Events und nennt ihre Zahl; Bestätigtes ist gelöscht, auch wenn ein späteres
        scheitert.
        """
        with self._pool.connection() as database:
            locked = database.execute("SELECT pg_try_advisory_xact_lock(%s)", (_SENDER_LOCK,)).fetchone()
            if locked != (True,):
                return 0
            rows = database.execute(
                "SELECT position, id, name, occurred_at, body::text, trace FROM event_outbox"
                " ORDER BY position LIMIT %s",
                (_BATCH,),
            ).fetchall()
            failure: AMQPError | None = None
            for position, event_id, name, occurred_at, body, carried in rows:
                failure = self._send(publisher, Event(event_id, name, occurred_at, body.encode(), carried))
                if failure is not None:
                    break
                database.execute("DELETE FROM event_outbox WHERE position = %s", (position,))
        if failure is not None:
            raise failure
        return len(rows)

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
