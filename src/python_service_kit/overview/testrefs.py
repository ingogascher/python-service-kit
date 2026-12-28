"""Findet die Tests mit Testverweis: `NNN TC-###` im Test oder im Kommentar darüber, `tc_NNN_###` im Namen."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel

from python_service_kit.overview.code import FUNCTIONS, parse
from python_service_kit.overview.project import files

REFERENCE = re.compile(r"\b(\d{3}) TC-(\d{3,})\b")
REFERENCE_IN_NAME = re.compile(r"(?:^|_)tc_(\d{3})_(\d{3,})(?:_|$)")


class TestReference(BaseModel, frozen=True):
    """Ein Testverweis („054 TC-003“) und wo sein Test steht."""

    reference: str
    file: str
    line: int


def find_tests(root: Path) -> list[TestReference]:
    """Die pytest-Tests des Repos mit Testverweis, nach Verweis und Fundstelle."""
    found = set()
    for file in {*files(root, "test_*.py"), *files(root, "*_test.py")}:
        text, tree = parse(file)
        for node in ast.walk(tree):
            if isinstance(node, FUNCTIONS) and node.name.startswith("test"):
                place = file.relative_to(root).as_posix()
                found |= {
                    TestReference(reference=ref, file=place, line=node.lineno)
                    for ref in _references(node, text)
                }
    return sorted(found, key=lambda test: (test.reference, test.file, test.line))


def _references(node: ast.FunctionDef | ast.AsyncFunctionDef, text: str) -> Iterator[str]:
    """Die Verweise im Namen, im Test samt Dekoratoren und in den Kommentarzeilen direkt darüber."""
    lines = text.splitlines()
    first = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)]) - 1
    last = node.end_lineno
    while first > 0 and lines[first - 1].lstrip().startswith("#"):
        first -= 1
    found = REFERENCE_IN_NAME.findall(node.name) + REFERENCE.findall("\n".join(lines[first:last]))
    yield from (f"{project} TC-{number}" for project, number in found)
