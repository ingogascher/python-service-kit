"""Die Migrationen eines Service und das Datenmodell, das nach ihnen besteht."""

import ast
import hashlib
import sys
from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel

from python_service_kit.migrations import BrokenChain, read_chain
from python_service_kit.overview.code import parse
from python_service_kit.overview.errors import OverviewError
from python_service_kit.overview.project import files


class Migrations(BaseModel, frozen=True):
    """Die Migrationen von Alembic aus dem Verzeichnis namens `migrations`, in der Reihenfolge ihrer Kette."""

    root: Path
    files: tuple[Path, ...]

    @property
    def directory(self) -> str:
        """Wo sie liegen, relativ zum Repo."""
        return self.files[0].parent.relative_to(self.root).as_posix()

    def checksum(self) -> str:
        """SHA-256 über Name und Inhalt jeder Migration: So prüft das Gate das Datenmodell ohne Datenbank."""
        digest = hashlib.sha256()
        for file in self.files:
            content = file.read_bytes()
            digest.update(f"{file.relative_to(self.root).as_posix()}\0{len(content)}\0".encode())
            digest.update(content)
        return digest.hexdigest()

    def tables(self) -> list[str]:
        """Die Tabellen, die sie anlegen und nicht wieder entfernen, nach Namen."""
        found: set[str] = set()
        for file in self.files:
            for action, tables in _table_changes(file):
                found = found | tables if action == "create_table" else found - tables
        return sorted(found)


def find_migrations(root: Path) -> Migrations:
    """Die Migrationen des Service unter `root`; keine, wenn er keine Datenbank hat."""
    # Das Lesen lädt sie; dabei soll kein Bytecode im Repo entstehen.
    sys.dont_write_bytecode = True
    directories = {file.parent for file in files(root, "*.py") if file.parent.name == "migrations"}
    if not directories:
        return Migrations(root=root, files=())
    if len(directories) > 1:
        raise OverviewError(
            f"datenmodell: mehrere Verzeichnisse mit Migrationen: {sorted(map(str, directories))}"
        )
    try:
        return Migrations(root=root, files=tuple(read_chain(directories.pop()).files()))
    except BrokenChain as error:
        raise OverviewError(f"datenmodell: {error}") from error


def _table_changes(migration: Path) -> Iterator[tuple[str, set[str]]]:
    """Jedes `op.create_table("…")` und `op.drop_table("…")` in `upgrade`, der Reihe nach."""
    _, tree = parse(migration)
    upgrade = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "upgrade"]
    calls = [node for function in upgrade for node in ast.walk(function) if isinstance(node, ast.Call)]
    for call in sorted(calls, key=lambda call: call.lineno):
        match call:
            case ast.Call(
                func=ast.Attribute(attr="create_table" | "drop_table" as action),
                args=[ast.Constant(value=str(table)), *_],
            ):
                yield action, {table}
