"""Liest den Quelltext eines Service, ohne ihn auszuführen: Module, Importe, Zeichenketten, Datenobjekte."""

import ast
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel

from python_service_kit.overview.errors import OverviewError
from python_service_kit.overview.project import files

DATA_MARKER = "# overview:data"

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


class Module(BaseModel, frozen=True, arbitrary_types_allowed=True):
    """Ein Modul des Service unter seinem Importnamen."""

    name: str
    is_package: bool
    lines: tuple[str, ...]
    tree: ast.Module

    def imports(self) -> Iterator[str]:
        """Die importierten Namen; bei `from a import b` sowohl `a` als auch `a.b` (Modul oder Name darin)."""
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                yield from (alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                source = self._absolute(node)
                yield source
                yield from (f"{source}.{alias.name}" for alias in node.names)

    def _absolute(self, node: ast.ImportFrom) -> str:
        """Das Modul hinter `from`, ein relatives aufgelöst."""
        if node.level == 0:
            return node.module or ""
        package = self.name.split(".")
        kept = len(package) - node.level + (1 if self.is_package else 0)
        return ".".join([*package[:kept], *([node.module] if node.module else [])])


def parse(file: Path) -> tuple[str, ast.Module]:
    """Text und Syntaxbaum einer Python-Datei."""
    text = file.read_text(encoding="utf-8")
    try:
        return text, ast.parse(text)
    except SyntaxError as error:
        raise OverviewError(f"übersicht: {file} ist kein gültiges Python: {error}") from error


def read_modules(source_root: Path) -> dict[str, Module]:
    """Die Module unter der Quellwurzel nach Importnamen."""
    modules = {}
    for file in files(source_root, "*.py"):
        text, tree = parse(file)
        parts = file.relative_to(source_root).with_suffix("").parts
        is_package = parts[-1] == "__init__"
        name = ".".join(parts[:-1] if is_package else parts)
        modules[name] = Module(name=name, is_package=is_package, lines=tuple(text.splitlines()), tree=tree)
    return modules


def string_literals(node: ast.AST) -> set[str]:
    """Die Zeichenketten darin, ohne Docstrings."""
    docstrings = {id(n.value) for n in ast.walk(node) if isinstance(n, ast.Expr)}
    return {
        n.value
        for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    }


def used_strings(own: Sequence[Module], shared: Iterable[Module]) -> set[str]:
    """Die Zeichenketten der eigenen Module und dessen, was sie aus den gemeinsam genutzten Modulen aufrufen.

    Zugeordnet wird über den Namen: `outbox.send(…)` zählt jede Funktion, Methode oder Konstante `send` der
    gemeinsam genutzten Module mit, samt dem, was diese ihrerseits aufruft.
    """
    definitions = _definitions(shared)
    strings = {literal for module in own for literal in string_literals(module.tree)}
    open_names = {name for module in own for name in _referenced_names(module.tree)}
    seen: set[str] = set()
    while open_names:
        name = open_names.pop()
        seen.add(name)
        for node in definitions.get(name, ()):
            strings |= string_literals(node)
            open_names |= _referenced_names(node) - seen
    return strings


def _referenced_names(node: ast.AST) -> set[str]:
    names = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.Attribute):
            names.add(n.attr)
        elif isinstance(n, ast.ImportFrom):
            names |= {alias.name for alias in n.names}
    return names


def _definitions(modules: Iterable[Module]) -> Mapping[str, Sequence[ast.AST]]:
    """Was die Module auf oberster Ebene und als Methoden festlegen, nach Namen."""
    found: defaultdict[str, list[ast.AST]] = defaultdict(list)
    for module in modules:
        for statement in module.tree.body:
            if isinstance(statement, ast.ClassDef):
                _add_class(found, statement)
            elif isinstance(statement, FUNCTIONS):
                found[statement.name].append(statement)
            elif isinstance(statement, ast.Assign | ast.AnnAssign):
                for name in _assigned_names(statement):
                    found[name].append(statement)
    return found


def _add_class(found: defaultdict[str, list[ast.AST]], statement: ast.ClassDef) -> None:
    """Methoden unter ihrem Namen; die Klasse selbst steht für ihre Attribute und den Konstruktor."""
    for member in statement.body:
        if isinstance(member, FUNCTIONS):
            found[member.name].append(member)
            if member.name != "__init__":
                continue
        found[statement.name].append(member)


def _assigned_names(statement: ast.Assign | ast.AnnAssign) -> list[str]:
    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
    return [target.id for target in targets if isinstance(target, ast.Name)]


class DataObject(BaseModel, frozen=True):
    """Eine mit `# overview:data` markierte Klasse und ihre Felder (Name, Typ)."""

    name: str
    fields: tuple[tuple[str, str], ...]


def data_objects(module: Module) -> list[DataObject]:
    """Die Klassen des Moduls, unmittelbar über denen (samt Dekoratoren) die Markierung steht."""
    return [
        DataObject(name=node.name, fields=_annotated_fields(node))
        for node in module.tree.body
        if isinstance(node, ast.ClassDef) and _is_marked(module, node)
    ]


def _is_marked(module: Module, node: ast.ClassDef) -> bool:
    first_line = min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])
    return first_line > 1 and module.lines[first_line - 2].strip() == DATA_MARKER


def _annotated_fields(node: ast.ClassDef) -> tuple[tuple[str, str], ...]:
    return tuple(
        (member.target.id, ast.unparse(member.annotation))
        for member in node.body
        if isinstance(member, ast.AnnAssign) and isinstance(member.target, ast.Name)
    )
