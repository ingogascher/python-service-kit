"""Die Migrationen eines Service und das Datenmodell, das nach ihnen besteht."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from python_service_kit.migrations import by_number
from python_service_kit.overview.project import files

TABLE_STATEMENT = re.compile(
    r'\b(CREATE|DROP)\s+TABLE\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?(?:\w+\.)?"?(\w+)"?', re.IGNORECASE
)


@dataclass(frozen=True)
class Migrations:
    """Die `.sql`-Dateien der Verzeichnisse namens `migrations`, in der Reihenfolge ihrer Nummer."""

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
            for action, table in TABLE_STATEMENT.findall(file.read_text(encoding="utf-8")):
                if action.upper() == "CREATE":
                    found.add(table)
                else:
                    found.discard(table)
        return sorted(found)


def find_migrations(root: Path) -> Migrations:
    """Die Migrationen des Service unter `root`; keine, wenn er keine Datenbank hat."""
    found = (file for file in files(root, "*.sql") if file.parent.name == "migrations")
    return Migrations(root, tuple(sorted(found, key=by_number)))
