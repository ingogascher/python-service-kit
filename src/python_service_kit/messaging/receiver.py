"""Events empfangen: erledigt erst nach gelungener Verarbeitung, sonst Wiederholung, zuletzt
Fehler-Warteschlange.
"""

import logging
import traceback
from collections.abc import Mapping
from datetime import UTC, datetime
from functools import partial
from threading import Event as Flag
from threading import Lock
from typing import Any

import pika
from opentelemetry import propagate, trace
from pika.exceptions import AMQPChannelError, AMQPError
from pika.spec import Basic

from python_service_kit.messaging.connection import ConnectionThread, RabbitConfig
from python_service_kit.messaging.events import (
    RETRY_EXCHANGE,
    Delivery,
    Handler,
    Unreadable,
    queue_name,
    wait_queue_name,
)
from python_service_kit.messaging.publisher import Publisher

_LOG = logging.getLogger(__name__)
_TRACER = trace.get_tracer(__name__)
_ATTEMPT = "x-attempt"
_SENDER = "x-sender"
_BROKER_HEADERS = ("x-death", "x-first-death-", "x-last-death-", "x-delivery-count")
_LOOK_SECONDS = 1.0

type Headers = Mapping[str, Any]


class _Round:
    """Die Kanäle einer Verbindung und ob sie noch taugen."""

    def __init__(self, connection: pika.Connection) -> None:
        self._connection = connection
        self.incoming = connection.channel()
        self.retries = Publisher(connection)
        self.broken = Flag()

    def renew_retries(self) -> None:
        """Ein frischer Kanal für Wiederholungen, nachdem das Senden gescheitert ist."""
        self.retries.close()
        self.retries = Publisher(self._connection)


class Receiver(ConnectionThread):
    """Empfängt ein Event aus der eigenen Warteschlange `<service>.<event>`, eines nach dem anderen."""

    def __init__(self, config: RabbitConfig, event: str, handler: Handler) -> None:
        super().__init__(config, f"receiver-{event}")
        self._event = event
        self._handler = handler
        self._queue = queue_name(config.user, event)
        # Nach einem Abbruch läuft die alte Verarbeitung noch, während dasselbe Event erneut kommt.
        self._one_at_a_time = Lock()

    def _serve(self, connection: pika.Connection) -> None:
        round_ = _Round(connection)
        try:
            self._consume(connection, round_)
        finally:
            round_.broken.set()

    def _consume(self, connection: pika.Connection, round_: _Round) -> None:
        round_.incoming.basic_qos(prefetch_count=self._config.prefetch)
        round_.incoming.add_on_cancel_callback(lambda _: self._give_up(round_))
        receive = partial(self._receive, round_)
        round_.incoming.basic_consume(self._queue, receive)
        while not self._stopped.is_set():
            self._pause(connection, _LOOK_SECONDS)
            if round_.broken.is_set() or round_.incoming.is_closed:
                raise AMQPChannelError("receiving ended")

    def _give_up(self, round_: _Round) -> None:
        """Beendet die Runde: Was nicht bestätigt ist, stellt RabbitMQ über die nächste Verbindung neu zu."""
        round_.broken.set()
        self.wake()

    def _receive(
        self, round_: _Round, _: object, method: Basic.Deliver, properties: pika.BasicProperties, body: bytes
    ) -> None:
        """Läuft im Thread des Kanals; die Verbindung bleibt auch bei langer Verarbeitung am Leben."""
        with self._one_at_a_time:
            if self._stopped.is_set() or round_.broken.is_set():
                return
            try:
                self._process(round_, method.delivery_tag or 0, properties, body)
            except Exception as error:  # noqa: BLE001 — pika verschluckte ihn, und das Event bliebe liegen
                _LOG.error(
                    "event not settled; it comes again",
                    extra={
                        "event.name": "messaging.settle_failed",
                        "messaging.message.id": str(properties.message_id or ""),
                        "messaging.destination.name": self._queue,
                        "event": str(properties.type or self._event),
                        "error.type": type(error).__name__,
                    },
                )
                self._give_up(round_)

    def _process(self, round_: _Round, tag: int, properties: pika.BasicProperties, body: bytes) -> None:
        delivery, envelope_error = _delivery(self._queue, self._event, properties, body)
        with _TRACER.start_as_current_span(
            f"process {delivery.name}",
            context=propagate.extract(_texts(properties.headers)),
            kind=trace.SpanKind.CONSUMER,
            attributes=self._span_attributes(delivery, _sender(properties)),
        ) as span:
            error = envelope_error or self._handle(delivery)
            if error is None:
                round_.incoming.basic_ack(tag)
                return
            span.set_status(trace.StatusCode.ERROR, type(error).__name__)
            delay = None if isinstance(error, Unreadable) else self._config.retry.delay(delivery.attempt + 1)
            if delay is None:
                round_.incoming.basic_reject(tag, requeue=False)
                self._report(
                    logging.ERROR, "event moved to the dead-letter queue", "dead_lettered", delivery, error
                )
                return
            if round_.incoming.is_closed:
                raise AMQPChannelError("receiving ended")  # RabbitMQ stellt es neu zu, nicht auch noch wir
            retry = _retry_properties(delivery, properties, int(delay.total_seconds() * 1000))
            if not self._send_retry(round_, delivery, body, retry, error):
                round_.incoming.basic_reject(tag, requeue=True)
                return
            round_.incoming.basic_ack(tag)
            self._report(
                logging.WARNING,
                "processing failed; the event comes again",
                "retry_scheduled",
                delivery,
                error,
            )

    def _send_retry(
        self,
        round_: _Round,
        delivery: Delivery,
        body: bytes,
        properties: pika.BasicProperties,
        cause: Exception,
    ) -> bool:
        """Legt das Event für den nächsten Versuch ab; ob das gelang.

        Sonst geht nur dieses Event zurück, die anderen bleiben unberührt. Nach zu vielen Rückgaben legt
        RabbitMQ es selbst in die Fehler-Warteschlange.
        """
        queue = wait_queue_name(self._config.user, self._event, delivery.attempt + 1)
        try:
            round_.retries.publish(RETRY_EXCHANGE, queue, body, properties, mandatory=True)
        except AMQPError as error:
            message = f"retry not stored ({type(error).__name__}); the event goes back"
            self._report(logging.ERROR, message, "retry_failed", delivery, cause)
            round_.renew_retries()
            return False
        return True

    def _handle(self, delivery: Delivery) -> Exception | None:
        """Ruft den Handler; jeder Fehler ist ein Ergebnis, kein Abbruch des Empfängers."""
        try:
            self._handler(delivery)
        except Exception as error:  # noqa: BLE001 — entscheidet über Wiederholung oder Fehler-Warteschlange
            return error
        return None

    def _span_attributes(self, delivery: Delivery, sender: str) -> dict[str, str | int]:
        """Aus `messaging.sender` zeichnet die Service Map den Pfeil vom sendenden Service."""
        attributes: dict[str, str | int] = {
            "messaging.system": "rabbitmq",
            "messaging.destination.name": self._queue,
            "messaging.message.id": delivery.id,
            "messaging.rabbitmq.attempt": delivery.attempt,
        }
        return attributes | {"messaging.sender": sender} if sender else attributes

    def _report(self, level: int, message: str, kind: str, delivery: Delivery, error: BaseException) -> None:
        """Name, Kennung und Ort des Fehlers. Seine Meldung könnte den Inhalt nennen, nur die von `Unreadable`
        nie.
        """
        _LOG.log(
            level,
            message,
            extra={
                "event.name": f"messaging.{kind}",
                "messaging.message.id": delivery.id,
                "messaging.destination.name": self._queue,
                "event": delivery.name,
                "attempt": delivery.attempt,
                "error.type": type(error).__name__,
                "error.reason": str(error) if isinstance(error, Unreadable) else _place(error),
            },
        )


