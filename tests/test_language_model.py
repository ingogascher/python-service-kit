"""Was der Client aus der Antwort des Gateways macht (052 S-008)."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler

import pytest
from pydantic import JsonValue

from python_service_kit.language_model import (
    LanguageModel,
    LanguageModelError,
    LanguageModelUnavailable,
    Question,
    QuestionRejected,
)
from tests.support import result_of, serving

SCHEMA: dict[str, JsonValue] = {"type": "object", "required": ["topic"], "properties": {"topic": {"type": "string"}}}
QUESTION = Question(level="light", instruction="Wähle das Thema.", text="Rüsseltiere", answer_schema=SCHEMA)
SENT = {"level": "light", "instruction": "Wähle das Thema.", "text": "Rüsseltiere", "schema": SCHEMA}
AWAY, REJECTED = LanguageModelUnavailable, QuestionRejected
NOWHERE = "http://127.0.0.1:1"


@contextmanager
def gateway_answering(status: int, body: str) -> Iterator[str]:
    """Antwortet nur auf die erwartete Anfrage so, auf jede andere mit 404."""

    class Answer(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 — Name vorgegeben von http.server
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            expected = (self.path, self.headers["Content-Type"], asked)
            self.send_response(status if expected == ("/answers", "application/json", SENT) else 404)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, format: str, *args: object) -> None:
            """Kein Zugriffslog im Testlauf."""

    with serving(Answer) as address:
        yield address


def outcome(result: object) -> object:
    """Ein Fehler als Art und Grund, alles andere unverändert."""
    return (type(result), result.code) if isinstance(result, LanguageModelError) else result


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        pytest.param(200, '{"data": {"topic": "Tiere"}}', {"topic": "Tiere"}, id="answer"),
        pytest.param(503, '{"code": "not_configured", "message": "x"}', (AWAY, "not_configured"), id="503"),
        pytest.param(400, '{"code": "rejected", "message": "x"}', (REJECTED, "rejected"), id="400"),
        pytest.param(
            422, '{"code": "answer_too_long", "message": "x"}', (REJECTED, "answer_too_long"), id="422"
        ),
        pytest.param(502, "<html></html>", (AWAY, "status 502"), id="not the gateway"),
        pytest.param(200, '{"text": "Tiere"}', (AWAY, "no usable answer"), id="no data"),
    ],
)
def test_tc_052_006_given_an_answer_when_asking_then_data_or_reason(
    status: int, body: str, expected: object
) -> None:
    # given
    with gateway_answering(status, body) as address:
        model = LanguageModel(address)

        # when
        result = result_of(lambda: model.answer(QUESTION))

    # then
    assert outcome(result) == expected


def test_tc_052_006_given_nobody_there_when_asking_then_unavailable() -> None:
    # given
    model = LanguageModel(NOWHERE)

    # when
    result = result_of(lambda: model.answer(QUESTION))

    # then
    assert outcome(result) == (AWAY, "not reachable")
