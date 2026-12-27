"""Senden mit Bestätigung: RabbitMQ hat die Nachricht, oder es gibt einen Fehler."""

from queue import Empty, SimpleQueue
from time import monotonic
from typing import Any

import pika
from pika.exceptions import AMQPChannelError, AMQPError
from pika.spec import Basic

_ANSWER_SECONDS = 10.0
# pika meldet nicht, wenn RabbitMQ den Kanal schließt; so oft wird beim Warten nachgesehen.
_LOOK_SECONDS = 0.1


class Publisher:
    """Sendet über einen eigenen Kanal, eine Nachricht nach der anderen; nur für einen Thread."""

    def __init__(self, connection: pika.Connection) -> None:
        self._answers: SimpleQueue[AMQPError | None] = SimpleQueue()
        self._returned = False
        self._channel = connection.channel()
        self._channel.add_on_return_callback(self._on_return)
        self._channel.confirm_delivery(self._on_answer)

    def publish(
        self,
        exchange: str,
        routing_key: str,
        body: bytes,
        properties: pika.BasicProperties,
        *,
        mandatory: bool = False,
    ) -> None:
        """Kehrt nach der Bestätigung zurück; `mandatory` verlangt, dass eine Warteschlange sie bekam."""
        self._returned = False
        self._channel.basic_publish(exchange, routing_key, body, properties, mandatory=mandatory)
        error = self._wait_for_answer()
        if error is not None:
            raise error

    def close(self) -> None:
        """Gibt den Kanal auf; eine späte Bestätigung trifft so keine andere Nachricht."""
        if self._channel.is_open:
            self._channel.close()

    def _wait_for_answer(self) -> AMQPError | None:
        until = monotonic() + _ANSWER_SECONDS
        while monotonic() < until:
            try:
                return self._answers.get(timeout=_LOOK_SECONDS)
            except Empty:
                if self._channel.is_closed:
                    return AMQPChannelError("channel closed before the confirmation")
        return AMQPChannelError("no confirmation in time")

    def _on_return(self, *_: object) -> None:
        """Keine Warteschlange nahm die Nachricht; die Bestätigung folgt trotzdem."""
        self._returned = True

    def _on_answer(self, frame: Any) -> None:
        confirmed = isinstance(frame.method, Basic.Ack) and not self._returned
        self._answers.put(None if confirmed else AMQPChannelError("message not accepted"))
