"""Die Seiten der Übersicht. Das Haupt-Repo liest ihre Marken, sie sind dieselben wie bei Go-Services."""

from collections.abc import Iterator, Sequence

from python_service_kit.overview.contract import Event
from python_service_kit.overview.mermaid import ERDiagram, SliceNode, slice_charts
from python_service_kit.overview.service import DescribedRoute, Service
from python_service_kit.overview.slices import Slice

README_PAGE = "README.md"
DATA_MODEL_PAGE = "datenmodell.md"
GENERATED_NOTE = "Erzeugt mit `make docs` — nicht von Hand ändern."
NONE = "keine"
NO_DATABASE = "keine Datenbank"
GAP_NO_DESCRIPTION = "Lücke: keine Beschreibung"
GAP_NO_COMMENT = "Lücke: kein Paketkommentar"
GAP_NOT_IN_CONTRACT = "Lücke: nicht im Vertrag"
GAP_NO_SCHEMA = "Lücke: kein Schema"


def readme_page(service: Service) -> str:
    """Der Einstieg: Zweck, Slices, Wege, Events, Datenbank und Tests."""
    paragraphs = [
        f"# {service.name}",
        f"**Zweck:** {service.purpose or GAP_NO_DESCRIPTION}",
        GENERATED_NOTE,
        "## Slices",
        *_slice_section(service.slices),
        "## Wege",
        _route_table(service.routes),
        "## Events",
        *([_event_block(event) for event in service.events] or [NONE]),
        "## Datenbank",
        _database_section(service),
        "## Tests",
        "\n".join(f"- {t.reference} — `{t.file}:{t.line}`" for t in service.tests) or NONE,
    ]
    return "\n\n".join(paragraphs) + "\n"


def data_model_page(service: Service, schema: ERDiagram) -> str:
    """Das Datenmodell nach allen Migrationen, ohne deren Buchhaltung."""
    diagram = ERDiagram(
        tables=tuple(table for table in schema.tables if table.name != service.bookkeeping),
        relations=schema.relations,
    )
    paragraphs = [
        f"# Datenmodell: {service.name}",
        checksum_mark(service),
        f"{GENERATED_NOTE}\n\nStand nach allen Migrationen unter `{service.migrations.directory}/`, gelesen "
        "aus einer frischen Datenbank. Ändert sich eine Migration, ist die Seite veraltet, bis "
        "`make docs` sie neu erzeugt.",
        diagram.block(),
        f"[Zurück zur Übersicht]({README_PAGE})",
    ]
    return "\n\n".join(paragraphs) + "\n"


def checksum_mark(service: Service) -> str:
    """Die Zeile des Datenmodells, an der die Prüfung ohne Datenbank erkennt, ob es aktuell ist."""
    return f"<!-- Prüfsumme der Migrationen: {service.migrations.checksum()} -->"


def _slice_section(slices: Sequence[Slice]) -> Iterator[str]:
    if not slices:
        yield NONE
        return
    charts = slice_charts([SliceNode(name=s.name, targets=s.targets) for s in slices])
    for number, chart in enumerate(charts, 1):
        if len(charts) > 1:
            yield f"Teil {number} von {len(charts)}:"
        yield chart
    yield from (_slice_block(s) for s in slices)


def _slice_block(s: Slice) -> str:
    """Der aufklappbare Block eines Slice."""
    routes = "\n".join(f"- `{r.method} {r.path}` — {r.access}" for r in s.routes)
    data = [f"`{found.name}`\n\n{_table(['Feld', 'Typ'], found.fields)}" for found in s.data]
    paragraphs = [
        f"<details>\n<summary><b>{s.name}</b> — {s.sentence or GAP_NO_COMMENT}</summary>",
        *(["**Wege:**", routes] if routes else [f"**Wege:** {NONE}"]),
        f"**Events:** {_listed([f'`{event.name}` ({event.direction})' for event in s.events])}",
        f"**Tabellen** (Näherung: Namen in den Zeichenketten des Codes): {_listed(_code(s.tables))}",
        *(["**Datenobjekte:**", *data] if data else [f"**Datenobjekte:** {NONE}"]),
        "</details>",
    ]
    return "\n\n".join(paragraphs)


def _route_table(routes: Sequence[DescribedRoute]) -> str:
    rows = [
        (
            r.route.method,
            r.route.path,
            r.route.access,
            GAP_NOT_IN_CONTRACT if r.description is None else r.description,
        )
        for r in routes
    ]
    return _table(["Methode", "Pfad", "Zugang", "Beschreibung"], rows) if rows else NONE


def _event_block(event: Event) -> str:
    """Ein Event mit seinen Feldern aus dem Schema des Vertrags."""
    heading = f"### {event.name} ({event.direction})\n\n"
    if event.fields is None:
        return heading + GAP_NO_SCHEMA
    rows = [(field.name, field.type, "ja" if field.is_required else "nein") for field in event.fields]
    return heading + _table(["Feld", "Typ", "Pflicht"], rows)


def _database_section(service: Service) -> str:
    if not service.migrations.files:
        return NO_DATABASE
    return (
        f"[Datenmodell]({DATA_MODEL_PAGE}): {_listed(_code(service.tables))} — Stand nach allen "
        f"Migrationen unter `{service.migrations.directory}/`."
    )


def _table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """Eine Markdown-Tabelle; ein | im Wert wird maskiert."""
    lines = [head, ["---"] * len(head), *([cell.replace("|", r"\|") for cell in row] for row in rows)]
    return "\n".join(f"| {' | '.join(line)} |" for line in lines)


def _listed(items: Sequence[str]) -> str:
    return ", ".join(items) or NONE


def _code(names: Sequence[str]) -> list[str]:
    return [f"`{name}`" for name in names]
