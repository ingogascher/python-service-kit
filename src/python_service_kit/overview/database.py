"""Liest das Schema nach allen Migrationen aus einer frischen Datenbank eines Wegwerf-PostgreSQL."""

from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql

from python_service_kit.overview.errors import OverviewError
from python_service_kit.overview.mermaid import Column, ERDiagram, Relation, Table

type Connection = psycopg.Connection[tuple[str, ...]]

# Tabellen in public heißen ohne ihr Schema. contype: p Primärschlüssel, f Fremdschlüssel, u eindeutig.
COLUMNS = """
SELECT CASE n.nspname WHEN 'public' THEN '' ELSE n.nspname || '.' END || c.relname, a.attname,
       pg_catalog.format_type(a.atttypid, a.atttypmod),
       coalesce((SELECT string_agg(k.contype::text, '') FROM pg_catalog.pg_constraint k
                 WHERE k.conrelid = c.oid AND a.attnum = ANY (k.conkey)), '')
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
WHERE c.relkind IN ('r', 'p') AND NOT c.relispartition
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
ORDER BY 1, a.attnum
"""
RELATIONS = """
SELECT CASE n.nspname WHEN 'public' THEN '' ELSE n.nspname || '.' END || c.relname,
       CASE tn.nspname WHEN 'public' THEN '' ELSE tn.nspname || '.' END || t.relname,
       (SELECT string_agg(a.attname, ', ' ORDER BY p.position)
        FROM unnest(k.conkey) WITH ORDINALITY AS p (number, position)
        JOIN pg_catalog.pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = p.number)
FROM pg_catalog.pg_constraint k
JOIN pg_catalog.pg_class c ON c.oid = k.conrelid
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_class t ON t.oid = k.confrelid
JOIN pg_catalog.pg_namespace tn ON tn.oid = t.relnamespace
WHERE k.contype = 'f' AND k.conparentid = 0
ORDER BY 1, 2, 3
"""
KEY_NAMES = {"p": "PK", "f": "FK", "u": "UK"}


def schema_after(url: str, migrations: Sequence[Path]) -> ERDiagram:
    """Das Schema nach diesen Migrationen; die Datenbank dafür entsteht neu und verschwindet wieder."""
    name = f"overview_{uuid4().hex}"
    try:
        with psycopg.connect(url, autocommit=True) as server:
            server.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            try:
                with psycopg.connect(url, dbname=name, autocommit=True) as database:
                    for migration in migrations:
                        _apply(database, migration)
                    return _read_schema(database)
            finally:
                server.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
    except psycopg.Error as error:
        raise OverviewError(f"datenmodell: Wegwerf-PostgreSQL: {error}") from error


def _apply(database: Connection, migration: Path) -> None:
    try:
        database.execute(migration.read_bytes())
    except psycopg.Error as error:
        raise OverviewError(f"datenmodell: {migration}: {error}") from error


def _read_schema(database: Connection) -> ERDiagram:
    columns: defaultdict[str, list[Column]] = defaultdict(list)
    for table, column, kind, constraints in database.execute(COLUMNS):
        keys = [name for constraint, name in KEY_NAMES.items() if constraint in constraints]
        columns[table].append(Column(column, kind, ", ".join(keys)))
    return ERDiagram(
        tables=tuple(Table(table, tuple(found)) for table, found in columns.items()),
        relations=tuple(Relation(*row) for row in database.execute(RELATIONS)),
    )
