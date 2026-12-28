"""Regeln für den Datenbankzugriff, die der Linter nicht sieht.

Aufruf: `python -m python_service_kit.policy <pfad> …`
Exit 1: eine Regel ist verletzt; je Fund eine Zeile mit Datei und Zeile. Exit 2: falscher Aufruf.
"""

import sys
from collections.abc import Sequence


def main(arguments: Sequence[str]) -> int:
    """Prüft jede Python-Datei unter diesen Pfaden und liefert den Exit-Code."""
    raise NotImplementedError


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
