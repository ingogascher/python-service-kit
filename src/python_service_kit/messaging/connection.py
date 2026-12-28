"""Verbindung zu RabbitMQ: Einstellungen und ein Thread, der sie hält und nach jedem Abbruch erneuert."""

import logging
from abc import ABC, abstractmethod
from datetime import timedelta
from threading import Event as Flag
from threading import Thread

import pika
from pika.adapters.utils.connection_workflow import AMQPConnectorException
from pika.exceptions import AMQPConnectionError, AMQPError
from pydantic import BaseModel, Field

from python_service_kit.messaging.events import RetryPlan
from python_service_kit.settings import Settings

_LOG = logging.getLogger(__name__)
_HEARTBEAT_SECONDS = 10
_ANSWER_SECONDS = 10
_CONNECT_SECONDS = 5
_STOP_SECONDS = 15
_RETRY_INTERVAL = timedelta(seconds=5)


class RabbitConfig(BaseModel, frozen=True, hide_input_in_errors=True):
    """Womit sich ein Service bei RabbitMQ anmeldet; `user` ist auch sein Name in der Registry der Events."""

    url: str
    user: str
    password: str = Field(repr=False)
    retry_interval: timedelta = _RETRY_INTERVAL
    prefetch: int = 10
    retry: RetryPlan = RetryPlan()

    @classmethod
    def from_settings(cls, settings: Settings) -> RabbitConfig:
        """Aus `RABBITMQ_URL`, `RABBITMQ_USER`, `RABBITMQ_PASSWORD` und, wenn gesetzt,
        `RABBITMQ_RETRY_INTERVAL`.
        """
        return cls(
            url=settings.address("RABBITMQ_URL", "amqp", "amqps"),
            user=settings.text("RABBITMQ_USER"),
            password=settings.text("RABBITMQ_PASSWORD"),
            retry_interval=settings.duration("RABBITMQ_RETRY_INTERVAL", _RETRY_INTERVAL),
        )


class ConnectionThread(ABC):
    """Ein Thread mit eigener Verbindung; scheitert oder endet sie, verbindet er nach `retry_interval` neu.

    Der Service startet und antwortet auch ohne RabbitMQ.
    """

    # Was eine Runde beendet und nach der Pause neu versucht wird.
    transient: tuple[type[Exception], ...] = (AMQPError, AMQPConnectorException, OSError)

    def __init__(self, config: RabbitConfig, name: str) -> None:
        self._config = config
        self._stopped = Flag()
        self._wake = Flag()
        self._thread = Thread(target=self._run, name=name, daemon=True)

    def start(self) -> None:
        """Beginnt im Hintergrund und kehrt sofort zurück."""
        self._thread.start()

    def stop(self) -> None:
        """Beendet den Thread nach der laufenden Arbeit."""
        self._stopped.set()
        self.wake()
        self._thread.join(_STOP_SECONDS)

    def wake(self) -> None:
        """Beendet eine laufende Pause."""
        self._wake.set()

    @abstractmethod
    def _serve(self, connection: pika.Connection) -> None:
        """Arbeitet mit der Verbindung, bis `_stopped` gesetzt ist oder sie endet."""

    def _run(self) -> None:
        while not self._stopped.is_set():
            try:
                self._hold()
            except self.transient as error:
                _LOG.error(
                    "no working connection; next attempt after the retry interval",
                    extra={
                        "event.name": "messaging.connection_failed",
                        "error.type": type(error).__name__,
                        "error.reason": str(error) or repr(error),  # pika nennt den Grund oft nur dort
                    },
                )
            except Exception:
                _LOG.exception("unexpected error; next attempt after the retry interval")
            self._stopped.wait(self._config.retry_interval.total_seconds())

    def _hold(self) -> None:
        """Eine Verbindung vom Aufbau bis zum Ende; reißt sie ab, endet auch eine Pause."""
        connection = pika.Connection(
            _parameters(self._config), on_close_callback=lambda *_: self.wake(), timeout=_ANSWER_SECONDS
        )
        try:
            _LOG.info("connected to RabbitMQ", extra={"event.name": "messaging.connected"})
            self._serve(connection)
        finally:
            _close(connection)

    def _pause(self, connection: pika.Connection, seconds: float) -> None:
        """Wartet, bis die Zeit um ist oder jemand `wake` aufruft; wirft, wenn die Verbindung weg ist."""
        self._wake.wait(seconds)
        self._wake.clear()
        if not connection.is_open:
            raise AMQPConnectionError("connection lost")


def _parameters(config: RabbitConfig) -> pika.URLParameters:
    parameters = pika.URLParameters(config.url)
    parameters.credentials = pika.PlainCredentials(config.user, config.password)
    parameters.heartbeat = _HEARTBEAT_SECONDS
    parameters.blocked_connection_timeout = _ANSWER_SECONDS
    parameters.socket_timeout = _CONNECT_SECONDS
    parameters.stack_timeout = _ANSWER_SECONDS
    parameters.connection_attempts = 1
    parameters.client_properties = {"connection_name": config.user}
    return parameters


def _close(connection: pika.Connection) -> None:
    if connection.is_open:
        try:
            connection.close()
        except AMQPError as error:
            _LOG.info("closing the connection failed", extra={"error.type": type(error).__name__})
