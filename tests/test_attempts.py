"""Ein System, das nicht erreichbar ist, wird noch zweimal gefragt (fundus 070 TC-001)."""

import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
from typing import override

import pytest
from pydantic import BaseModel

from python_service_kit.attempts import Attempts
from python_service_kit.clock import SystemClock
from python_service_kit.http_client import HttpRequest
from python_service_kit.language_model import LanguageModel, LanguageModelUnavailable, Question
from tests.support import result_of, serving

QUESTION = Question(level="light", instruction="Wähle das Thema.", text="Rüssel", answer_schema={})
NOWHERE = "http://127.0.0.1:1"
# Länger, als die Anfrage wartet.
PATIENCE = 1.0
SLOW = 1.5


class RecordingClock(SystemClock):
    """Wartet nie wirklich und merkt sich, wie lange es hätte sein sollen."""

    def __init__(self) -> None:
        super().__init__()
        self.waited: list[float] = []

    @override
    def wait(self, seconds: float) -> None:
        self.waited.append(seconds)


class Reply(BaseModel, frozen=True):
    """Was das System einmal antwortet."""

    status: int = 200
    body: str = "answer"
    retry_after: str | None = None
    delay: float = 0


class System:
    """Antwortet der Reihe nach so, danach immer wie zuletzt, und zählt die Fragen."""

    def __init__(self, *replies: Reply) -> None:
        self.replies = replies
        self.asked = 0

    def next(self) -> Reply:
        self.asked += 1
        return self.replies[min(self.asked, len(self.replies)) - 1]


@contextmanager
def answering(system: System) -> Iterator[str]:
    class Answer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 — Name vorgegeben von http.server
            self._reply()

        def do_POST(self) -> None:  # noqa: N802
            self.rfile.read(int(self.headers["Content-Length"]))
            self._reply()

        def _reply(self) -> None:
            reply = system.next()
            time.sleep(reply.delay)
            self.send_response(reply.status)
            if reply.retry_after:
                self.send_header("Retry-After", reply.retry_after)
            self.end_headers()
            try:
                self.wfile.write(reply.body.encode())
            except ConnectionError:
                """Wer fragte, wartet nicht mehr."""

        def log_message(self, format: str, *args: object) -> None:
            """Kein Zugriffslog im Testlauf."""

    with serving(Answer) as address:
        yield address


def refusal(code: str) -> Reply:
    return Reply(status=503, body=json.dumps({"code": code, "message": "x"}))


@pytest.mark.parametrize(
    ("replies", "waited", "status"),
    [
        pytest.param((Reply(status=502), Reply(delay=SLOW), Reply()), [10, 20], 200, id="back at the third"),
        pytest.param((Reply(status=503, retry_after="60"), Reply()), [], 503, id="names its own time"),
        pytest.param((Reply(status=404), Reply()), [], 404, id="not there"),
        pytest.param((Reply(status=500),), [10, 20], 500, id="away for good"),
    ],
)
def test_tc_070_001_given_a_system_when_it_is_asked_then_so_many_attempts(
    caplog: pytest.LogCaptureFixture, replies: tuple[Reply, ...], waited: list[float], status: int
) -> None:
    # given
    system, clock = System(*replies), RecordingClock()
    caplog.set_level(logging.INFO)
    with answering(system) as address:
        attempts = Attempts(clock)

        # when
        answer = attempts.send("source", HttpRequest(address=address, patience=PATIENCE))

    # then
    assert (answer.status, clock.waited, system.asked) == (status, waited, len(waited) + 1)
    logged = [(vars(one)["system"], vars(one)["attempt"], vars(one)["reason"]) for one in caplog.records]
    assert [one[:2] for one in logged] == [("source", 2), ("source", 3)][: len(waited)]
    assert all(one[2] for one in logged)


def test_tc_070_001_given_nobody_there_when_asked_again_in_the_same_run_then_only_once() -> None:
    # given
    clock = RecordingClock()
    attempts = Attempts(clock)

    def ask(system: str) -> object:
        return result_of(lambda: attempts.send(system, HttpRequest(address=NOWHERE)))

    first = ask("source")

    # when
    second = ask("source")

    # then
    assert isinstance(first, OSError)
    assert isinstance(second, OSError)
    assert clock.waited == [10, 20]
    ask("another source")
    attempts.begin()
    ask("source")
    assert clock.waited == [10, 20] * 3


def test_tc_070_001_given_a_final_status_when_it_comes_then_it_is_the_answer() -> None:
    # given
    clock = RecordingClock()
    with answering(System(Reply(status=500))) as address:
        attempts = Attempts(clock)

        # when
        answer = attempts.send("source", HttpRequest(address=address), final={500})

    # then
    assert (answer.status, clock.waited) == (500, [])


@pytest.mark.parametrize(
    ("first", "waited", "expected"),
    [
        pytest.param(refusal("unavailable"), [10], "Tiere", id="unavailable"),
        pytest.param(refusal("not_configured"), [], "not_configured", id="not configured"),
        pytest.param(Reply(body="{}"), [], "no usable answer", id="an answer without data"),
    ],
)
def test_tc_070_001_given_a_language_model_when_it_is_asked_then_again_only_if_it_is_away(
    first: Reply, waited: list[float], expected: str
) -> None:
    # given
    clock = RecordingClock()
    with answering(System(first, Reply(body='{"data": "Tiere"}'))) as address:
        model = LanguageModel(address, Attempts(clock))

        # when
        result = result_of(lambda: model.answer(QUESTION))

    # then
    assert (result.code if isinstance(result, LanguageModelUnavailable) else result) == expected
    assert clock.waited == waited


def test_tc_070_001_given_no_attempts_when_the_language_model_is_away_then_asked_once() -> None:
    # given
    system = System(refusal("unavailable"))
    with answering(system) as address:
        model = LanguageModel(address)

        # when
        result = result_of(lambda: model.answer(QUESTION))

    # then
    assert isinstance(result, LanguageModelUnavailable)
    assert system.asked == 1
