"""Logzeile nach dem Log-Vertrag (003 S-001)."""

import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx2
import pytest
from opentelemetry.sdk.trace import TracerProvider

from python_service_kit.contracts import Contracts
from python_service_kit.logs import configure
from python_service_kit.settings import InvalidSettings, Settings
from tests.support import result_of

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
        pytest.param(
            lambda: LOG.info("name \ud800", extra={"file": "\udcff"}),
            {"message": "name ?", "attributes": {"file": "?"}},
            [],
            id="character without an encoding",
        ),
        pytest.param(
            lambda: LOG.info("x", extra={"url.path": "/" + "x" * 3000}),
            {"url.path": "/" + "x" * 2047, "attributes": {"log.truncated": ["url.path"]}},
            [],
            id="path too long",
        ),
        pytest.param(
            lambda: LOG.info("x", extra={"url.path": "/x?" + "x" * 3000}),
            {"url.path": None, "attributes": {"log.dropped_attributes": 1}},
            [],
            id="path too long and forbidden",
        ),
        pytest.param(
            lambda: LOG.info("x", extra={"note": {"title": "x" * 20000}}),
            {
                "attributes": {
                    "note": str({"title": "x" * 20000})[:16384],
                    "log.truncated": ["attributes.note"],
                }
            },
            [],
            id="object too long",
        ),
        pytest.param(
            lambda: LOG.info("x", stack_info=True),
            {"attributes": {"log.dropped_attributes": 1}},
            [],
            id="stack without exception",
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


class Answering(BaseHTTPRequestHandler):
    """Antwortet auf jede Anfrage, ohne selbst etwas auszugeben."""

    def do_GET(self) -> None:  # noqa: N802 — Name aus der Standardbibliothek
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        """Still."""


def test_tc_003_001_given_a_service_when_fetching_an_address_then_no_line_names_its_query(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # given
    configure()
    with HTTPServer(("127.0.0.1", 0), Answering) as server:
        threading.Thread(target=server.handle_request, daemon=True).start()

        # when
        answer = httpx2.get(f"http://127.0.0.1:{server.server_port}/notes?token=hidden-value")

    # then
    assert answer.status_code == 204
    assert "hidden-value" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "version", "environment", "named"),
    [
        pytest.param("Notes_Service", "1", "test", "OTEL_SERVICE_NAME", id="name"),
        pytest.param("notes-service", "1" * 65, "test", "service.version", id="version"),
        pytest.param("notes-service", "1", "production", "deployment.environment.name", id="environment"),
    ],
)
def test_tc_003_003_given_an_origin_the_contract_forbids_when_starting_then_it_is_named(
    monkeypatch: pytest.MonkeyPatch, name: str, version: str, environment: str, named: str
) -> None:
    # given
    monkeypatch.setenv("OTEL_SERVICE_NAME", name)
    monkeypatch.setenv(
        "OTEL_RESOURCE_ATTRIBUTES", f"service.version={version},deployment.environment.name={environment}"
    )

    # when
    result = result_of(configure)

    # then
    assert isinstance(result, InvalidSettings)
    assert named in str(result)
    assert not any(value in str(result) for value in ("Notes_Service", "1" * 65, "production"))


def test_tc_003_003_given_wrong_origin_and_a_missing_setting_when_starting_then_both_are_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # given
    monkeypatch.setenv("OTEL_SERVICE_NAME", "Notes_Service")
    settings = Settings(os.environ)
    settings.text("NOTES_URL")

    # when
    result = result_of(lambda: configure(settings=settings))

    # then
    assert isinstance(result, InvalidSettings)
    assert all(name in str(result) for name in ("NOTES_URL", "OTEL_SERVICE_NAME"))


STARTS_WITHOUT_A_SETTING = """
import os
from python_service_kit import logs
from python_service_kit.settings import Settings

settings = Settings(os.environ)
settings.text("NOTES_URL")
logs.configure(settings=settings)
"""


def test_tc_003_001_given_a_missing_setting_when_the_process_ends_then_one_line_after_the_contract() -> None:
    # given
    command = [sys.executable, "-c", STARTS_WITHOUT_A_SETTING]

    # when
    ended = subprocess.run(  # noqa: S603 — fester Befehl aus diesem Test
        command, capture_output=True, text=True, timeout=30, check=False
    )

    # then
    assert (ended.returncode, ended.stderr) == (1, "")
    (line,) = ended.stdout.splitlines()
    Contracts(REPOSITORY).check_log_line(line)
    entry = json.loads(line)
    assert entry["severity_text"] == "FATAL"
    assert "NOTES_URL" in entry["exception.message"]