def _place(error: BaseException) -> str:
    frames = traceback.extract_tb(error.__traceback__)
    return f"{frames[-1].filename}:{frames[-1].lineno}" if frames else "unknown"


def _delivery(
    queue: str, event: str, properties: pika.BasicProperties, body: bytes
) -> tuple[Delivery, Unreadable | None]:
    """Die Zustellung und ob ihr Umschlag unlesbar ist; ein Absender ohne das Kit darf den Namen weglassen."""
    occurred_at, error = None, None
    try:
        occurred_at = datetime.fromtimestamp(properties.timestamp, UTC) if properties.timestamp else None
    except ValueError, OverflowError, OSError:
        error = Unreadable("timestamp of the message: out of range")
    attempt = _attempt(queue, properties.headers or {})
    delivery = Delivery(
        id=str(properties.message_id or ""),
        name=str(properties.type or event),
        occurred_at=occurred_at,
        attempt=attempt,
        body=body,
    )
    return delivery, error


def _attempt(queue: str, headers: Headers) -> int:
    """Der Versuch aus `x-attempt`; 1 für ein neues oder aus der Fehler-Warteschlange zurückgegebenes
    Event.
    """
    deaths = headers.get("x-death")
    given_back = isinstance(deaths, list) and any(
        isinstance(death, Mapping) and death.get("queue") == queue for death in deaths
    )
    attempt = headers.get(_ATTEMPT)
    return attempt if isinstance(attempt, int) and attempt > 0 and not given_back else 1


def _sender(properties: pika.BasicProperties) -> str:
    """Der sendende Service, bei einer Wiederholung aus `x-sender`; leer, wenn ihn niemand nennt."""
    return str(properties.user_id or _texts(properties.headers).get(_SENDER, ""))


def _texts(headers: Headers | None) -> dict[str, str]:
    return {name: value for name, value in (headers or {}).items() if isinstance(value, str)}


def _retry_properties(delivery: Delivery, received: pika.BasicProperties, wait: int) -> pika.BasicProperties:
    """Dieselbe Nachricht für den nächsten Versuch. RabbitMQ erlaubt als `user_id` nur den Empfänger
    selbst.
    """
    headers = {k: v for k, v in (received.headers or {}).items() if not k.startswith(_BROKER_HEADERS)}
    headers[_ATTEMPT] = delivery.attempt + 1
    if received.user_id:
        headers[_SENDER] = received.user_id
    return pika.BasicProperties(
        message_id=received.message_id,
        type=delivery.name,
        timestamp=received.timestamp,
        delivery_mode=pika.DeliveryMode.Persistent.value,
        content_type=received.content_type,
        headers=headers,
        expiration=str(wait),
    )
