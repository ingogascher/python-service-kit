"""Logzeile nach dem Log-Vertrag (003 S-001)."""

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from opentelemetry.sdk.trace import TracerProvider

from python_service_kit.contracts import Contracts
from python_service_kit.logs import configure

REPOSITORY = Path(__file__).parent / "testdata" / "contracts"
LOG = logging.getLogger("tests.service")
TRACER = TracerProvider().get_tracer("tests")
ORIGIN = {
    "service.name": "notes-service",
    "service.version": "1.2,3",
    "deployment.environment.name": "test",
}


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Der Prozess loggt wie ein Service; danach gilt wieder die Einstellung von pytest."""
    root = logging.getLogger()
    before = root.handlers[:], root.level
    monkeypatch.setenv("OTEL_SERVICE_NAME", ORIGIN["service.name"])
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "service.version=1.2%2C3,deployment.environment.name=test")
    yield
    root.handlers[:], root.level = before


def log_in_a_call() -> None:
    with TRACER.start_as_current_span("call"):
        LOG.info("inside")


def log_an_exception() -> None:
    try:
        raise ValueError("no such note")
    except ValueError:
        LOG.exception("failed")


@pytest.mark.parametrize(
    ("write", "expected", "present"),
    [
        pytest.param(
            lambda: LOG.info("started"),
            {"message": "started", "severity_text": "INFO", "trace_id": None},
            [],
            id="plain",
        ),
        pytest.param(log_in_a_call, {"message": "inside"}, ["trace_id", "span_id"], id="inside a call"),
        pytest.param(
            log_an_exception,
            {
                "severity_text": "ERROR",
                "exception.type": "builtins.ValueError",
                "exception.message": "no such note",
            },
            ["exception.stacktrace"],
            id="exception",
        ),
        pytest.param(
            lambda: logging.getLogger("uvicorn.error").warning("library"),
            {"message": "library", "severity_text": "WARN"},
            [],
            id="library",
        ),
        pytest.param(
            lambda: LOG.info("x", extra={"notes": 3, "Forbidden Name": 1}),
            {"attributes": {"notes": 3, "log.dropped_attributes": 1}},
            [],
            id="forbidden name",
        ),
        pytest.param(
            lambda: LOG.info("x", extra={"url.path": "/notes?token=1"}),
            {"url.path": None, "attributes": {"log.dropped_attributes": 1}},
            [],
            id="forbidden value",
        ),
        pytest.param(
            lambda: LOG.info("x" * 20000),
            {"message": "x" * 16384, "attributes": {"log.truncated": ["message"]}},
            [],
            id="too long",
        ),
        pytest.param(lambda: LOG.info(""), {"message": "(empty)"}, [], id="empty"),
        pytest.param(
            lambda: LOG.info("%d notes", "many"), {"message": "%d notes"}, [], id="placeholder does not fit"
        ),
    ],
)
def test_tc_003_001_given_a_service_when_logging_then_one_line_after_the_contract(
    write: Callable[[], None],
    expected: dict[str, object],
    present: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    configure()

    # when
    write()

    # then
    (line,) = capsys.readouterr().out.splitlines()
    Contracts(REPOSITORY).check_log_line(line)
    entry = json.loads(line)
    assert {field: entry.get(field) for field in ORIGIN | expected} == ORIGIN | expected
    assert all(field in entry for field in present)
