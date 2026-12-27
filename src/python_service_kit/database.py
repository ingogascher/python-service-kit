"""PostgreSQL eines Service (Zusatz `[database]`): Verbindungen, Gesundheit, Migrationen, neuester Stand."""

import asyncio
import re
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg_pool import ConnectionPool

type Connection = psycopg.Connection[tuple[Any, ...]]
type Pool = ConnectionPool[Connection]

PING_TIMEOUT = timedelta(seconds=4)
# Zwei gleichzeitig startende Instanzen wenden eine Migration nicht doppelt an.
_MIGRATION_LOCK = 3700037
_BOOKKEEPING = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    name text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


class MigrationFailed(Exception):
    """Eine Migration ist gescheitert; die Meldung nennt ihre Datei."""


def open_pool(url: str, max_size: int = 10) -> Pool:
    """Verbindungen zur Datenbank; öffnet sie im Hintergrund, der Service startet auch ohne Datenbank."""
    return ConnectionPool(
        url,
        min_size=1,
        max_size=max_size,
        timeout=PING_TIMEOUT.total_seconds(),
        kwargs={"connect_timeout": int(PING_TIMEOUT.total_seconds())},
        check=ConnectionPool.check_connection,
        open=True,
    )


def answers(url: str) -> bool:
    """Ob die Datenbank innerhalb von `PING_TIMEOUT` antwortet, geprüft mit einer eigenen, frischen
    Verbindung. Nicht aus einer Coroutine aufrufen.
    """
    try:
        # Die Frist gilt für alles zusammen; `connect_timeout` gälte je Adresse und nicht für die Abfrage.
        asyncio.run(asyncio.wait_for(_ping(url), PING_TIMEOUT.total_seconds()))
    except psycopg.Error, OSError:  # auch TimeoutError
        return False
    return True


async def _ping(url: str) -> None:
    """Wartet auf die Antwort, ohne `execute`: Abgebrochen wartet das bis zu 5 Sekunden auf die Datenbank."""
    connection = await psycopg.AsyncConnection.connect(url)
    answered = asyncio.Event()
    loop, socket = asyncio.get_running_loop(), connection.fileno()
    try:
        connection.pgconn.send_query(b"SELECT 1")
        loop.add_reader(socket, answered.set)
        await answered.wait()
        connection.pgconn.consume_input()  # wirft, wenn die Verbindung stattdessen endete
    finally:
        loop.remove_reader(socket)
        await connection.close()


def migrate(url: str, directory: Path) -> list[str]:
    """Wendet jede neue Datei `*.sql` in der Reihenfolge ihrer Nummer an und nennt die angewandten."""
    applied = []
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("SELECT pg_advisory_lock(%s)", (_MIGRATION_LOCK,))
        connection.execute(_BOOKKEEPING)
        done = {name for (name,) in connection.execute("SELECT name FROM schema_migrations")}
        for path in sorted(directory.glob("*.sql"), key=_number):
            if path.name not in done:
                _apply(connection, path)
                applied.append(path.name)
    return applied


def _number(path: Path) -> tuple[float, str]:
    """Die Nummer am Anfang des Namens, dann der Name; eine Datei ohne Nummer kommt zuletzt."""
    digits = re.match(r"\d+", path.name)
    return (int(digits[0]) if digits else float("inf")), path.name


def _apply(connection: Connection, path: Path) -> None:
    """Eine Datei und ihr Eintrag in einer Transaktion."""
    try:
        with connection.transaction():
            connection.execute(path.read_bytes())
            connection.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
    except psycopg.Error as error:
        raise MigrationFailed(f"migration {path.name} failed: {error}") from error


def keep_newest(
    connection: Connection, table: str, key: str, version: str, row: Mapping[str, object]
) -> bool:
    """Speichert die Zeile, wenn unter ihrem Schlüssel keine neuere steht; ob sie gespeichert wurde.

    `key` und `version` sind Spalten der Zeile, auf `key` liegt ein eindeutiger Index. Doppelte, verspätete
    und vertauschte Events schaden so nicht; ein gleich alter Stand wird übernommen.
    """
    columns = [sql.Identifier(name) for name in row]
    statement = sql.SQL(
        "INSERT INTO {table} AS kept ({columns}) VALUES ({values}) ON CONFLICT ({key})"
        " DO UPDATE SET {updates} WHERE kept.{version} <= excluded.{version}"
    ).format(
        table=sql.Identifier(*table.split(".")),
        columns=sql.SQL(", ").join(columns),
        values=sql.SQL(", ").join(sql.Placeholder() * len(columns)),
        key=sql.Identifier(key),
        version=sql.Identifier(version),
        updates=sql.SQL(", ").join(sql.SQL("{0} = excluded.{0}").format(column) for column in columns),
    )
    return connection.execute(statement, list(row.values())).rowcount == 1
