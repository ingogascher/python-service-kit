"""Erzeugt die Übersicht und vergleicht die eingecheckte mit dem, was jetzt entstünde."""

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

from python_service_kit.overview.errors import OverviewError
from python_service_kit.overview.mermaid import ERDiagram
from python_service_kit.overview.pages import (
    DATA_MODEL_PAGE,
    README_PAGE,
    checksum_mark,
    data_model_page,
    readme_page,
)
from python_service_kit.overview.service import Service, read_service

OVERVIEW_DIRECTORY = Path("docs/overview")

# Liest das Schema einer Datenbank, auf die genau diese Migrationen in dieser Reihenfolge angewandt sind.
type SchemaReader = Callable[[Sequence[Path]], ERDiagram]


def generate(root: Path, read_schema: SchemaReader) -> None:
    """Schreibt die Übersicht des Service unter `root` neu; Unverändertes bleibt Byte für Byte gleich."""
    service = read_service(root)
    pages = {README_PAGE: readme_page(service)}
    if service.migrations.files:
        pages[DATA_MODEL_PAGE] = data_model_page(service, read_schema(service.migrations.files))
    directory = root / OVERVIEW_DIRECTORY
    directory.mkdir(parents=True, exist_ok=True)
    for file in _files(directory):
        if file.name not in pages:
            file.unlink()
    for name, content in pages.items():
        (directory / name).write_text(content, encoding="utf-8")


def check(root: Path) -> str:
    """Prüft die eingecheckte Übersicht, ohne Datenbank und ohne eine Datei zu ändern; liefert einen Hinweis.

    Der Hinweis ist leer, wenn sie aktuell ist; ist sie veraltet, nennt der `OverviewError` die Dateien.
    """
    service = read_service(root)
    checked_in = {file.name: file.read_text(encoding="utf-8") for file in _files(root / OVERVIEW_DIRECTORY)}
    if not checked_in:
        return (
            f"Übersicht: unter {OVERVIEW_DIRECTORY}/ ist noch nichts eingecheckt — erzeugen mit `make docs`"
        )
    stale = [f"  {OVERVIEW_DIRECTORY / name} {reason}" for name, reason in _stale_pages(service, checked_in)]
    if stale:
        raise OverviewError("\n".join(["übersicht veraltet:", *stale, "neu erzeugen mit `make docs`"]))
    return ""


def _stale_pages(service: Service, checked_in: dict[str, str]) -> Iterator[tuple[str, str]]:
    """Name und Grund je Seite, die nicht dem entspricht, was jetzt entstünde."""
    if checked_in.get(README_PAGE) != readme_page(service):
        yield README_PAGE, "ist veraltet" if README_PAGE in checked_in else "fehlt"
    expected = {README_PAGE}
    if service.migrations.files:
        expected.add(DATA_MODEL_PAGE)
        if checksum_mark(service) not in checked_in.get(DATA_MODEL_PAGE, ""):
            yield DATA_MODEL_PAGE, "passt nicht zu den Migrationen"
    yield from ((name, "wird nicht mehr erzeugt") for name in sorted(checked_in.keys() - expected))


def _files(directory: Path) -> list[Path]:
    return sorted(file for file in directory.iterdir() if file.is_file()) if directory.is_dir() else []
