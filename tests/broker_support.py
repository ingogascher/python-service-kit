"""Wegwerf-RabbitMQ und Zwischenstelle für die Tests der Events (`make test-integration`)."""

import base64
import json
import os
import socket
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import timedelta
from threading import Event, Lock, Thread
from typing import Any
from urllib.parse import quote, urlsplit

import pika
from pika.adapters.blocking_connection import BlockingChannel

from python_service_kit.messaging.connection import RabbitConfig
from python_service_kit.messaging.events import RETRY_EXCHANGE, RetryPlan, wait_queue_name

SENDER = "notes-service"
RECEIVER = "reader-service"
ADMIN = "admin"
EVENT = "note.changed.v1"
QUEUE = "reader-service.note.changed.v1"
DEAD_LETTERS = f"{QUEUE}.dlq"
SHORT_WAITS = RetryPlan(first=timedelta(milliseconds=50))
PATIENCE_SECONDS = 20.0


def config_of(user: str, url: str | None = None, **changes: Any) -> RabbitConfig:
    """Zugang dieses Service zum Wegwerf-RabbitMQ, mit kurzen Pausen."""
    settings: dict[str, Any] = {"retry_interval": timedelta(milliseconds=200), "retry": SHORT_WAITS} | changes
    return RabbitConfig(
        url=url or os.environ["TEST_RABBITMQ_URL"],
        user=user,
        password=os.environ["TEST_RABBITMQ_PASSWORD"],
        **settings,
    )


def wait_until(condition: Callable[[], bool], patience: float = PATIENCE_SECONDS) -> bool:
    """Ob die Bedingung innerhalb der Frist eintritt."""
    until = time.monotonic() + patience
    while time.monotonic() < until:
        if condition():
            return True
        time.sleep(0.02)
    return False


@contextmanager
def channel_as(user: str) -> Iterator[BlockingChannel]:
    """Ein Kanal als dieser Service oder als Admin, ohne das Kit."""
    password = os.environ["TEST_RABBITMQ_ADMIN_PASSWORD" if user == ADMIN else "TEST_RABBITMQ_PASSWORD"]
    parameters = pika.URLParameters(os.environ["TEST_RABBITMQ_URL"])
    parameters.credentials = pika.PlainCredentials(user, password)
    connection = pika.BlockingConnection(parameters)
    try:
        channel = connection.channel()
        channel.confirm_delivery()
        yield channel
    finally:
        connection.close()


def publish(
    body: bytes,
    message_id: str = "m1",
    headers: dict[str, Any] | None = None,
    timestamp: int = 1767225600,
    user_id: str | None = SENDER,
) -> None:
    """Sendet ein Event als `notes-service`, wie es auch ein Service ohne das Kit täte."""
    properties = pika.BasicProperties(
        message_id=message_id,
        type=EVENT,
        timestamp=timestamp,
        delivery_mode=2,
        content_type="application/json",
        user_id=user_id,
        headers=headers or {},
    )
    with channel_as(SENDER) as channel:
        channel.basic_publish("events", EVENT, body, properties, mandatory=True)


def _manage(method: str, path: str, body: object = None) -> Any:
    """Verwaltung von RabbitMQ als Admin: was kein Service darf."""
    login = base64.b64encode(f"{ADMIN}:{os.environ['TEST_RABBITMQ_ADMIN_PASSWORD']}".encode()).decode()
    request = urllib.request.Request(  # noqa: S310 — feste Adresse des Wegwerf-RabbitMQ
        f"{os.environ['TEST_RABBITMQ_MANAGEMENT_URL']}/api/{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Basic {login}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as answer:  # noqa: S310
        text = answer.read()
    return json.loads(text) if text else None


def take(queue: str) -> list[dict[str, Any]]:
    """Nimmt alle Nachrichten aus der Warteschlange: `properties` und `payload`."""
    found: list[dict[str, Any]] = _manage(
        "POST",
        f"queues/%2F/{quote(queue)}/get",
        {"count": 1000, "ackmode": "ack_requeue_false", "encoding": "auto"},
    )
    return found


def empty_queues() -> None:
    """Leert Warteschlange und Fehler-Warteschlange des Empfängers."""
    for queue in (QUEUE, DEAD_LETTERS):
        _manage("DELETE", f"queues/%2F/{quote(queue)}/contents")


@contextmanager
def no_way_to_wait() -> Iterator[None]:
    """Die Warte-Warteschlange des zweiten Versuchs bekommt nichts mehr; danach gilt der Aufbau wieder."""
    queue = wait_queue_name(RECEIVER, EVENT, 2)
    binding = f"bindings/%2F/e/{quote(RETRY_EXCHANGE)}/q/{quote(queue)}"
    _manage("DELETE", f"{binding}/{quote(queue)}")
    try:
        yield
    finally:
        _manage("POST", binding, {"routing_key": queue})


def give_back(message: dict[str, Any]) -> None:
    """Legt eine Nachricht aus der Fehler-Warteschlange in ihre Warteschlange zurück, wie der Betrieb es
    tut.
    """
    properties = {name: value for name, value in message["properties"].items() if name != "user_id"}
    _manage(
        "POST",
        "exchanges/%2F/amq.default/publish",
        {
            "properties": properties,
            "routing_key": QUEUE,
            "payload": message["payload"],
            "payload_encoding": "string",
        },
    )


def depth(queue: str) -> int:
    """Wie viele Nachrichten die Warteschlange hält, unbestätigte ausgenommen."""
    with channel_as(ADMIN) as channel:
        return int(channel.queue_declare(queue, passive=True).method.message_count or 0)


class Proxy:
    """Zwischenstelle vor einem Dienst: `cut` trennt und lehnt neue Verbindungen ab, `restore` lässt sie
    wieder zu, `silence` lässt sie offen und leitet nichts mehr weiter.
    """

    def __init__(self, url: str, connected: bool = True) -> None:
        self._target = (urlsplit(url).hostname, urlsplit(url).port)
        self._listener = socket.create_server(("127.0.0.1", 0))
        self._lock = Lock()
        self._open: list[socket.socket] = []
        self._connected = connected
        self._speaking = Event()
        self._speaking.set()
        self.address = f"127.0.0.1:{self._listener.getsockname()[1]}"
        Thread(target=self._accept, daemon=True).start()

    def cut(self) -> None:
        """Trennt jede Verbindung."""
        with self._lock:
            self._connected = False
            for side in self._open:
                _close(side)
            self._open.clear()

    def restore(self) -> None:
        """Lässt wieder Verbindungen zu."""
        with self._lock:
            self._connected = True

    def silence(self) -> None:
        """Alles bleibt verbunden, aber niemand bekommt mehr eine Antwort."""
        self._speaking.clear()

    def _accept(self) -> None:
        while True:
            client, _ = self._listener.accept()
            with self._lock:
                if not self._connected:
                    client.close()
                    continue
                server = socket.create_connection(self._target, timeout=5)
                server.settimeout(None)
                self._open += [client, server]
            for source, sink in ((client, server), (server, client)):
                Thread(target=self._copy, args=(source, sink), daemon=True).start()

    def _copy(self, source: socket.socket, sink: socket.socket) -> None:
        with suppress(OSError):
            while data := source.recv(65536):
                self._speaking.wait()
                sink.sendall(data)
        _close(source)
        _close(sink)


def _close(side: socket.socket) -> None:
    """Beendet auch ein Lesen, das in einem anderen Thread wartet."""
    with suppress(OSError):
        side.shutdown(socket.SHUT_RDWR)
    side.close()
