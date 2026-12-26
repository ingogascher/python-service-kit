"""Standard-Testdaten und Helfer der Übersicht (054): Beispiel-Services, Datenbankschema, Lesen der Seite."""

import re
import shutil
from collections.abc import Sequence
from pathlib import Path

from python_service_kit.overview import generate
from python_service_kit.overview.mermaid import Column, ERDiagram, Relation, Table

TESTDATA = Path(__file__).parent / "testdata"
README = "docs/overview/README.md"
DATA_MODEL = "docs/overview/datenmodell.md"
ORDERS_ROUTE = "src/features/orders/route.py"

# Das Schema des Standard-Service nach beiden Migrationen, wie es eine Datenbank nennt.
SHOP_SCHEMA = ERDiagram(
    tables=(
        Table("customers", (Column("id", "uuid", "PK"), Column("mail", "text", "UK"))),
        Table("orders", (Column("id", "uuid", "PK"), Column("customer_id", "uuid", "FK"))),
        Table("schema_migrations", (Column("name", "text", "PK"),)),
    ),
    relations=(Relation("orders", "customers", "customer_id"),),
)

CHART_NODE = re.compile(r'^\s*(\w+)\[\(?"([^"]*)"\)?\]$', re.MULTILINE)
CHART_EDGE = re.compile(r"^\s*(\w+) --> (\w+)$", re.MULTILINE)
MERMAID = re.compile(r"```mermaid\n(.*?)```", re.DOTALL)


def shop_schema(_: Sequence[Path]) -> ERDiagram:
    """Statt einer Datenbank: das feste Schema des Standard-Service."""
    return SHOP_SCHEMA


def service(name: str, directory: Path) -> Path:
    """Eine Kopie des Beispiel-Service `name` (shop: der Standard-Service, plain: ohne alles)."""
    return Path(shutil.copytree(TESTDATA / name, directory / name))


def generate_overview(root: Path) -> None:
    """Die Übersicht mit dem festen Schema statt einer Datenbank."""
    generate(root, shop_schema)


def replace_in(file: Path, old: str, new: str) -> None:
    """Ersetzt eine Stelle, die es genau einmal gibt."""
    text = file.read_text()
    if text.count(old) != 1:
        raise ValueError(f"{old!r} steht nicht genau einmal in {file}")
    file.write_text(text.replace(old, new))


def add_slice(root: Path, name: str, route: str) -> None:
    """Ein weiterer Slice des Standard-Service: `route` ist seine route.py mit einem `router`."""
    directory = root / "src/features" / name
    directory.mkdir()
    (directory / "__init__.py").touch()
    (directory / "route.py").write_text(route)
    app = root / "src/app.py"
    replace_in(app, "    return app\n", f"    app.include_router({name}_router)\n    return app\n")
    replace_in(app, "\n\ndef ", f"\nfrom features.{name}.route import router as {name}_router\n\n\ndef ")


def page(root: Path, file: str = README) -> str:
    """Eine Seite der erzeugten Übersicht; leer, wenn es sie nicht gibt."""
    path = root / file
    return path.read_text() if path.exists() else ""


def section(text: str, title: str) -> str:
    """Der Text unter der Überschrift `## title`."""
    return f"\n{text}".partition(f"\n## {title}\n")[2].partition("\n## ")[0]


def slice_block(text: str, name: str) -> str:
    """Der aufklappbare Block eines Slice."""
    start = f"<details>\n<summary><b>{name}</b>"
    return "".join(text.partition(start)[1:]).partition("</details>")[0]


def event_block(text: str, name: str) -> str:
    """Überschrift und Felder eines Events."""
    return section(text, "Events").partition(f"### {name} ")[2].partition("\n### ")[0]


def row(text: str, *cells: str) -> bool:
    """Ob der Text genau diese Tabellenzeile hat."""
    return f"| {' | '.join(cells)} |" in text.splitlines()


def edges(chart: str) -> list[tuple[str, str]]:
    """Die Kanten eines flowchart mit den Beschriftungen ihrer Knoten; nur solche in Anführungszeichen."""
    labels = dict(CHART_NODE.findall(chart))
    return sorted((labels.get(a, "?"), labels.get(b, "?")) for a, b in CHART_EDGE.findall(chart))


def charts(text: str) -> list[str]:
    """Der Inhalt der Mermaid-Blöcke."""
    return MERMAID.findall(text)


def files(root: Path) -> dict[str, bytes]:
    """Jede Datei unter `root` mit ihrem Inhalt."""
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
