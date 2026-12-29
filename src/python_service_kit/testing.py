"""Hilfe für die Tests eines Service (Zusatz `[database]`): eine leere Datenbank, eine ausgefallene."""

from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sqlalchemy import NullPool, column, create_engine, func, make_url, select, table
from sqlalchemy.schema import CreateSchema, DropSchema

from python_service_kit.database import open_database

# Die Verbindungen eines PostgreSQL-Servers.
_ACTIVITY = table("pg_stat_activity", column("pid"), column("datname"))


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


@contextmanager
def database_away(url: str) -> Iterator[None]:
    """Solange beendet das PostgreSQL der Tests jede Verbindung zu dieser Datenbank und lässt keine neue zu.

    Das trifft auch alle anderen Schemas darin. Der Benutzer braucht die Rechte eines Superusers.
    """
    name = make_url(url).database
    others = select(func.pg_terminate_backend(_ACTIVITY.c.pid)).where(_ACTIVITY.c.datname == name)
    # Gefragt aus einer anderen Datenbank desselben Servers: Diese lässt niemanden herein.
    server = create_engine(make_url(url).set(database="postgres", query={}), poolclass=NullPool)

    def allow(connections: bool) -> None:
        with server.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            admission = f'ALTER DATABASE "{name}" ALLOW_CONNECTIONS {connections}'
            connection.exec_driver_sql(admission)  # policy: allow — nur PostgreSQL kann alle abweisen

    allow(False)
    try:
        with server.connect() as connection:
            connection.execute(others)
        yield
    finally:
        allow(True)
