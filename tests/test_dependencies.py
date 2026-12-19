"""Abhängigkeiten des Kits: FastAPI nur im Zusatz, die Token-Prüfung ohne FastAPI (036 S-006)."""

import subprocess
import sys
from importlib.metadata import requires

from packaging.requirements import Requirement

PACKAGE = "python-service-kit"
# Ein frischer Prozess: importiert die Token-Prüfung und nennt, ob FastAPI danach geladen ist.
IMPORT_AUTH_AND_REPORT_FASTAPI = "import sys, python_service_kit.auth; print('fastapi' in sys.modules)"


def test_tc_036_009_given_the_installed_package_when_reading_dependencies_then_fastapi_only_in_extra() -> (
    None
):
    # given
    package = PACKAGE

    # when
    dependencies = [Requirement(line) for line in requires(package) or []]

    # then
    base = {req.name.lower(): req for req in dependencies if req.marker is None}
    assert "fastapi" not in base
    assert "pyjwt" in base
    assert "crypto" in base["pyjwt"].extras
    assert base["pyjwt"].specifier.contains("2.15.1")
    assert not base["pyjwt"].specifier.contains("2.15.0")
    assert any(
        req.name.lower() == "fastapi" and req.marker is not None and req.marker.evaluate({"extra": "fastapi"})
        for req in dependencies
    )


def test_tc_036_011_given_a_fresh_process_when_importing_the_token_check_then_fastapi_is_not_loaded() -> None:
    # given
    command = [sys.executable, "-c", IMPORT_AUTH_AND_REPORT_FASTAPI]

    # when
    completed = subprocess.run(command, capture_output=True, text=True, check=True)  # noqa: S603 — fester Befehl

    # then
    assert completed.stdout.strip() == "False"
