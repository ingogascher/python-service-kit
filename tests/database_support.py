"""Wegwerf-Datenbanken: je Test eine eigene leere, danach wieder weg."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
from psycopg import sql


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
