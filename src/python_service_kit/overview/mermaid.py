"""Diagramme der Übersicht als Mermaid-Blöcke, die GitHub darstellt."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Column:
    """Eine Spalte; `key` ist PK, FK, UK, eine Verbindung davon („PK, FK“) oder leer."""

    name: str
    type: str
    key: str = ""


@dataclass(frozen=True)
class Table:
    """Eine Tabelle des ER-Diagramms."""

    name: str
    columns: tuple[Column, ...]


@dataclass(frozen=True)
class Relation:
    """Viele Zeilen von `source` verweisen über `label` auf eine Zeile von `target`."""

    source: str
    target: str
    label: str


@dataclass(frozen=True)
class ERDiagram:
    """Tabellen einer Datenbank und ihre Beziehungen."""

    tables: tuple[Table, ...]
    relations: tuple[Relation, ...]
