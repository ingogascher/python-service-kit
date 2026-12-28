"""Wegwerf-Datenbanken: je Test eine eigene leere, danach wieder weg."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from sqlalchemy import NullPool, create_engine, inspect, select

from tests.notes_store import NoteRow

# Jeder Test mit Datenbank läuft auf beiden (049 S-002).
DATABASES = [pytest.param("sqlite"), pytest.param("postgres", marks=pytest.mark.postgres)]


@contextmanager
def empty(database: str) -> Iterator[str]:
    """Die Adresse einer neuen, leeren Datenbank dieser Art."""
    if database == "postgres":
        with empty_database() as address:
            yield address
    else:
        with TemporaryDirectory() as directory:
            yield f"sqlite:///{Path(directory) / 'test.db'}"


def ids_and_titles(url: str) -> list[tuple[str, str | None]]:
    """Was von den Notizen gespeichert ist, nach Kennung geordnet und ohne das Kit gelesen."""
    with create_engine(url, poolclass=NullPool).connect() as connection:
        found = connection.execute(select(NoteRow.id, NoteRow.title).order_by(NoteRow.id))
        return [(note_id, title) for note_id, title in found]


def tables(url: str) -> set[str]:
    """Die Tabellen der Datenbank ohne die Buchhaltung der Migrationen."""
    engine = create_engine(url, poolclass=NullPool)
    return set(inspect(engine).get_table_names()) - {"alembic_version", "schema_migrations"}


@contextmanager
def empty_database() -> Iterator[str]:
    """Die Adresse einer neuen, leeren Datenbank."""
    server = os.environ["TEST_DATABASE_URL"]
    name = f"test_{uuid4().hex}"
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield urlsplit(server)._replace(path=f"/{name}").geturl()
        finally:
            connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def rows(url: str, query: str) -> list[tuple[Any, ...]]:
    """Alle Zeilen der Abfrage, in einer eigenen Verbindung."""
    with psycopg.connect(url) as connection:
        return connection.execute(query.encode()).fetchall()


def execute(url: str, statement: str) -> None:
    """Führt die Anweisung in einer eigenen Transaktion aus."""
    with psycopg.connect(url) as connection:
        connection.execute(statement.encode())
