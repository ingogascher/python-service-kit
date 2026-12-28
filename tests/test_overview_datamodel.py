"""Datenmodell der Übersicht aus den Migrationen des ORM (049 S-005, 054 S-008)."""

from pathlib import Path

from python_service_kit.overview.__main__ import main
from tests.overview_support import DATA_MODEL, charts, files, page, section, service
from tests.support import result_of


# 049 TC-004 (ersetzt 054 TC-008)
def test_tc_049_004_given_two_migrations_when_generating_twice_then_the_model_is_complete_and_stable(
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
    assert customers[: customers.index("}")] == ["Uuid id PK", "Text mail UK"]
    assert orders[: orders.index("}")] == [
        "Uuid id PK",
        "Uuid customer_id FK",
        "DateTime ordered_at",
    ]
    assert 'orders }o--|| customers : "customer_id"' in lines
    assert [line for line in lines if line.endswith("{")] == ["customers {", "orders {"]
    assert "): `customers`, `orders` — " in section(page(root), "Datenbank")
