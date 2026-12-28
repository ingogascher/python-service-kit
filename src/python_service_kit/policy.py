"""Regeln für den Datenbankzugriff, die der Linter nicht sieht.

Aufruf: `python -m python_service_kit.policy <pfad> …`
Abgelehnt sind SQL als Text in einem Aufruf, Angaben für nur eine Datenbank (`postgresql_where=…`) und
Ausnahmen ohne Grund. Eine Ausnahme steht in der Zeile, in der der Aufruf beginnt:
`# policy: allow — <grund>`, für den Linter `# noqa: TID251 — <grund>`.
Exit 1: eine Regel ist verletzt; je Fund eine Zeile mit Datei und Zeile. Exit 2: falscher Aufruf.
"""

import ast
import io
import re
import sys
import tokenize
from collections.abc import Iterator, Sequence
from pathlib import Path

USAGE = "Aufruf: python -m python_service_kit.policy <pfad> …"
# Die Regel des Linters für verbotene Importe; ihre Liste steht in `database-rules.toml`.
_IMPORT_RULE = "TID251"

_TAKES_A_STATEMENT = frozenset(
    {"execute", "executemany", "executescript", "scalar", "scalars", "stream", "stream_scalars"}
)
_TAKES_A_CONDITION = frozenset({"CheckConstraint", "Computed", "create_check_constraint"})
_ONE_DATABASE = re.compile(r"(?:postgresql|sqlite|mysql|mariadb|oracle|mssql)_\w+")

_ALLOWED = re.compile(r"#\s*policy:\s*allow\b(?P<reason>.*)")
_SILENCED = re.compile(
    r"#\s*noqa\b(?::\s*(?P<codes>[A-Z]+\d+(?:[\s,]+[A-Z]+\d+)*))?(?P<reason>.*)", re.IGNORECASE
)
_SILENCED_BEYOND_ITS_LINE = re.compile(
    r"#\s*(?:ruff|flake8):\s*(?:noqa|disable)\b(?P<codes>.*)", re.IGNORECASE
)

type Finding = tuple[int, str]


def main(arguments: Sequence[str]) -> int:
    """Prüft jede Python-Datei unter diesen Pfaden und liefert den Exit-Code."""
    paths = [Path(argument) for argument in arguments]
    missing = [str(path) for path in paths if not path.exists()]
    if missing or not paths:
        print(f"nicht gefunden: {', '.join(missing)}" if missing else USAGE, file=sys.stderr)
        return 2
    reported = [_report(file) for file in _files(paths)]
    return int(any(reported))


def _report(file: Path) -> bool:
    """Schreibt jeden Fund der Datei und sagt, ob es einen gab."""
    findings = _findings(file)
    for line, problem in findings:
        print(f"{file}:{line}: {problem}")
    return bool(findings)


def _files(paths: Sequence[Path]) -> list[Path]:
    """Die Python-Dateien darunter, ohne Verzeichnisse mit Punkt am Anfang."""
    return sorted({file for path in paths for file in _files_of(path)})


def _files_of(path: Path) -> Iterator[Path]:
    if path.is_file():
        yield path
    for file in path.rglob("*.py"):
        if not re.search(r"(?:^|/)\.", file.relative_to(path).as_posix()):
            yield file


def _findings(file: Path) -> list[Finding]:
    text = file.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return [(error.lineno or 1, "kein gültiges Python")]
    comments = _comments(text)
    in_calls = [found for found in _in_calls(tree) if not _ALLOWED.search(comments.get(found[0], ""))]
    in_comments = [(line, problem) for line, text in comments.items() if (problem := _exception_in(text))]
    return sorted([*in_calls, *in_comments])


def _comments(text: str) -> dict[int, str]:
    """Die Kommentare nach ihrer Zeile."""
    tokens = tokenize.generate_tokens(io.StringIO(text).readline)
    return {token.start[0]: token.string for token in tokens if token.type == tokenize.COMMENT}


