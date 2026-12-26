"""Übersicht eines Python-Service (054 S-008 bis S-022)."""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from python_service_kit.overview.__main__ import main
from tests.overview_support import (
    DATA_MODEL,
    ORDERS_ROUTE,
    README,
    add_slice,
    charts,
    edges,
    event_block,
    files,
    generate_overview,
    page,
    replace_in,
    row,
    section,
    service,
    slice_block,
)
from tests.support import raised, result_of


def test_tc_054_003_given_the_standard_service_when_generating_then_it_shows_all_parts(
    tmp_path: Path,
) -> None:
    # given
    root = service("shop", tmp_path)

    # when
    error = raised(lambda: generate_overview(root))

    # then
    assert error is None
    text = page(root)
    assert "**Zweck:** Sells things and counts the sales." in text.splitlines()

    (chart,) = charts(section(text, "Slices"))
    assert chart.startswith("flowchart ")
    assert edges(chart) == [
        ("orders", "Broker"),
        ("orders", "Datenbank"),
        ("orders", "Token-Prüfung"),
        ("reports", "Datenbank"),
    ]

    orders, reports = slice_block(text, "orders"), slice_block(text, "reports")
    assert "— Takes and lists orders.</summary>" in orders
    assert "— Counts the sales of a day.</summary>" in reports
    assert "- `GET /shop/orders` — angemeldet" in orders
    assert "- `DELETE /shop/orders/{order_id}` — admin" in orders
    assert "- `GET /shop/reports/daily` — ohne eigene Prüfung" in reports
    assert "**Events:** `order.placed.v1` (gesendet)" in orders
    assert "**Events:** keine" in reports
    (orders_tables,) = [line for line in orders.splitlines() if line.startswith("**Tabellen**")]
    (reports_tables,) = [line for line in reports.splitlines() if line.startswith("**Tabellen**")]
    assert "Näherung" in orders_tables and orders_tables.endswith(": `orders`")
    assert "Näherung" in reports_tables and reports_tables.endswith(": `customers`")
    assert "`Order`" in orders
    assert row(orders, "Feld", "Typ")
    assert row(orders, "article", "str")
    assert row(orders, "amount", r"int \| None")

    routes = section(text, "Wege")
    assert row(routes, "GET", "/shop/orders", "angemeldet", "The orders of the user")
    assert row(routes, "DELETE", "/shop/orders/{order_id}", "admin", "Cancels an order")
    assert row(routes, "GET", "/shop/reports/daily", "ohne eigene Prüfung", "Sales of today")
    assert "/healthz" not in text

    sent, received = event_block(text, "order.placed.v1"), event_block(text, "customer.deleted.v1")
    assert sent.startswith("(gesendet)")
    assert row(sent, "order_id", "string (uuid)", "ja")
    assert row(sent, "note", r"null \| string", "nein")
    assert received.startswith("(empfangen)")
    assert row(received, "customer_id", "string (uuid)", "ja")
    assert "invoice.sent.v1" not in text

    assert "001 TC-002 — `tests/test_orders.py:1`" in section(text, "Tests")


def test_tc_054_004_given_a_service_without_anything_when_generating_then_gaps_and_none_are_visible(
    tmp_path: Path,
) -> None:
    # given
    root = service("plain", tmp_path)

    # when
    error = raised(lambda: generate_overview(root))

    # then
    assert error is None
    text = page(root)
    notes = slice_block(text, "notes")
    assert "**Zweck:** Lücke: keine Beschreibung" in text
    assert "— Lücke: kein Paketkommentar</summary>" in notes
    assert row(section(text, "Wege"), "GET", "/notes", "ohne eigene Prüfung", "Lücke: nicht im Vertrag")
    assert "keine Datenbank" in section(text, "Datenbank")
    assert "erDiagram" not in "".join(content.decode() for content in files(root / "docs").values())
    assert "**Events:** keine" in notes
    assert "**Datenobjekte:** keine" in notes
    (tables,) = [line for line in notes.splitlines() if line.startswith("**Tabellen**")]
    assert tables.endswith(": keine")
    assert section(text, "Events").strip() == "keine"
    assert section(text, "Tests").strip() == "keine"


