"""Eine Anfrage an eine fremde Quelle hält ihre Grenzen ein, und ihre Antwort nennt die verlangte Frist."""

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler

import pytest

from python_service_kit.http_client import HttpAnswer, HttpRequest, send
from tests.support import result_of, serving

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


class Source(BaseHTTPRequestHandler):
    """Antwortet je Weg anders."""

    def do_GET(self) -> None:  # noqa: N802 — Name vorgegeben von http.server
        self.send_response({"/moved": 302, "/unchanged": 304, "/busy": 429}.get(self.path, 200))
        self.send_header("Location", "http://[unreadable/")
        self.send_header("X-Asked-By", self.headers.get("User-Agent", "nobody"))
        if self.path in {"/broken-off", "/unchanged"}:
            self.send_header("Content-Length", "100")
        self.end_headers()
        for piece in () if self.path == "/unchanged" else (b"first ", b"second"):
            self.wfile.write(piece)
            self.wfile.flush()
            time.sleep(0.2 if self.path == "/slow" else 0)

    def do_POST(self) -> None:  # noqa: N802
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.rfile.read(int(self.headers["Content-Length"])))

    def log_message(self, format: str, *args: object) -> None:
        """Kein Zugriffslog im Testlauf."""


@pytest.fixture(scope="module")
def source() -> Iterator[str]:
    with serving(Source) as address:
        yield address


@pytest.mark.parametrize(
    ("path", "body", "expected"),
    [
        pytest.param("/", None, (200, b"first second"), id="answer"),
        pytest.param("/", b"question", (200, b"question"), id="with a body"),
        pytest.param("/moved", None, (302, b"first second"), id="a redirect is not followed"),
        pytest.param("/unchanged", None, (304, b""), id="unchanged"),
        pytest.param("/busy", None, (429, b"first second"), id="refused"),
    ],
)
def test_given_a_source_when_asked_then_its_answer(
    source: str, path: str, body: bytes | None, expected: tuple[int, bytes]
) -> None:
    # given
    request = HttpRequest(address=source + path, headers={"User-Agent": "test"}, body=body)

    # when
    answer = send(request)

    # then
    assert (answer.status, answer.body) == expected
    assert body or answer.headers["x-asked-by"] == "test"


def test_given_no_user_agent_when_asked_then_the_source_gets_none(source: str) -> None:
    # given
    request = HttpRequest(address=source + "/")

    # when
    answer = send(request)

    # then
    assert answer.headers["x-asked-by"] == "nobody"


@pytest.mark.parametrize(
    ("path", "limits", "expected"),
    [
        pytest.param("/", {"largest_body": 11}, "the answer is too large", id="too large"),
        pytest.param("/slow", {"patience": 0.1}, "timed out|takes too long", id="too slow"),
        pytest.param("/broken-off", {}, "broke off", id="broken off"),
    ],
)
def test_given_an_answer_beyond_the_limits_when_asked_then_an_error(
    source: str, path: str, limits: dict[str, float], expected: str
) -> None:
    # given
    request = HttpRequest.model_validate({"address": source + path, **limits})

    # when
    result = result_of(lambda: send(request))

    # then
    assert isinstance(result, OSError)
    assert any(part in str(result) for part in expected.split("|"))


@pytest.mark.parametrize(
    ("advice", "expected"),
    [
        pytest.param({"retry-after": "120"}, timedelta(minutes=2), id="seconds"),
        pytest.param({"retry-after": "Wed, 30 Dec 2026 13:00:00 GMT"}, timedelta(hours=1), id="date"),
        pytest.param({"retry-after": "soon"}, None, id="unreadable"),
        pytest.param({"retry-after": "Wed, 30 Dec 2026 13:00:00 +99999999999999"}, None, id="impossible"),
        pytest.param({}, None, id="missing"),
    ],
)
def test_given_a_refusal_when_asked_how_long_to_wait_then_as_advised(
    advice: dict[str, str], expected: timedelta | None
) -> None:
    # given
    answer = HttpAnswer(status=429, headers=advice, body=b"")

    # when
    wait = answer.advised_wait(NOW)

    # then
    assert wait == expected