def _exception_in(comment: str) -> str:
    """Was an der Ausnahme in diesem Kommentar verboten ist, leer: nichts."""
    if beyond := _SILENCED_BEYOND_ITS_LINE.search(comment):
        refused = _concerns_imports(beyond["codes"])
        return f"{_IMPORT_RULE} nur je Zeile ausnehmen, nicht für mehrere" if refused else ""
    if (allowed := _ALLOWED.search(comment)) and not _is_reason(allowed["reason"]):
        return "Ausnahme ohne Grund: `# policy: allow — <grund>`"
    silenced = _SILENCED.search(comment)
    if silenced and not _is_reason(silenced["reason"]) and _concerns_imports(silenced["codes"] or ""):
        return f"Ausnahme ohne Grund: `# noqa: {_IMPORT_RULE} — <grund>`"
    return ""


def _concerns_imports(codes: str) -> bool:
    """Ob die Ausnahme verbotene Importe durchlässt; ohne Angabe von Regeln gilt sie für alle."""
    named = re.findall(r"[A-Z]+\d*", codes.upper())
    return not named or any(_IMPORT_RULE.startswith(code) for code in named)


def _is_reason(text: str) -> bool:
    return re.search(r"\w", text) is not None


def _in_calls(tree: ast.Module) -> Iterator[Finding]:
    texts = _names_of_texts(tree)
    for call in _nodes(tree, ast.Call):
        if problem := _sql_in(call, texts):
            yield call.lineno, problem
        for name in filter(_ONE_DATABASE.fullmatch, (keyword.arg or "" for keyword in call.keywords)):
            yield call.lineno, f"`{name}` kennt nur eine Datenbank"


def _sql_in(call: ast.Call, texts: set[str]) -> str:
    """Was an diesem Aufruf verboten ist, leer: nichts."""
    # Der letzte Teil des Namens: `connection.execute` wie `execute`.
    called = ast.unparse(call.func).rpartition(".")[2]
    arguments = [*call.args, *(keyword.value for keyword in call.keywords)]
    if called == "exec_driver_sql":
        return "SQL direkt an die Verbindung: Abfragen baut der Query Builder"
    if called in _TAKES_A_STATEMENT and arguments and _is_text(arguments[0], texts):
        return "SQL als Text: Abfragen baut der Query Builder"
    if called in _TAKES_A_CONDITION and any(map(_is_condition, arguments)):
        return "SQL als Text in einer Bedingung"
    return ""


def _nodes[Node: ast.AST](tree: ast.Module, kind: type[Node]) -> Iterator[Node]:
    return (node for node in ast.walk(tree) if isinstance(node, kind))


def _names_of_texts(tree: ast.Module) -> set[str]:
    """Die Namen im Modul, denen ein Text zugewiesen ist."""
    texts = [
        target for node in _nodes(tree, ast.Assign) if _is_text(node.value, set()) for target in node.targets
    ]
    return {ast.unparse(target) for target in texts}


def _is_text(value: ast.expr, names: set[str]) -> bool:
    """Ob der Ausdruck ein Text ist, auch zusammengesetzt oder über einen dieser Namen."""
    match value:
        case ast.Constant(value=str() | bytes()) | ast.JoinedStr():
            return True
        case ast.Name(id=name):
            return name in names
        case ast.BinOp(left=left, right=right):
            return _is_text(left, names) or _is_text(right, names)
        case ast.Call(func=ast.Attribute(value=text)):  # "…".format(…), "…".encode()
            return _is_text(text, names)
    return False


def _is_condition(value: ast.expr) -> bool:
    """Ein Text mit Leerzeichen oder Vergleich: Ein bloßer Name benennt die Bedingung oder ihre Tabelle."""
    match value:
        case ast.Constant(value=str(text)):
            return re.search(r"[\s<>=(]", text) is not None
    return isinstance(value, ast.JoinedStr)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
