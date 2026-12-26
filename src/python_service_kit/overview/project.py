"""Das Repo eines Service: Angaben aus der `pyproject.toml` und seine Verzeichnisse."""

import os
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from python_service_kit.overview.errors import OverviewError

# Nie durchsucht, wie Verzeichnisse mit Punkt und eingebettete Repos (die Verträge): fremder Code, Fixtures.
SKIPPED_DIRECTORIES = frozenset({"node_modules", "testdata", "venv"})


@dataclass(frozen=True)
class Project:
    """Was die `pyproject.toml` über den Service sagt, auch unter `[tool.python-service-kit.overview]`."""

    root: Path
    name: str  # der Name im Vertrag: Datei des OpenAPI-Vertrags, Absender und Empfänger in der Registry
    description: str
    app: str  # `modul:name` der FastAPI-App oder der Funktion, die sie baut
    bookkeeping: str  # die Tabelle, in der der Service angewandte Migrationen vermerkt


def read_project(root: Path) -> Project:
    """Liest die Angaben des Service unter `root`."""
    file = root / "pyproject.toml"
    try:
        content = tomllib.loads(file.read_text(encoding="utf-8"))
        project = content["project"]
        name = project["name"]
    except (OSError, tomllib.TOMLDecodeError, KeyError) as error:
        raise OverviewError(f"übersicht: {file} nicht lesbar oder ohne [project] name: {error}") from error
    settings = content.get("tool", {}).get("python-service-kit", {}).get("overview", {})
    return Project(
        root=root,
        name=settings.get("name", name),
        description=" ".join(project.get("description", "").split()),
        app=settings.get("app", "main:app"),
        bookkeeping=settings.get("migrations-table", "schema_migrations"),
    )


def directories(root: Path) -> Iterator[Path]:
    """`root` und die Verzeichnisse darunter, die eigenen Code des Service enthalten können, sortiert."""
    for path, names, _ in os.walk(root):
        directory = Path(path)
        names[:] = sorted(n for n in names if not _is_skipped(directory / n))
        yield directory


def files(root: Path, pattern: str) -> list[Path]:
    """Die Dateien in diesen Verzeichnissen, deren Name zum Muster passt, sortiert."""
    return sorted(file for directory in directories(root) for file in directory.glob(pattern))


def _is_skipped(directory: Path) -> bool:
    hidden = directory.name.startswith(".") or directory.name in SKIPPED_DIRECTORIES
    return hidden or (directory / ".git").exists()
