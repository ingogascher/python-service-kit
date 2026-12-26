"""Liest die Slices eines Service: die Pakete unter `features/` und wovon sie abhängen."""

import ast
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from python_service_kit.overview.code import (
    DataObject,
    Module,
    data_objects,
    read_modules,
    string_literals,
    used_strings,
)
from python_service_kit.overview.contract import Event
from python_service_kit.overview.mermaid import Target
from python_service_kit.overview.project import directories
from python_service_kit.overview.routes import Route

KIT = "python_service_kit"
KIT_GROUP = "Bausteine des Kits"
# Die Module eines Bausteins unter seinem Namen in der README des Kits; ein anderes Modul heißt wie es selbst.
KIT_BLOCKS = {"auth": "Token-Prüfung", "fastapi": "Token-Prüfung", "jwks": "Token-Prüfung"}
DATABASE_DRIVERS = frozenset({"asyncpg", "psycopg", "psycopg2", "sqlalchemy", "sqlmodel"})
DATABASE = Target("Datenbank", is_database=True)
BROKER = Target("Broker")


@dataclass(frozen=True)
class Slice:
    """Ein Paket unter `features/`; `sentence` ist leer, wenn sein Docstring fehlt."""

    name: str
    sentence: str
    targets: tuple[Target, ...]
    routes: tuple[Route, ...]
    events: tuple[Event, ...]
    tables: tuple[str, ...]
    data: tuple[DataObject, ...]


@dataclass(frozen=True)
class ServiceParts:
    """Was der ganze Service hat und sich auf seine Slices verteilt."""

    routes: Sequence[Route]
    events: Sequence[Event]
    tables: Sequence[str]


def read_slices(source_root: Path, parts: ServiceParts) -> tuple[Slice, ...]:
    """Die Slices nach Namen; keine, wenn es kein Verzeichnis `features/` gibt."""
    features = _features_package(source_root)
    modules = read_modules(source_root)
    prefix = f"{features}."
    names = {name.removeprefix(prefix).partition(".")[0] for name in modules if name.startswith(prefix)}
    return tuple(_read_slice(name, features, modules, parts) for name in sorted(names))


def _features_package(source_root: Path) -> str:
    """Der Importname des ersten Verzeichnisses `features/` außerhalb der Tests."""
    for directory in directories(source_root):
        package = directory.relative_to(source_root).parts
        if directory.name == "features" and "tests" not in package:
            return ".".join(package)
    return "features"


def _read_slice(name: str, features: str, modules: Mapping[str, Module], parts: ServiceParts) -> Slice:
    package = f"{features}.{name}"
    own = [module for module in modules.values() if _is_in(module.name, package)]
    shared = _reached_shared_modules(own, modules, features)
    strings = used_strings(own, shared)
    events = tuple(event for event in parts.events if event.name in strings)
    return Slice(
        name=name,
        sentence=_first_sentence(modules.get(package)),
        targets=_targets([*own, *shared], has_events=bool(events)),
        routes=tuple(route for route in parts.routes if _is_in(route.module, package)),
        events=events,
        tables=_used_tables([*own, *shared], parts.tables),
        data=tuple(found for module in own for found in data_objects(module)),
    )


def _is_in(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


def _first_sentence(package: Module | None) -> str:
    docstring = " ".join((ast.get_docstring(package.tree) or "").split()) if package else ""
    sentence, dot, _ = docstring.partition(". ")
    return sentence + dot.strip()


def _reached_shared_modules(
    own: Iterable[Module], modules: Mapping[str, Module], features: str
) -> list[Module]:
    """Die gemeinsam genutzten Module, die der Slice importiert, direkt oder über andere davon."""
    reached: dict[str, Module] = {}
    waiting = list(own)
    while waiting:
        for name in waiting.pop().imports():
            if name in modules and name not in reached and not _is_in(name, features):
                reached[name] = modules[name]
                waiting.append(modules[name])
    return list(reached.values())


def _targets(modules: Iterable[Module], *, has_events: bool) -> tuple[Target, ...]:
    """Datenbank, Broker und Bausteine des Kits, in dieser Reihenfolge."""
    imported = {name for module in modules for name in module.imports()}
    uses_database = DATABASE_DRIVERS & {name.partition(".")[0] for name in imported}
    return (
        *([DATABASE] if uses_database else []),
        *([BROKER] if has_events else []),
        *(Target(block, group=KIT_GROUP) for block in _kit_blocks(imported)),
    )


def _kit_blocks(imported: Iterable[str]) -> list[str]:
    paths = [name.split(".") for name in imported]
    modules = {path[1] for path in paths if path[0] == KIT and len(path) > 1}
    return sorted({KIT_BLOCKS.get(module, module) for module in modules})


def _used_tables(modules: Iterable[Module], tables: Iterable[str]) -> tuple[str, ...]:
    """Die Tabellen, deren Name als Wort in einer Zeichenkette der Module steht: eine Näherung."""
    text = "\n".join(literal for module in modules for literal in string_literals(module.tree))
    return tuple(table for table in tables if re.search(rf"\b{re.escape(table)}\b", text))
