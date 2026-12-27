"""Reihenfolge der Migrationen: dieselbe beim Anwenden (`database`) und in der Übersicht (`overview`)."""

import re
from pathlib import Path


def by_number(path: Path) -> tuple[float, str]:
    """Die Nummer am Anfang des Namens, dann der Name; eine Datei ohne Nummer kommt zuletzt."""
    digits = re.match(r"\d+", path.name)
    return (int(digits[0]) if digits else float("inf")), path.name
