"""Die Regelprüfung des Kits: eine Ausnahme braucht einen Grund (049 S-003)."""

from pathlib import Path

import pytest

from python_service_kit.policy import main
from tests.support import result_of

LINTER = "import psycopg  # noqa: TID251"
CALL = 'connection.exec_driver_sql("SELECT 1")  # policy: allow'


@pytest.mark.parametrize(
    ("line", "exit_code"),
    [
        pytest.param(f"{LINTER} — nur dieser Treiber kann es", 0, id="linter, with a reason"),
        pytest.param(LINTER, 1, id="linter, without a reason"),
        pytest.param(f"{CALL} — nur diese Datenbank kann es", 0, id="call, with a reason"),
        pytest.param(CALL, 1, id="call, without a reason"),
    ],
)
def test_tc_049_012_given_an_exception_when_checking_the_rules_then_only_with_a_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], line: str, exit_code: int
) -> None:
    # given
    file = tmp_path / "module.py"
    file.write_text(f'"""Ein Modul."""\n\n{line}\n')

    # when
    result = result_of(lambda: main([str(tmp_path)]))

    # then
    assert result == exit_code
    assert (f"{file}:3" in "".join(capsys.readouterr())) is bool(exit_code)
