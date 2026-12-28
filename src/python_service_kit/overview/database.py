"""Liest das Schema nach allen Migrationen aus einer Wegwerf-Datenbank, einer SQLite-Datei."""

from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sqlalchemy import CHAR, Inspector, NullPool, create_engine, inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.types import TypeEngine

from python_service_kit.database import MigrationFailed, migrate
from python_service_kit.overview.errors import OverviewError
from python_service_kit.overview.mermaid import Column, ERDiagram, Relation, Table

# So legt SQLAlchemy den Typ `Uuid` an, wo die Datenbank keinen eigenen dafür hat.
_UUID_LENGTH = 32


def schema_after(migrations: Sequence[Path]) -> ERDiagram:
    """Das Schema nach diesen Migrationen eines Verzeichnisses, mit den allgemeinen Namen der Typen."""
    with TemporaryDirectory() as directory:
        url = f"sqlite:///{Path(directory) / 'overview.db'}"
        try:
            migrate(url, migrations[0].parent)
            return _read_schema(inspect(create_engine(url, poolclass=NullPool)))
        except (MigrationFailed, SQLAlchemyError) as error:
            raise OverviewError(f"datenmodell: {error}") from error


def _read_schema(database: Inspector) -> ERDiagram:
    names = sorted(database.get_table_names())
    return ERDiagram(
        tables=tuple(Table(name=name, columns=_columns(database, name)) for name in names),
        relations=tuple(
            Relation(source=name, target=key["referred_table"], label=", ".join(key["constrained_columns"]))
            for name in names
            for key in sorted(database.get_foreign_keys(name), key=lambda key: key["constrained_columns"])
        ),
    )


def _columns(database: Inspector, table: str) -> tuple[Column, ...]:
    keys = {
        "PK": database.get_pk_constraint(table)["constrained_columns"],
        "FK": [name for key in database.get_foreign_keys(table) for name in key["constrained_columns"]],
        "UK": [name for unique in database.get_unique_constraints(table) for name in unique["column_names"]],
    }
    return tuple(
        Column(
            name=column["name"],
            type=_type_name(column["type"]),
            key=", ".join(key for key, columns in keys.items() if column["name"] in columns),
        )
        for column in database.get_columns(table)
    )


def _type_name(kind: TypeEngine[Any]) -> str:
    """Der Name, unter dem SQLAlchemy den Typ für jede Datenbank kennt, etwa `Text` oder `DateTime`."""
    if isinstance(kind, CHAR) and kind.length == _UUID_LENGTH:
        return "Uuid"
    return type(kind.as_generic()).__name__
