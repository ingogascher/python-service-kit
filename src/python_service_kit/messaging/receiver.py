"""Events empfangen: erledigt erst nach gelungener Verarbeitung, sonst Wiederholung, zuletzt
Fehler-Warteschlange.
"""

from collections.abc import Mapping
from typing import Any

import pika
from pika.spec import Basic

from python_service_kit.messaging.connection import ConnectionThread, RabbitConfig
from python_service_kit.messaging.events import (
    Handler,
)

type Headers = Mapping[str, Any]
type Message = tuple[Basic.Deliver, pika.BasicProperties, bytes]


class Receiver(ConnectionThread):
    """Empfängt ein Event aus der eigenen Warteschlange `<service>.<event>`, eines nach dem anderen."""

    def __init__(self, config: RabbitConfig, event: str, handler: Handler) -> None:
        raise NotImplementedError("__init__")
