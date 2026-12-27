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

import psycopg
from psycopg_pool import PoolTimeout

from python_service_kit.database import Connection, Pool
from python_service_kit.messaging.connection import ConnectionThread, RabbitConfig
from python_service_kit.messaging.events import Event

# Nur eine Instanz sendet zur selben Zeit, sonst ginge die Reihenfolge verloren.


def add(connection: Connection, event: Event) -> None:
    """Speichert das Event in der laufenden Transaktion; gesendet wird es erst, wenn sie bestätigt ist."""
    raise NotImplementedError("add")


class OutboxSender(ConnectionThread):
    """Sendet die gespeicherten Events in ihrer Reihenfolge; jedes verschwindet erst nach der Bestätigung.

    `wake` nach dem Bestätigen einer Transaktion sendet sofort statt nach `retry_interval`.
    """

    transient = (*ConnectionThread.transient, psycopg.Error, PoolTimeout)

    def __init__(self, pool: Pool, config: RabbitConfig) -> None:
        raise NotImplementedError("__init__")