def test_tc_054_004_given_an_event_without_schema_when_generating_then_the_gap_is_visible(
    tmp_path: Path,
) -> None:
    # given
    root = service("plain", tmp_path)
    (root / "schemas/schemas/event-registry.yaml").write_text(
        "events:\n  note.taken.v1:\n    publisher: plain\n    consumers: []\n"
    )

    # when
    error = raised(lambda: generate_overview(root))

    # then
    assert error is None
    assert "Lücke: kein Schema" in event_block(page(root), "note.taken.v1")


# 054 TC-005: Quelltext der Klasse Invoice, erscheint sie.
CLASSES = {
    "Pydantic-Modell, Markierung unmittelbar darüber": (
        "# overview:data\nclass Invoice(BaseModel):\n    invoice_number: str\n",
        True,
    ),
    "Dataclass, Markierung über dem Dekorator": (
        "# overview:data\n@dataclass(frozen=True)\nclass Invoice:\n    invoice_number: str\n",
        True,
    ),
    "Leerzeile zwischen Markierung und Klasse": (
        "# overview:data\n\nclass Invoice(BaseModel):\n    invoice_number: str\n",
        False,
    ),
    "ohne Markierung": ("class Invoice(BaseModel):\n    invoice_number: str\n", False),
}


@pytest.mark.parametrize(("source", "appears"), CLASSES.values(), ids=CLASSES.keys())
def test_tc_054_005_given_a_class_when_generating_then_only_a_marked_one_is_a_data_object(
    tmp_path: Path, source: str, appears: bool
) -> None:
    # given
    root = service("shop", tmp_path)
    imports = "from dataclasses import dataclass\n\nfrom pydantic import BaseModel\n\n\n"
    (root / "src/features/orders/invoice.py").write_text(imports + source)

    # when
    error = raised(lambda: generate_overview(root))

    # then
    assert error is None
    assert ("`Invoice`" in slice_block(page(root), "orders")) is appears
    assert row(slice_block(page(root), "orders"), "invoice_number", "str") is appears
    assert ("Invoice" in page(root)) is appears


KIT_IMPORTS = """from typing import Annotated

from fastapi import APIRouter, Depends, Request

from python_service_kit.auth import User
from python_service_kit.fastapi import current_user, require_roles

"""
# 054 TC-006: route.py des Slice mit dem Weg /area, Zugang.
ACCESS = {
    "Benutzer über das Kit": (
        'router = APIRouter()\n\n@router.get("/area")\n'
        "def area(user: Annotated[User, Depends(current_user)]) -> None: ...\n",
        "angemeldet",
    ),
    "Rolle admin über das Kit": (
        'router = APIRouter()\n\n@router.get("/area")\n'
        'def area(user: Annotated[User, Depends(require_roles("admin"))]) -> None: ...\n',
        "admin",
    ),
    "Router verlangt den Benutzer": (
        'router = APIRouter(dependencies=[Depends(current_user)])\n\n@router.get("/area")\n'
        "def area() -> None: ...\n",
        "angemeldet",
    ),
    "über eine andere Abhängigkeit": (
        "router = APIRouter()\n\ndef own_things(user: Annotated[User, Depends(current_user)]) -> str:\n"
        '    return user.id\n\n@router.get("/area")\n'
        "def area(things: Annotated[str, Depends(own_things)]) -> None: ...\n",
        "angemeldet",
    ),
    "eigene Token-Prüfung": (
        "router = APIRouter()\n\ndef own_check(request: Request) -> str:\n"
        '    return request.headers["Authorization"]\n\n@router.get("/area")\n'
        "def area(user: Annotated[str, Depends(own_check)]) -> None: ...\n",
        "ohne eigene Prüfung",
    ),
    "nichts": (
        'router = APIRouter()\n\n@router.get("/area")\ndef area() -> None: ...\n',
        "ohne eigene Prüfung",
    ),
}


