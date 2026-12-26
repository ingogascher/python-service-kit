"""Erzeugt die Übersicht und vergleicht die eingecheckte mit dem, was jetzt entstünde."""

from collections.abc import Callable, Sequence
from pathlib import Path

from python_service_kit.overview.mermaid import ERDiagram

# Liest das Schema einer Datenbank, auf die genau diese Migrationen in dieser Reihenfolge angewandt sind.
type SchemaReader = Callable[[Sequence[Path]], ERDiagram]


class OverviewError(Exception):
    """Die Übersicht lässt sich nicht erzeugen oder ist veraltet; die Meldung sagt, was zu tun ist."""


def generate(root: Path, read_schema: SchemaReader) -> None:
    """Schreibt die Übersicht des Service unter `root` neu; Unverändertes bleibt Byte für Byte gleich."""
    raise NotImplementedError


def check(root: Path) -> str:
    """Prüft die eingecheckte Übersicht, ohne Datenbank und ohne eine Datei zu ändern; liefert einen Hinweis.

    Der Hinweis ist leer, wenn sie aktuell ist; ist sie veraltet, nennt der `OverviewError` die Dateien.
    """
    raise NotImplementedError
