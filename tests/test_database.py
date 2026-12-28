"""Migrationen, neuester Stand und Testdaten (049 S-004, S-014; 003 S-013, S-019, S-021, S-022)."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg import OperationalError

from python_service_kit.database import MigrationFailed, keep_newest, migrate, open_pool
from python_service_kit.seeding import Seed, SeedingRefused, fill
from tests.broker_support import Proxy
from tests.database_support import DATABASES, empty, empty_database, execute, rows, tables
from tests.support import raised, result_of

pytestmark = pytest.mark.database

CREATE_NOTE = (
    "CREATE TABLE note (id text PRIMARY KEY, version timestamptz, title text, state text DEFAULT 'active')"
)
NOTES = "SELECT id, version, title FROM note ORDER BY id"
TITLES = "SELECT title FROM note"
COUNT = "SELECT count(*) FROM note"
IDS = "SELECT id FROM note"
REFERENCE = datetime(2026, 1, 1, 12, tzinfo=UTC)
DEV = {"DEPLOYMENT_ENVIRONMENT_NAME": "dev"}


@pytest.fixture
def url() -> Iterator[str]:
    with empty_database() as address:
        yield address


@pytest.fixture
def notes(url: str) -> str:
    """Eine Datenbank mit der Tabelle der Notizen."""
    execute(url, CREATE_NOTE)
    return url


NOTE = """op.create_table(
        "note",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("version", sa.DateTime(timezone=True)),
        sa.Column("title", sa.Text()),
        sa.Column("state", sa.Text()),
    )"""
TAG = 'op.create_table("tag", sa.Column("id", sa.Text(), primary_key=True))'
THIRD = 'op.create_table("third", sa.Column("id", sa.Text(), primary_key=True))'
FAILS = f'{TAG}\n    op.drop_table("nowhere")'


def write_chain(directory: Path, **steps: str) -> Path:
    """Je Schritt eine Migration, die den vorigen als Vorgängerin nennt; ihre Dateien heißen rückwärts."""
    predecessor = None
    for number, (name, step) in enumerate(steps.items()):
        (directory / f"{9 - number}_{name}.py").write_text(
            f"import sqlalchemy as sa\nfrom alembic import op\n\nrevision = {name!r}\n"
            f"down_revision = {predecessor!r}\n\n\ndef upgrade() -> None:\n    {step}\n"
        )
        predecessor = name
    return directory


@pytest.mark.parametrize("database", DATABASES)
@pytest.mark.parametrize(
    ("already", "applied"),
    [
        pytest.param({}, ["note", "tag"], id="empty database"),
        pytest.param({"note": NOTE}, ["tag"], id="first applied, with data"),
        pytest.param({"note": NOTE, "tag": TAG}, [], id="both applied"),
    ],
)
def test_tc_049_011_ersetzt_003_tc_006_given_a_database_when_migrating_then_each_once_along_the_chain(
    database: str, tmp_path: Path, already: dict[str, str], applied: list[str]
) -> None:
    # given
    with empty(database) as url:
        if already:
            setup_error = raised(lambda: migrate(url, write_chain(tmp_path, **already)))
            setup_error = setup_error or raised(lambda: store_kept(url))
        else:
            setup_error = None
        write_chain(tmp_path, note=NOTE, tag=TAG)

        # when
        result = result_of(lambda: migrate(url, tmp_path))

        # then
        assert setup_error is None
        assert result == applied
        assert tables(url) == {"note", "tag"}
        assert rows(url, IDS) == ([("kept",)] if already else [])


def store_kept(url: str) -> None:
    """Daten von vorher."""
    execute(url, "INSERT INTO note (id) VALUES ('kept')")


@pytest.mark.postgres
def test_tc_049_011_ersetzt_003_tc_007_given_a_failing_migration_when_migrating_then_nothing_of_it_stays(
    tmp_path: Path,
) -> None:
    # given
    write_chain(tmp_path, note=NOTE, tag=FAILS, third=THIRD)
    with empty("postgres") as url:
        # when
        error = raised(lambda: migrate(url, tmp_path))

        # then
        assert isinstance(error, MigrationFailed)
        assert "tag" in str(error)
        assert tables(url) == {"note"}


OLD, NEW = REFERENCE, REFERENCE + timedelta(milliseconds=500)


@pytest.mark.parametrize(
    ("stored", "received", "kept"),
    [
        pytest.param(None, NEW, "received", id="nothing stored"),
        pytest.param(REFERENCE - timedelta(days=1), NEW, "received", id="older stored"),
        pytest.param(NEW, OLD, "stored", id="newer stored"),
        pytest.param(NEW, NEW, "received", id="same version"),
        pytest.param(OLD, NEW, "received", id="half a second later"),
    ],
)
def test_tc_003_017_given_a_stored_state_when_one_arrives_then_the_newest_stays(
    notes: str, stored: datetime | None, received: datetime, kept: str
) -> None:
    # given
    with psycopg.connect(notes) as connection:
        if stored is not None:
            keep_newest(
                connection, "note", "id", "version", {"id": "n1", "version": stored, "title": "stored"}
            )

    # when
    with psycopg.connect(notes) as connection:
        saved = keep_newest(
            connection, "note", "id", "version", {"id": "n1", "version": received, "title": "received"}
        )

    # then
    assert saved == (kept == "received")
    assert rows(notes, TITLES) == [(kept,)]


def test_tc_003_017_given_a_stored_state_without_a_version_when_one_arrives_then_the_received_stays(
    notes: str,
) -> None:
    # given
    execute(notes, "INSERT INTO note (id, title) VALUES ('n1', 'stored')")

    # when
    with psycopg.connect(notes) as connection:
        saved = keep_newest(
            connection, "note", "id", "version", {"id": "n1", "version": NEW, "title": "received"}
        )

    # then
    assert saved
    assert rows(notes, TITLES) == [("received",)]


@pytest.mark.postgres
@pytest.mark.parametrize("first", [OLD, NEW], ids=["the older first", "the newer first"])
def test_tc_049_003_given_two_states_at_once_when_the_first_is_committed_then_the_newest_stays(
    notes: str, first: datetime
) -> None:
    # given
    second = NEW if first == OLD else OLD

    def store_second() -> None:
        with psycopg.connect(notes) as connection:
            keep_newest(connection, "note", "id", "version", state_of(second))

    with ThreadPoolExecutor(1) as other, psycopg.connect(notes) as connection:
        keep_newest(connection, "note", "id", "version", state_of(first))
        waiting = other.submit(store_second)
        sleep(0.5)  # so lange braucht die zweite höchstens, bis sie an der ersten hängt
        waits = not waiting.done()

        # when
        connection.commit()
        failure = waiting.exception(timeout=10)

    # then
    assert waits
    assert failure is None
    assert rows(notes, NOTES) == [("n1", NEW, NEW.isoformat())]


def state_of(version: datetime) -> dict[str, object]:
    """Der Stand der einen Notiz zu dieser Zeit."""
    return {"id": "n1", "version": version, "title": version.isoformat()}


def write_notes(seed: Seed) -> None:
    for name in ("first", "second"):
        row = {
            "id": str(seed.id(name)),
            "version": seed.ago(timedelta(days=seed.random.randint(1, 300))),
            "title": f"{name} {seed.random.random()}",
        }
        keep_newest(seed.connection, "note", "id", "version", row)


class BrokenInTheMiddle(Exception):
    """Der Fehler, mit dem ein Lauf abbricht."""


def write_and_break(seed: Seed) -> None:
    write_notes(seed)
    raise BrokenInTheMiddle


@pytest.mark.parametrize("environment", ["dev", "test"])
def test_tc_003_024_given_dev_or_test_when_filling_then_data(notes: str, environment: str) -> None:
    # given
    env = {"DEPLOYMENT_ENVIRONMENT_NAME": environment}

    # when
    fill(notes, env, REFERENCE, write_notes)

    # then
    assert rows(notes, COUNT) == [(2,)]


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"DEPLOYMENT_ENVIRONMENT_NAME": "prod"}, id="prod"),
        pytest.param({}, id="missing"),
        pytest.param(
            DEV | {"OTEL_RESOURCE_ATTRIBUTES": "deployment.environment.name=prod"}, id="contradiction"
        ),
    ],
)
def test_tc_003_024_given_another_environment_when_filling_then_refused(
    notes: str, env: dict[str, str]
) -> None:
    # given
    empty = notes

    # when
    result = result_of(lambda: fill(empty, env, REFERENCE, write_notes))

    # then
    assert isinstance(result, SeedingRefused)
    assert rows(notes, NOTES) == []


FOREIGN = ("foreign", None, "not mine")


def test_tc_003_025_given_a_foreign_row_when_a_run_breaks_then_only_the_foreign_row(notes: str) -> None:
    # given
    execute(notes, "INSERT INTO note VALUES ('foreign', NULL, 'not mine')")

    # when
    error = raised(lambda: fill(notes, DEV, REFERENCE, write_and_break))

    # then
    assert isinstance(error, BrokenInTheMiddle)
    assert rows(notes, NOTES) == [FOREIGN]


def test_tc_003_025_given_a_finished_run_when_filling_again_then_nothing_changes(notes: str) -> None:
    # given
    execute(notes, "INSERT INTO note VALUES ('foreign', NULL, 'not mine')")
    fill(notes, DEV, REFERENCE, write_notes)
    before = rows(notes, NOTES)

    # when
    fill(notes, DEV, REFERENCE, write_notes)

    # then
    assert rows(notes, NOTES) == before
    assert len(before) == 3
    assert FOREIGN in before


def test_tc_003_025_given_two_databases_when_filling_both_then_the_same_data(notes: str) -> None:
    # given
    fill(notes, DEV, REFERENCE, write_notes)
    with empty_database() as other:
        execute(other, CREATE_NOTE)

        # when
        fill(other, DEV, REFERENCE, write_notes)

        # then
        assert rows(other, NOTES) == rows(notes, NOTES)
        assert len(rows(other, NOTES)) == 2


def test_pool_given_a_silent_database_when_asking_then_an_error_in_time(url: str) -> None:
    # given
    proxy = Proxy(url)
    parts = urlsplit(url)
    pool = open_pool(parts._replace(netloc=f"{parts.username}:{parts.password}@{proxy.address}").geturl())
    with pool.connection() as connection:
        connection.execute("SELECT 1")
    proxy.silence()
    begin = monotonic()

    # when
    failure = raised(pool.getconn)

    # then
    assert isinstance(failure, OperationalError)
    assert monotonic() - begin < 10


def test_pool_given_a_long_outage_when_the_database_is_back_then_no_growing_pause(url: str) -> None:
    # when
    pool = open_pool(url)

    # then
    assert pool.reconnect_timeout <= 5
    pool.close()