@pytest.mark.parametrize(("route", "access"), ACCESS.values(), ids=ACCESS.keys())
def test_tc_054_006_given_a_route_when_generating_then_its_access_names_what_the_kit_checks(
    tmp_path: Path, route: str, access: str
) -> None:
    # given
    root = service("shop", tmp_path)
    add_slice(root, "area", KIT_IMPORTS + route)

    # when
    error = raised(lambda: generate_overview(root))

    # then
    assert error is None
    assert row(section(page(root), "Wege"), "GET", "/area", access, "Lücke: nicht im Vertrag")


def nothing(_: Path) -> None:
    """Die Übersicht bleibt aktuell."""


def new_route(root: Path) -> None:
    route = '\n\n@router.get("/archive")\ndef archive() -> None: ...\n'
    (root / ORDERS_ROUTE).write_text((root / ORDERS_ROUTE).read_text() + route)


def changed_migration(root: Path) -> None:
    replace_in(root / "migrations/0002_orders.sql", "timestamptz", "date")


def added_migration(root: Path) -> None:
    (root / "migrations/0003_index.sql").write_text("CREATE INDEX ON orders (customer_id);\n")


def removed_migration(root: Path) -> None:
    (root / "migrations/0002_orders.sql").unlink()


def no_overview(root: Path) -> None:
    shutil.rmtree(root / "docs")


# 054 TC-007: Änderung, Exit-Code, was die Meldung nennt.
CHANGES: dict[str, tuple[Callable[[Path], None], int, tuple[str, ...]]] = {
    "keine": (nothing, 0, ()),
    "neuer Weg": (new_route, 1, (README, "make docs")),
    "Migration geändert": (changed_migration, 1, (DATA_MODEL, "make docs")),
    "Migration dazugekommen": (added_migration, 1, (DATA_MODEL, "make docs")),
    "Migration entfernt": (removed_migration, 1, (DATA_MODEL, "make docs")),
    "keine Übersicht eingecheckt": (no_overview, 0, ("make docs",)),
}


@pytest.mark.parametrize(("change", "exit_code", "named"), CHANGES.values(), ids=CHANGES.keys())
def test_tc_054_007_given_a_checked_in_overview_when_checking_then_only_a_stale_one_is_red(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[Path], None],
    exit_code: int,
    named: tuple[str, ...],
) -> None:
    # given
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    root = service("shop", tmp_path)
    setup_error = raised(lambda: generate_overview(root))
    if setup_error is None:
        change(root)
    before = files(root)

    # when
    result = result_of(lambda: main(["check", str(root)]))

    # then
    assert setup_error is None
    assert result == exit_code
    output = "".join(capsys.readouterr())
    assert [name for name in named if name not in output] == []
    assert bool(output) is bool(named)
    assert files(root) == before


@pytest.mark.parametrize("with_migrations", [True, False], ids=["mit Migrationen", "ohne Migrationen"])
def test_tc_054_009_given_the_standard_service_when_generating_then_the_umbrella_finds_its_marks(
    tmp_path: Path, with_migrations: bool
) -> None:
    # given
    root = service("shop", tmp_path)
    if not with_migrations:
        shutil.rmtree(root / "migrations")

    # when
    error = raised(lambda: generate_overview(root))

    # then
    assert error is None
    lines = page(root).splitlines()
    assert [line for line in lines if line.startswith("**Zweck:** ")]
    assert "## Slices" in lines
    summaries = [line for line in lines if line.startswith("<summary>")]
    assert [line.partition("</b>")[0] for line in summaries] == ["<summary><b>orders", "<summary><b>reports"]
    assert "## Datenbank" in lines
    assert ("keine Datenbank" in section(page(root), "Datenbank")) is not with_migrations
    assert "- 001 TC-002 — `tests/test_orders.py:1`" in lines
