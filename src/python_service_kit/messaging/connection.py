"""Verbindung zu RabbitMQ: Einstellungen und ein Thread, der sie hält und nach jedem Abbruch erneuert."""

from dataclasses import dataclass, field
from datetime import timedelta

from pika.adapters.utils.connection_workflow import AMQPConnectorException
from pika.exceptions import AMQPError

from python_service_kit.messaging.events import RetryPlan
from python_service_kit.settings import Settings


@dataclass(frozen=True)
class RabbitConfig:
    """Womit sich ein Service bei RabbitMQ anmeldet; `user` ist auch sein Name in der Registry der Events."""

    url: str
    user: str
    password: str = field(repr=False)
    retry_interval: timedelta = timedelta(seconds=5)
    prefetch: int = 10
    retry: RetryPlan = RetryPlan()

    @classmethod
    def from_settings(cls, settings: Settings) -> RabbitConfig:
        """Aus `RABBITMQ_URL`, `RABBITMQ_USER`, `RABBITMQ_PASSWORD` und, wenn gesetzt,
        `RABBITMQ_RETRY_INTERVAL`.
        """
        raise NotImplementedError("from_settings")


class ConnectionThread:
    """Ein Thread mit eigener Verbindung; scheitert oder endet sie, verbindet er nach `retry_interval` neu.

    Der Service startet und antwortet auch ohne RabbitMQ.
    """

    # Was eine Runde beendet und nach der Pause neu versucht wird.
    transient: tuple[type[Exception], ...] = (AMQPError, AMQPConnectorException, OSError)

    def __init__(self, config: RabbitConfig, name: str) -> None:
        raise NotImplementedError("__init__")

    def start(self) -> None:
        """Beginnt im Hintergrund und kehrt sofort zurück."""
        raise NotImplementedError("start")

    def stop(self) -> None:
        """Beendet den Thread nach der laufenden Arbeit."""
        raise NotImplementedError("stop")

    def wake(self) -> None:
        """Beendet eine laufende Pause."""
        raise NotImplementedError("wake")
