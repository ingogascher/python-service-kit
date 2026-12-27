"""PostgreSQL eines Service (Zusatz `[database]`): Verbindungen, Gesundheit, Migrationen, neuester Stand."""

import re
from collections.abc import Mapping
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from queue import Empty, SimpleQueue
from select import POLLIN, poll
from threading import Thread
from typing import Any

import psycopg
from psycopg import sql
from psycopg.pq import ExecStatus
from psycopg_pool import ConnectionPool

from python_service_kit.migrations import by_number

type Connection = psycopg.Connection[tuple[Any, ...]]
type Pool = ConnectionPool[Connection]

PING_TIMEOUT = timedelta(seconds=4)
# So lange versucht der Pool von selbst, wieder zu verbinden; danach beginnt die nächste Anfrage neu. Ohne
# Grenze wächst die Pause zwischen zwei Versuchen: Nach langem Ausfall bliebe der Pool minutenlang getrennt.
_RECONNECT_TIMEOUT = timedelta(seconds=4)
# Bricht die Leitung ab, endet auch eine laufende Abfrage nach wenigen Sekunden statt nach Minuten.
_IN_TIME = {
    "connect_timeout": int(PING_TIMEOUT.total_seconds()),
    "tcp_user_timeout": 10_000,
    "keepalives_idle": 5,
    "keepalives_interval": 5,
    "keepalives_count": 2,
}
# Zwei gleichzeitig startende Instanzen wenden eine Migration nicht doppelt an.
_MIGRATION_LOCK = 3700037
# Rümpfe von Funktionen ($$ … $$) und Kommentare: Dort beendet BEGIN oder END keine Transaktion.
_NO_STATEMENT = re.compile(r"\$(\w*)\$.*?\$\1\$|--[^\n]*|/\*.*?\*/", re.DOTALL)
_TRANSACTION = re.compile(
    r"(?:^|;)\s*(?:BEGIN|START\s+TRANSACTION|COMMIT|END|ROLLBACK|ABORT)\b(?!\s+TO\b)", re.IGNORECASE
)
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
        reconnect_timeout=_RECONNECT_TIMEOUT.total_seconds(),
        kwargs=_IN_TIME,
        check=_check,
        open=True,
    )


def answers(url: str) -> bool:
    """Ob die Datenbank innerhalb von `PING_TIMEOUT` antwortet, geprüft mit einer eigenen, frischen
    Verbindung.

    Der eigene Thread begrenzt auch, was sich nicht abbrechen lässt, etwa eine hängende Namensauflösung.
    """
    answer: SimpleQueue[bool] = SimpleQueue()
    Thread(target=lambda: answer.put(_replies(url)), name="database-ping", daemon=True).start()
    try:
        return answer.get(timeout=PING_TIMEOUT.total_seconds())
    except Empty:
        return False


def _replies(url: str) -> bool:
    try:
        connection = psycopg.connect(url, autocommit=True, connect_timeout=int(PING_TIMEOUT.total_seconds()))
        with closing(connection):
            return _replies_in_time(connection)
    except psycopg.Error:
        return False


def _check(connection: Connection) -> None:
    """Der Pool fragt so vor jeder Ausgabe; eine verstummte Verbindung ersetzt er."""
    if not _replies_in_time(connection):
        raise psycopg.OperationalError("the database does not answer")


def _replies_in_time(connection: Connection) -> bool:
    """Fragt ohne `execute`: Das wartete auf eine verstummte Datenbank ohne Ende."""
    server, ready = connection.pgconn, poll()
    ready.register(server.socket, POLLIN)
    server.send_query(b"SELECT 1")
    replies = False
    while True:
        while server.is_busy():
            if not ready.poll(PING_TIMEOUT.total_seconds() * 1000):
                return False
            server.consume_input()
        result = server.get_result()
        if result is None:
            return replies
        replies = result.status == ExecStatus.TUPLES_OK


def migrate(url: str, directory: Path) -> list[str]:
    """Wendet jede neue Datei `*.sql` in der Reihenfolge ihrer Nummer an und nennt die angewandten."""
    applied = []
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("SELECT pg_advisory_lock(%s)", (_MIGRATION_LOCK,))
        connection.execute(_BOOKKEEPING)
        done = {name for (name,) in connection.execute("SELECT name FROM schema_migrations")}
        for path in sorted(directory.glob("*.sql"), key=by_number):
            if path.name not in done:
                _apply(connection, path)
                applied.append(path.name)
    return applied


def _ends_transaction(statements: str) -> bool:
    """Ob die Datei selbst eine Transaktion steuert; im Rumpf einer Funktion und in Kommentaren zählt es
    nicht.
    """
    return _TRANSACTION.search(_NO_STATEMENT.sub(" ", statements)) is not None


def _apply(connection: Connection, path: Path) -> None:
    """Eine Datei und ihr Eintrag in einer Transaktion."""
    if _ends_transaction(path.read_text(encoding="utf-8")):
        raise MigrationFailed(f"migration {path.name} not applied: it must not begin or end a transaction")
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
        " DO UPDATE SET {updates} WHERE kept.{version} IS NULL"
        " OR kept.{version} <= excluded.{version}"
    ).format(
        table=sql.Identifier(*table.split(".")),
        columns=sql.SQL(", ").join(columns),
        values=sql.SQL(", ").join(sql.Placeholder() * len(columns)),
        key=sql.Identifier(key),
        version=sql.Identifier(version),
        updates=sql.SQL(", ").join(sql.SQL("{0} = excluded.{0}").format(column) for column in columns),
    )
    return connection.execute(statement, list(row.values())).rowcount == 1
