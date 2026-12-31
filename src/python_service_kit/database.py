"""Datenbank eines Service (Zusatz `[database]`): Verbindungen, Gesundheit, Zeitpunkte und Migrationen.

Welche Datenbank es ist, sagt allein die Adresse; ihren Treiber bringt der Service mit.
"""

from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache, partial
from pathlib import Path
from threading import Thread
from typing import Any

import sqlalchemy
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.runtime.migration import RevisionStep
from sqlalchemy import DateTime, Dialect, Engine, NullPool, QueuePool, TypeDecorator, event
from sqlalchemy.engine.interfaces import DBAPIConnection, ExceptionContext
from sqlalchemy.exc import DisconnectionError, OperationalError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as NoFreeConnection
from sqlalchemy.orm import Session

from python_service_kit.migrations import BrokenChain, read_chain

# Die laufende Transaktion: Ein Ablauf reicht sie an Repositories und `outbox.add` weiter.
type Transaction = Session

# So lange darf jeder Schritt mit der Datenbank dauern: eine Abfrage, eine neue Verbindung, das Warten auf
# eine freie.
TIME_LIMIT = timedelta(seconds=3)
# Für die Abfragen einer Migration: Bei PostgreSQL heißt null „ohne Grenze“.
NO_LIMIT = timedelta(0)
# So lange darf die Prüfung der Gesundheit insgesamt dauern, Verbinden und Antwort zusammen.
HEALTH_LIMIT = timedelta(seconds=4)
# Womit eine Anfrage scheitert, solange die Datenbank nicht antwortet.
UNAVAILABLE = (OperationalError, NoFreeConnection)
# Was ein Ablauf fängt, wenn die Datenbank scheitert, egal woran.
DatabaseError = SQLAlchemyError


class MigrationFailed(Exception):
    """Eine Migration ist gescheitert; die Meldung nennt sie."""


