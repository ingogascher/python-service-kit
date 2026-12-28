"""Hilfe für die Tests eines Service (Zusatz `[database]`): je Test eine eigene, leere Datenbank."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sqlalchemy import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from python_service_kit.database import open_database


@contextmanager
def empty_database(server: str = "") -> Iterator[str]:
    """Die Adresse einer neuen, leeren Datenbank; danach ist sie wieder weg.

    Ohne Angabe eine SQLite-Datei; mit der Adresse eines Wegwerf-PostgreSQL ein eigenes Schema darin.
    """
    if server:
        with _own_schema(server) as url:
            yield url
    else:
        with TemporaryDirectory() as directory:
            yield f"sqlite:///{Path(directory) / 'test.db'}"


@contextmanager
def _own_schema(server: str) -> Iterator[str]:
    name = f"test_{uuid4().hex}"
    with closing(open_database(server)) as database:
        with database.transaction() as session:
            session.execute(CreateSchema(name))
        try:
            url = make_url(server).update_query_dict({"options": f"-csearch_path={name}"})
            yield url.render_as_string(hide_password=False)
        finally:
            with database.transaction() as session:
                session.execute(DropSchema(name, cascade=True))
