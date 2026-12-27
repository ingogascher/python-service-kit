"""PostgreSQL eines Service (Zusatz `[database]`): Verbindungen, Gesundheit, Migrationen, neuester Stand."""

from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool

type Connection = psycopg.Connection[tuple[Any, ...]]
type Pool = ConnectionPool[Connection]

PING_TIMEOUT = timedelta(seconds=4)
# Zwei gleichzeitig startende Instanzen wenden eine Migration nicht doppelt an.


class MigrationFailed(Exception):
    """Eine Migration ist gescheitert; die Meldung nennt ihre Datei."""


def open_pool(url: str, max_size: int = 10) -> Pool:
    """Verbindungen zur Datenbank; öffnet sie im Hintergrund, der Service startet auch ohne Datenbank."""
    raise NotImplementedError("open_pool")


def answers(url: str) -> bool:
    """Ob die Datenbank innerhalb von `PING_TIMEOUT` antwortet, geprüft mit einer eigenen, frischen
    Verbindung.
    """
    raise NotImplementedError("answers")


def migrate(url: str, directory: Path) -> list[str]:
    """Wendet jede neue Datei `*.sql` in der Reihenfolge ihres Namens an und nennt die angewandten."""
    raise NotImplementedError("migrate")


def keep_newest(
    connection: Connection, table: str, key: str, version: str, row: Mapping[str, object]
) -> bool:
    """Speichert die Zeile, wenn unter ihrem Schlüssel keine neuere steht; ob sie gespeichert wurde.

    `key` und `version` sind Spalten der Zeile, auf `key` liegt ein eindeutiger Index. Doppelte, verspätete
    und vertauschte Events schaden so nicht; ein gleich alter Stand wird übernommen.
    """
    raise NotImplementedError("keep_newest")
