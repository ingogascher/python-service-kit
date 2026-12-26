"""Diagramme der Übersicht als Mermaid-Blöcke, die GitHub darstellt."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

# Die Grenzen von Mermaid (maxTextSize, maxEdges): Ein Diagramm darüber stellt GitHub nicht dar.
MAX_CHARS = 50_000
MAX_EDGES = 500
NOT_IN_WORD = re.compile(r"[^A-Za-z0-9_\-\[\]()]+")


@dataclass(frozen=True)
class Column:
    """Eine Spalte; `key` ist PK, FK, UK, eine Verbindung davon („PK, FK“) oder leer."""

    name: str
    type: str
    key: str = ""


@dataclass(frozen=True)
class Table:
    """Eine Tabelle des ER-Diagramms."""

    name: str
    columns: tuple[Column, ...]


@dataclass(frozen=True)
class Relation:
    """Viele Zeilen von `source` verweisen über `label` auf eine Zeile von `target`."""

    source: str
    target: str
    label: str


@dataclass(frozen=True)
class ERDiagram:
    """Tabellen einer Datenbank und ihre Beziehungen."""

    tables: tuple[Table, ...]
    relations: tuple[Relation, ...]

    def block(self) -> str:
        """Der Mermaid-Block des Diagramms."""
        lines = ["erDiagram"]
        for table in self.tables:
            lines.append(f"    {_word(table.name)} {{")
            lines += [f"        {_word(c.type)} {_word(c.name)} {c.key}".rstrip() for c in table.columns]
            lines.append("    }")
        lines += [
            f"    {_word(r.source)} }}o--|| {_word(r.target)} : {_quoted(r.label)}" for r in self.relations
        ]
        return _fenced(lines)


@dataclass(frozen=True)
class Target:
    """Wovon ein Slice abhängt; `group` ist der Titel des Rahmens, in dem es steht, leer: keiner."""

    label: str
    group: str = ""
    is_database: bool = False


@dataclass(frozen=True)
class SliceNode:
    """Ein Slice und wovon er abhängt."""

    name: str
    targets: tuple[Target, ...]


def slice_charts(slices: Sequence[SliceNode]) -> list[str]:
    """Die Slices mit ihren Abhängigkeiten als flowchart, auf so viele Blöcke verteilt, wie Mermaid verlangt.

    Jeder Block zeigt seine Slices mit allem, wovon sie abhängen: Keine Kante verbindet zwei Blöcke.
    """
    parts: list[list[SliceNode]] = [[]]
    for node in slices:
        if parts[-1] and not _fits([*parts[-1], node]):
            parts.append([])
        parts[-1].append(node)
    return [_slice_chart(part) for part in parts]


def _fits(slices: Sequence[SliceNode]) -> bool:
    edges = sum(len(node.targets) for node in slices)
    return edges <= MAX_EDGES and len(_slice_chart(slices)) < MAX_CHARS


def _slice_chart(slices: Sequence[SliceNode]) -> str:
    ids = {t: f"t{n}" for n, t in enumerate(dict.fromkeys(t for node in slices for t in node.targets), 1)}
    groups = {"Slices": [f"s{number}[{_quoted(node.name)}]" for number, node in enumerate(slices, 1)]}
    for target, target_id in ids.items():
        groups.setdefault(target.group, []).append(target_id + _shape(target))
    ungrouped = [f"    {node}" for node in groups.pop("", [])]
    frames = [line for number, group in enumerate(groups.items(), 1) for line in _frame(number, *group)]
    return _fenced(["flowchart LR", *frames, *ungrouped, *_edges(slices, ids)])


def _edges(slices: Sequence[SliceNode], ids: Mapping[Target, str]) -> list[str]:
    return [f"    s{number} --> {ids[t]}" for number, node in enumerate(slices, 1) for t in node.targets]


def _frame(number: int, title: str, nodes: Sequence[str]) -> list[str]:
    """Ein Rahmen (subgraph) um Knoten."""
    return [f"    subgraph g{number} [{_quoted(title)}]", *(f"        {node}" for node in nodes), "    end"]


def _shape(target: Target) -> str:
    return f"[({_quoted(target.label)})]" if target.is_database else f"[{_quoted(target.label)}]"


def _quoted(label: str) -> str:
    """Eine Beschriftung in Anführungszeichen; eines darin wird #quot;."""
    return '"' + label.replace('"', "#quot;") + '"'


def _word(text: str) -> str:
    """Ein Name oder Typ als ein Wort: „timestamp with time zone“ → „timestamp_with_time_zone“."""
    return NOT_IN_WORD.sub("_", text).strip("_")


def _fenced(lines: Sequence[str]) -> str:
    return "\n".join(["```mermaid", *lines, "```"])