class UtcDateTime(TypeDecorator[datetime]):
    """Ein Zeitpunkt, immer in UTC: Nicht jede Datenbank merkt sich die Zeitzone.

    In einer Migration steht dafür `sa.DateTime(timezone=True)`.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Nimmt nur Zeitpunkte mit Zeitzone."""
        if value is not None and value.tzinfo is None:
            raise ValueError("a point in time needs a time zone")
        return None if value is None else value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Ohne Zeitzone gespeichert heißt: in UTC."""
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


# Für die Basisklasse der Tabellen (`type_annotation_map = COLUMN_TYPES`): `Mapped[datetime]` ist in UTC.
COLUMN_TYPES = {datetime: UtcDateTime}


class Database:
    """Die Verbindungen eines Service zu seiner Datenbank, siehe `open_database`."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        """Eine Transaktion für Repositories und Events: am Ende bestätigt, bei einer Ausnahme verworfen."""
        with Session(self._engine) as session, session.begin():
            yield session

    def close(self) -> None:
        """Schließt alle freien Verbindungen."""
        self._engine.dispose()


def open_database(url: str, max_size: int = 10) -> Database:
    """Höchstens `max_size` Verbindungen; keine entsteht vor der ersten Anfrage, der Service startet auch ohne
    Datenbank.

    Vor jeder Ausgabe wird eine Verbindung gefragt. Antwortet sie nicht, ersetzt sie eine neue, und antwortet
    auch die nicht, scheitert die Anfrage mit einem Fehler aus `UNAVAILABLE`. Bei PostgreSQL ebenso eine
    Abfrage nach `TIME_LIMIT`, das Warten auf eine Sperre zählt mit; die Adresse kann das nicht ändern.

    Der Text eines Fehlers nennt die Werte der Abfrage nicht: Er steht im Log und im Trace.
    """
    # Über das Modul aufgerufen: So misst OpenTelemetry die Abfragen auch, wenn es später dazukommt.
    engine = sqlalchemy.create_engine(
        url,
        poolclass=QueuePool,
        pool_size=max_size,
        max_overflow=0,
        pool_timeout=TIME_LIMIT.total_seconds(),
        hide_parameters=True,
    )
    event.listen(engine, "do_connect", partial(_connect_in_time, TIME_LIMIT))
    event.listen(engine, "checkout", partial(_check, engine.dialect))
    return Database(engine)


def answers(url: str) -> bool:
    """Ob die Datenbank innerhalb von `HEALTH_LIMIT` antwortet, geprüft mit einer eigenen, frischen
    Verbindung.
    """
    dialect, arguments, options = _way_to(url)
    try:
        _connect(dialect, arguments, _limited(dialect, options, TIME_LIMIT), HEALTH_LIMIT).close()
    except dialect.loaded_dbapi.Error:
        return False
    return True


@event.listens_for(Engine, "handle_error")
def _hide_values(context: ExceptionContext) -> None:
    """Von jedem Fehlertext bleibt die erste Zeile: Welche Werte es waren, nennt die Datenbank darunter.

    Gilt für alle Engines des Prozesses: Nur so läuft es vor OpenTelemetry, das den Text in den Trace setzt.
    """
    for error in (context.original_exception, context.sqlalchemy_exception):
        if error is not None and error.args:
            error.args = (str(error.args[0]).partition("\n")[0],)


@lru_cache
def _way_to(url: str) -> tuple[Dialect, Sequence[Any], Mapping[str, Any]]:
    """Womit man sich an dieser Adresse verbindet."""
    engine = sqlalchemy.create_engine(url, poolclass=NullPool)
    return engine.dialect, *engine.dialect.create_connect_args(engine.url)


def _connect_in_time(
    query_limit: timedelta, dialect: Dialect, _: object, arguments: list[Any], options: dict[str, Any]
) -> DBAPIConnection:
    return _connect(dialect, arguments, _limited(dialect, options, query_limit))


def _limited(dialect: Dialect, options: Mapping[str, Any], query_limit: timedelta) -> dict[str, Any]:
    """Dieselben Angaben mit den Grenzen des Kits; sie gehen denen der Adresse vor.

    Nur PostgreSQL kennt sie. Von mehreren gleichen Angaben in `options` gilt dort die letzte.
    `connect_timeout` beendet auch den Thread, den `_in_time` nach der Zeit aufgibt.
    """
    if dialect.name != "postgresql":
        return dict(options)
    milliseconds = int(query_limit.total_seconds() * 1000)
    return dict(options) | {
        "connect_timeout": int(TIME_LIMIT.total_seconds()),
        "options": f"{options.get('options', '')} -c statement_timeout={milliseconds}".strip(),
    }


def _connect(
    dialect: Dialect, arguments: Sequence[Any], options: Mapping[str, Any], limit: timedelta = TIME_LIMIT
) -> DBAPIConnection:
    """Eine neue Verbindung, die innerhalb von `limit` geantwortet hat."""
    opened: list[DBAPIConnection] = []

    def connect_and_ask() -> None:
        opened.append(dialect.connect(*arguments, **options))
        dialect.do_ping(opened[0])

    def discard() -> None:
        for connection in opened:
            connection.close()

    try:
        _in_time(connect_and_ask, discard, limit)
    except TimeoutError as error:
        raise dialect.loaded_dbapi.OperationalError("the database does not answer") from error
    except dialect.loaded_dbapi.Error:
        discard()
        raise
    # Alles gehört in eine Transaktion, auch Tabellen und Zwischenstände: nicht bei jedem Treiber die Vorgabe.
    opened[0].autocommit = False
    return opened[0]


def _check(dialect: Dialect, connection: DBAPIConnection, *_: object) -> None:
    """Vor jeder Ausgabe; auf den Fehler hin baut der Pool die Verbindung neu auf."""
    try:
        _in_time(lambda: dialect.do_ping(connection))
    except (TimeoutError, dialect.loaded_dbapi.Error) as error:
        raise DisconnectionError("the database does not answer") from error


def _in_time(
    action: Callable[[], object], give_up: Callable[[], None] = lambda: None, limit: timedelta = TIME_LIMIT
) -> None:
    """Führt die Aktion höchstens `limit` lang aus, sonst `TimeoutError`.

    Der eigene Thread begrenzt auch, was sich nicht abbrechen lässt, etwa eine hängende Namensauflösung.
    `give_up` räumt auf, sobald die Zeit um ist, und noch einmal, wenn die Aktion doch noch endet.
    """
    outcome: Future[None] = Future()

    def run() -> None:
        try:
            action()
        except Exception as error:  # noqa: BLE001 — der Aufrufer bekommt ihn
            outcome.set_exception(error)
        else:
            outcome.set_result(None)

    Thread(target=run, name="database-ping", daemon=True).start()
    try:
        outcome.result(limit.total_seconds())
    except TimeoutError:
        give_up()
        outcome.add_done_callback(lambda _: give_up())
        raise


def migrate(url: str, directory: Path) -> list[str]:
    """Wendet jede neue Migration von Alembic aus dem Verzeichnis an und nennt die angewandten.

    Die Reihenfolge folgt der Kette (`down_revision`), je Migration eine Transaktion.
    """
    try:
        chain = read_chain(directory)
    except BrokenChain as error:
        raise MigrationFailed(str(error)) from error
    engine = sqlalchemy.create_engine(url, poolclass=NullPool, hide_parameters=True)
    event.listen(engine, "do_connect", partial(_connect_in_time, NO_LIMIT))
    begun: list[str] = []

    def steps(applied: Sequence[str], _: MigrationContext) -> Iterator[RevisionStep]:
        for step in chain.steps_after(applied):
            begun.append(step.revision.revision)
            yield step

    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"fn": steps, "transactional_ddl": True, "transaction_per_migration": True}
        )
        try:
            with Operations.context(context):
                context.run_migrations()
        except (SQLAlchemyError, BrokenChain) as error:
            raise MigrationFailed(f"migration {begun[-1] if begun else 'chain'} failed: {error}") from error
    return begun
