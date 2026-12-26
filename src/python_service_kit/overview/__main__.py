"""Befehl der Übersicht: `python -m python_service_kit.overview generate|check <verzeichnis>`.

`make docs` ruft generate auf (mit Migrationen braucht es ein Wegwerf-PostgreSQL unter `TEST_DATABASE_URL`),
das Gate check. Exit 1: rot (Übersicht veraltet, Fehler), 2: falscher Aufruf.
"""

import sys
from collections.abc import Sequence


def main(arguments: Sequence[str]) -> int:
    """Führt den Befehl aus und liefert den Exit-Code."""
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
