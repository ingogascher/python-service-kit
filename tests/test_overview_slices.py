"""Slices und ihr Diagramm in der Übersicht: gemeinsamer Code und große Services (054 S-014, S-015)."""

from pathlib import Path

import pytest

from tests.overview_support import (
    CHART_EDGE,
    add_slice,
    charts,
    edges,
    generate_overview,
    page,
    section,
    service,
    slice_block,
)
from tests.support import raised

NOTICES = """def order_placed() -> str:
    return "order.placed.v1"


def unit() -> str:
    return "piece"
"""
SLICE_WITH_NOTICES = """from fastapi import APIRouter
from shared import notices

router = APIRouter()


def used() -> str:
    return notices.{function}()
"""


def test_tc_054_013_given_two_slices_sharing_code_when_generating_then_only_the_calling_one_has_the_event(
    tmp_path: Path,
) -> None:
    # given
    root = service("shop", tmp_path)
    (root / "src/shared/notices.py").write_text(NOTICES)
    add_slice(root, "billing", SLICE_WITH_NOTICES.format(function="order_placed"))
    add_slice(root, "stock", SLICE_WITH_NOTICES.format(function="unit"))

    # when
    error = raised(lambda: generate_overview(root))

    # then
    assert error is None
    text = page(root)
    assert "**Events:** `order.placed.v1` (gesendet)" in slice_block(text, "billing")
    assert "**Events:** keine" in slice_block(text, "stock")
    (chart,) = charts(section(text, "Slices"))
    assert [source for source, target in edges(chart) if target == "Broker"] == ["billing", "orders"]


# 054 TC-014: 300 Slices mit je zwei Kanten; mit langen Namen ist ein Diagramm zuerst an Zeichen voll.
NAME_ENDINGS = {"Grenze der Kanten": "", "Grenze der Zeichen": "_" + "x" * 200}


@pytest.mark.parametrize("ending", NAME_ENDINGS.values(), ids=NAME_ENDINGS.keys())
def test_tc_054_014_given_more_than_500_edges_when_generating_then_several_charts_show_each_edge_once(
    tmp_path: Path, ending: str
) -> None:
    # given
    root = service("plain", tmp_path)
    names = [f"slice_{number:03}{ending}" for number in range(300)]
    for name in names:
        package = root / "src/features" / name
        package.mkdir()
        (package / "__init__.py").write_text("import psycopg\n\nfrom python_service_kit.auth import User\n")

    # when
    error = raised(lambda: generate_overview(root))

    # then
    assert error is None
    blocks = charts(section(page(root), "Slices"))
    assert len(blocks) > 1
    assert [count for block in blocks if (count := len(CHART_EDGE.findall(block))) > 500] == []
    assert [len(block) for block in blocks if len(block) >= 50_000] == []
    expected = [(name, target) for name in names for target in ("Datenbank", "Token-Prüfung")]
    assert sorted(edge for block in blocks for edge in edges(block)) == expected
