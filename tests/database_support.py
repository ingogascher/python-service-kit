"""Die Notizen des Beispiel-Service in der Datenbank eines Tests, angelegt und gelesen ohne Repository."""

from contextlib import closing
from typing import Any

import pytest
from sqlalchemy import NullPool, Select, create_engine, inspect, select

from python_service_kit.database import open_database
from tests.notes_store import Base, NoteRow, StoredNote


@pytest.fixture
def url(empty_url: str) -> str:
    """Kurz für `empty_url`; aktiv über tests/conftest.py."""
    return empty_url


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
