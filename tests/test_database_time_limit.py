"""Abfragen und Verbindungsaufbau brechen nach drei Sekunden ab, Migrationen dürfen länger dauern (054)."""

import socket
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Event
from time import monotonic

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import NullPool, create_engine, make_url, select, update

from python_service_kit import jsonapi
from python_service_kit.database import UNAVAILABLE, Database, migrate, open_database
from python_service_kit.pytest_databases import only_postgres
from tests.database_support import create_notes, rows
from tests.notes_store import NoteRow, Notes, StoredNote
from tests.support import raised, result_of

LOCKED = StoredNote(id="locked", title="before")
SLOW_MIGRATION = """import sqlalchemy as sa
from alembic import op

revision = "slow"
down_revision = None


def upgrade() -> None:
    op.execute(sa.select(sa.func.pg_sleep(4)))
"""


@only_postgres
def test_tc_054_001_given_a_locked_row_when_a_request_changes_it_then_503_after_three_seconds(
    url: str,
) -> None:
    # given
    create_notes(url, LOCKED)
    with closing(open_database(with_ten_seconds_per_query(url))) as database, lock_held(url):
        client = TestClient(notes_app(database))
        begin = monotonic()

        # when
        answer = client.post("/notes")

        # then
        assert answer.status_code == 503
        assert 3 <= monotonic() - begin < 5
        assert rows(url, select(NoteRow.id)) == [("locked",)]


@pytest.mark.parametrize(
    "use",
    [
        pytest.param(lambda address, _: ask_once(address), id="a query"),
        pytest.param(migrate, id="the migrations"),
    ],
)
def test_tc_054_002_given_a_silent_server_when_asking_then_unavailable_after_three_seconds(
    use: Callable[[str, Path], object], tmp_path: Path
) -> None:
    # given
    with socket.create_server(("127.0.0.1", 0)) as silent:
        address = f"postgresql://test:test@127.0.0.1:{silent.getsockname()[1]}/test?connect_timeout=10"
        (tmp_path / "1_slow.py").write_text(SLOW_MIGRATION)
        begin = monotonic()

        # when
        failure = raised(lambda: use(address, tmp_path))

        # then
        assert isinstance(failure, UNAVAILABLE)
        assert 3 <= monotonic() - begin < 3.8


@only_postgres
def test_tc_054_003_given_a_migration_of_four_seconds_when_migrating_then_it_is_applied(
    url: str, tmp_path: Path
) -> None:
    # given
    (tmp_path / "1_slow.py").write_text(SLOW_MIGRATION)

    # when
    result = result_of(lambda: migrate(url, tmp_path))

    # then
    assert result == ["slow"]


def with_ten_seconds_per_query(url: str) -> str:
    """Dieselbe Adresse, die zusätzlich zu ihren Angaben zehn Sekunden je Abfrage verlangt."""
    address = make_url(url)
    options = f"{address.query['options']} -cstatement_timeout=10000"
    return address.update_query_dict({"options": options}).render_as_string(hide_password=False)


@contextmanager
def lock_held(url: str) -> Iterator[None]:
    """Eine andere Transaktion sperrt die Zeile, höchstens sechs Sekunden lang."""
    held, enough = Event(), Event()

    def hold() -> None:
        with create_engine(url, poolclass=NullPool).begin() as connection:
            connection.execute(update(NoteRow).where(NoteRow.id == LOCKED.id).values(title="held"))
            held.set()
            enough.wait(6)

    with ThreadPoolExecutor(1) as other:
        holding = other.submit(hold)
        try:
            if not held.wait(10):
                holding.result(0)
            yield
        finally:
            enough.set()


def notes_app(database: Database) -> FastAPI:
    """Ein Service, der eine neue Zeile speichert und danach die gesperrte ändert."""
    app = FastAPI()
    jsonapi.install(app, unavailable=UNAVAILABLE)

    @app.post("/notes")
    def write_both() -> None:
        with database.transaction() as session:
            Notes(session).save(StoredNote(id="new"))
            Notes(session).save(LOCKED.model_copy(update={"title": "after"}))

    return app


def ask_once(url: str) -> None:
    """Eine Transaktion, die mit einer Abfrage beginnt."""
    with closing(open_database(url)) as database, database.transaction() as session:
        session.execute(select(1))
