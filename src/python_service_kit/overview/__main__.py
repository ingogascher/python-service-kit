"""Befehl der Übersicht: `python -m python_service_kit.overview generate|check <verzeichnis>`.

`make docs` ruft generate auf (mit Migrationen braucht es ein Wegwerf-PostgreSQL unter `TEST_DATABASE_URL`),
das Gate check. Exit 1: rot (Übersicht veraltet, Fehler), 2: falscher Aufruf.
"""

import os
import sys
from collections.abc import Sequence
from pathlib import Path

from python_service_kit.overview import OverviewError, check, generate
from python_service_kit.overview.database import schema_after
from python_service_kit.overview.mermaid import ERDiagram

USAGE = "Aufruf: python -m python_service_kit.overview generate|check <verzeichnis>"
DATABASE_VARIABLE = "TEST_DATABASE_URL"


def main(arguments: Sequence[str]) -> int:
    """Führt den Befehl aus und liefert den Exit-Code."""
    match arguments:
        case ["generate" | "check" as command, directory]:
            root = Path(directory).resolve()
        case _:
            print(USAGE, file=sys.stderr)
            return 2
    try:
        if command == "generate":
            generate(root, _schema_from_throwaway_database)
        elif hint := check(root):
            print(hint)
    except OverviewError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def _schema_from_throwaway_database(migrations: Sequence[Path]) -> ERDiagram:
    url = os.environ.get(DATABASE_VARIABLE)
    if not url:
        raise OverviewError(f"datenmodell: {DATABASE_VARIABLE} fehlt — die Adresse eines Wegwerf-PostgreSQL")
    return schema_after(url, migrations)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
