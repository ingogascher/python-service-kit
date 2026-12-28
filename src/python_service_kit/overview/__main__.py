"""Befehl der Übersicht: `python -m python_service_kit.overview generate|check <verzeichnis>`.

`make docs` ruft generate auf, das Gate check. Exit 1: rot (Übersicht veraltet, Fehler), 2: falscher Aufruf.
"""

import sys
from collections.abc import Sequence
from pathlib import Path

from python_service_kit.overview import OverviewError, check, generate
from python_service_kit.overview.database import schema_after

USAGE = "Aufruf: python -m python_service_kit.overview generate|check <verzeichnis>"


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
            generate(root, schema_after)
        elif hint := check(root):
            print(hint)
    except OverviewError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
