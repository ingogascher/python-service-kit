"""Migrationen, neuester Stand und Testdaten gegen das Wegwerf-PostgreSQL (003 S-005, S-013, S-021, S-022)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import psycopg
import pytest

from python_service_kit.database import MigrationFailed, keep_newest, migrate, open_pool
from python_service_kit.overview.datamodel import find_migrations
from python_service_kit.seeding import Seed, SeedingRefused, fill
from tests.broker_support import Proxy
from tests.database_support import empty_database, execute, rows
from tests.support import raised, result_of

pytestmark = pytest.mark.database

FIRST = (
    "CREATE TABLE note (id text PRIMARY KEY, version timestamptz, title text, state text DEFAULT 'active')"
)
SECOND = "CREATE TABLE tag (id text)"
DONE = "SELECT name FROM schema_migrations ORDER BY applied_at"
NOTES = "SELECT id, version, title FROM note ORDER BY id"
REFERENCE = datetime(2026, 1, 1, 12, tzinfo=UTC)
DEV = {"DEPLOYMENT_ENVIRONMENT_NAME": "dev"}


@pytest.fixture
def url() -> Iterator[str]:
    with empty_database() as address:
        yield address


@pytest.fixture
def notes(url: str) -> str:
    """Eine Datenbank mit der Tabelle der Notizen."""
    execute(url, FIRST)
    return url


def write_migrations(directory: Path, *statements: str) -> Path:
    for number, statement in enumerate(statements, start=1):
        (directory / f"{number:04}.sql").write_text(statement)
    return directory


@pytest.mark.parametrize(
    ("already", "applied"),
    [
        pytest.param(0, ["0001.sql", "0002.sql"], id="empty database"),
        pytest.param(1, ["0002.sql"], id="first applied, with data"),
        pytest.param(2, [], id="both applied"),
    ],
)
def test_tc_003_006_given_a_database_when_migrating_then_each_once_in_order(
    url: str, tmp_path: Path, already: int, applied: list[str]
) -> None:
    # given
    if already:
        migrate(url, write_migrations(tmp_path, *[FIRST, SECOND][:already]))
        execute(url, "INSERT INTO note VALUES ('kept')")
    write_migrations(tmp_path, FIRST, SECOND)

    # when
    result = migrate(url, tmp_path)

    # then
    assert result == applied
    assert rows(url, DONE) == [("0001.sql",), ("0002.sql",)]
    assert rows(url, "SELECT id FROM note") == ([("kept",)] if already else [])
    assert rows(url, "SELECT id FROM tag") == []


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(f"{SECOND}; SELECT 1 / 0", id="a statement fails"),
        pytest.param(f"BEGIN;\n{SECOND};\nCOMMIT;\nSELECT 1 / 0", id="ends the transaction itself"),
    ],
)
def test_tc_003_007_given_a_broken_migration_when_migrating_then_it_is_named_and_nothing_of_it_stays(
    url: str, tmp_path: Path, broken: str
) -> None:
    # given
    write_migrations(tmp_path, FIRST, broken, "CREATE TABLE third ()")

    # when
    error = raised(lambda: migrate(url, tmp_path))

    # then
    assert isinstance(error, MigrationFailed)
    assert "0002.sql" in str(error)
    assert rows(url, DONE) == [("0001.sql",)]
    assert rows(url, "SELECT to_regclass('note')::text, to_regclass('tag'), to_regclass('third')") == [
        ("note", None, None)
    ]


def test_tc_003_006_given_numbers_of_different_length_when_migrating_then_by_number(
    url: str, tmp_path: Path
) -> None:
    # given
    (tmp_path / "10_tag.sql").write_text("ALTER TABLE note ADD COLUMN tag text")
    (tmp_path / "2_note.sql").write_text(FIRST)

    # when
    result = result_of(lambda: migrate(url, tmp_path))

    # then
    assert result == ["2_note.sql", "10_tag.sql"]


def test_tc_003_006_given_numbers_of_different_length_when_finding_them_for_the_overview_then_by_number(
    tmp_path: Path,
) -> None:
    # given
    directory = tmp_path / "migrations"
    directory.mkdir()
    for name in ("10_tag.sql", "2_note.sql"):
        (directory / name).write_text(FIRST)

    # when
    found = find_migrations(tmp_path)

    # then
    assert [file.name for file in found.files] == ["2_note.sql", "10_tag.sql"]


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
    assert rows(notes, "SELECT title FROM note") == [(kept,)]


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
    assert rows(notes, "SELECT title FROM note") == [("received",)]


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
    assert rows(notes, "SELECT count(*) FROM note") == [(2,)]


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
        execute(other, FIRST)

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
    assert isinstance(failure, psycopg.OperationalError)
    assert monotonic() - begin < 10


def test_pool_given_a_long_outage_when_the_database_is_back_then_no_growing_pause(url: str) -> None:
    # when
    pool = open_pool(url)

    # then
    assert pool.reconnect_timeout <= 5
    pool.close()
