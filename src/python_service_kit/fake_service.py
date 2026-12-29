"""Ersatz für einen anderen Service über HTTP, der seinen Vertrag hält (Zusatz `[contracts]`).

Nur für Tests: Jede Anfrage und jede Antwort muss dem Vertrag folgen, sonst steht sie in `violations`.
"""

import json
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import TracebackType
from typing import Self

from pydantic import BaseModel, JsonValue

from python_service_kit.contracts import Contracts, ContractViolation

_BROKEN_CONTRACT = 500
_JSON = "application/json"


class FakeAnswer(BaseModel, frozen=True):
    """Status und Inhalt einer Antwort."""

    status: int
    content: JsonValue


type Answering = Callable[[str, bytes], FakeAnswer | None]


class FakeService:
    """Steht für den Service `api` (`http/<api>.openapi.yaml`), solange der `with`-Block läuft.

    `answering` bekommt Pfad und Inhalt der Anfrage; `None` heißt: Die Verbindung endet ohne Antwort.
    """

    def __init__(self, contracts: Contracts, api: str, answering: Answering) -> None:
        self.violations: list[str] = []
        self._contracts = contracts
        self._api = api
        self._answering = answering
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(self))

    @property
    def url(self) -> str:
        """Seine Adresse."""
        return f"http://127.0.0.1:{self._server.server_port}"

    def __enter__(self) -> Self:
        Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        self._server.shutdown()
        self._server.server_close()

    def answer(self, method: str, path: str, media_type: str, body: bytes) -> tuple[int, bytes] | None:
        """Status und Inhalt zu einer Anfrage; bricht etwas den Vertrag, 500."""
        try:
            self._contracts.check_request(self._api, method, path, media_type, body)
            answer = self._answering(path, body)
            if answer is None:
                return None
            content = json.dumps(answer.content).encode()
            self._contracts.check_response(self._api, method, path, answer.status, _JSON, content)
        except ContractViolation as violation:
            self.violations.append(str(violation))
            return _BROKEN_CONTRACT, b"{}"
        return answer.status, content


def _handler_for(service: FakeService) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _answer(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            asked_as = self.headers.get("Content-Type", "")
            answer = service.answer(self.command, self.path, asked_as, body)
            if answer is None:
                return
            status, content = answer
            self.send_response(status)
            self.send_header("Content-Type", _JSON)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _answer  # noqa: N815 — Namen vorgegeben

        def log_message(self, *_: object) -> None:
            """Kein Zugriffslog im Testlauf."""

    return Handler
