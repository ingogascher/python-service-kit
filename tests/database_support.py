"""Datenbanken der Tests: je Test eine eigene leere, danach wieder weg."""

import os
from collections.abc import Iterator
from contextlib import AbstractContextManager, closing
from typing import Any

import pytest
from sqlalchemy import NullPool, Select, create_engine, inspect, select

from python_service_kit.database import open_database
from python_service_kit.testing import empty_database
from tests.notes_store import Base, NoteRow, StoredNote

# Jeder Test mit Datenbank läuft auf beiden (049 S-002).
DATABASES = [pytest.param("sqlite"), pytest.param("postgres", marks=pytest.mark.postgres)]
# Für die wenigen Tests, die nur Postgres kann: gleichzeitige Zugriffe, Ausfall, gescheiterte Migration.
only_postgres = pytest.mark.parametrize(
    "database", [pytest.param("postgres", marks=pytest.mark.postgres)], indirect=True
)


@pytest.fixture(params=DATABASES)
def database(request: pytest.FixtureRequest) -> str:
    """Die Art der Datenbank, einmal jede; aktiv über tests/conftest.py."""
    return str(request.param)


@pytest.fixture
def url(database: str) -> Iterator[str]:
    """Die Adresse einer leeren Datenbank dieser Art; aktiv über tests/conftest.py."""
    with empty(database) as address:
        yield address


def empty(database: str) -> AbstractContextManager[str]:
    """Die Adresse einer neuen, leeren Datenbank dieser Art."""
    return empty_database(os.environ["TEST_DATABASE_URL"] if database == "postgres" else "")


def create_notes(url: str, *notes: StoredNote) -> None:
    """Legt die Tabelle der Notizen mit diesen Notizen an."""
    Base.metadata.create_all(create_engine(url, poolclass=NullPool))
    insert(url, *notes)


def insert(url: str, *notes: StoredNote) -> None:
    """Speichert die Notizen, ohne ein Repository."""
    with closing(open_database(url)) as opened, opened.transaction() as session:
        session.add_all([NoteRow(**note.model_dump()) for note in notes])


def rows(url: str, query: Select[*tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """Alle Zeilen der Abfrage, in einer eigenen Verbindung."""
    with create_engine(url, poolclass=NullPool).connect() as connection:
        return [tuple(row) for row in connection.execute(query)]


def ids_and_titles(url: str) -> list[tuple[Any, ...]]:
    """Was von den Notizen gespeichert ist, nach Kennung geordnet und ohne Repository gelesen."""
    return rows(url, select(NoteRow.id, NoteRow.title).order_by(NoteRow.id))


def tables(url: str) -> set[str]:
    """Die Tabellen der Datenbank ohne die Buchhaltung der Migrationen."""
    return set(inspect(create_engine(url, poolclass=NullPool)).get_table_names()) - {"alembic_version"}
