"""Datenmodell der Übersicht aus den Migrationen, gegen das Wegwerf-PostgreSQL (054 S-008, S-020)."""

from pathlib import Path

import pytest

from python_service_kit.overview.__main__ import main
from tests.overview_support import DATA_MODEL, charts, files, page, service
from tests.support import result_of


@pytest.mark.database
def test_tc_054_008_given_two_migrations_when_generating_twice_then_the_model_is_complete_and_stable(
    tmp_path: Path,
) -> None:
    # given
    root = service("shop", tmp_path)
    generate_command = ["generate", str(root)]

    # when
    results = [
        (result_of(lambda: main(generate_command)), files(root)),
        (result_of(lambda: main(generate_command)), files(root)),
    ]

    # then
    (first, files_after_first), (second, files_after_second) = results
    assert (first, second) == (0, 0)
    assert files_after_first == files_after_second

    (diagram,) = charts(page(root, DATA_MODEL))
    assert diagram.startswith("erDiagram\n")
    lines = [line.strip() for line in diagram.splitlines()]
    customers = lines[lines.index("customers {") + 1 :]
    orders = lines[lines.index("orders {") + 1 :]
    assert customers[: customers.index("}")] == ["uuid id PK", "text mail UK"]
    assert orders[: orders.index("}")] == [
        "uuid id PK",
        "uuid customer_id FK",
        "timestamp_with_time_zone ordered_at",
    ]
    assert 'orders }o--|| customers : "customer_id"' in lines
    assert "schema_migrations" not in diagram
