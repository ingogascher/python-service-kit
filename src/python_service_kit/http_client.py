"""Eine Anfrage an eine fremde Quelle, mit Grenzen für Dauer und Größe. Das Tempo hält ein, wer fragt."""

import re
import time
import urllib.request
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from http.client import HTTPResponse
from urllib.error import HTTPError

from pydantic import BaseModel

_AT_ONCE = 65_536
_SECONDS = re.compile(r"[0-9]{1,8}")


class HttpRequest(BaseModel, frozen=True):
    """Was hinausgeht: mit `body` ein POST, sonst ein GET; ohne `User-Agent` in `headers` geht keiner hinaus.
    `patience` sind die Sekunden für die ganze Antwort; verstummt die Quelle mittendrin, kann es doppelt so
    lange dauern. `largest_body` ist ihre höchste Größe in Bytes, wie sie übertragen wird.
    """

    address: str
    headers: Mapping[str, str] = {}
    body: bytes | None = None
    patience: float = 30.0
    largest_body: int = 20_000_000


class HttpAnswer(BaseModel, frozen=True):
    """Was zurückkam, gleich mit welchem Status; die Namen der Header sind klein geschrieben."""

    status: int
    headers: Mapping[str, str]
    body: bytes

    def advised_wait(self, now: datetime) -> timedelta | None:
        """Die Frist aus `Retry-After`, Sekunden oder Datum; `None`, wenn sie fehlt oder unlesbar ist."""
        advice = self.headers.get("retry-after", "").strip()
        if _SECONDS.fullmatch(advice):
            return timedelta(seconds=int(advice))
        try:
            until = parsedate_to_datetime(advice)
        except ValueError, OverflowError:
            return None
        return until.replace(tzinfo=until.tzinfo or UTC) - now


def _opener() -> urllib.request.OpenerDirector:
    """Ohne den Teil für Umleitungen: Eine Umleitung ist eine Antwort wie jede andere, gefragt wird nur die
    genannte Adresse.
    """
    opener = urllib.request.OpenerDirector()
    # Sonst trüge urllib seinen eigenen Namen als `User-Agent` ein.
    opener.addheaders = []
    for handler in (
        urllib.request.ProxyHandler(),
        urllib.request.HTTPHandler(),
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.UnknownHandler(),
    ):
        opener.add_handler(handler)
    return opener


_OPENER = _opener()


def send(request: HttpRequest) -> HttpAnswer:
    """Fragt genau einmal; ohne ganze Antwort in der Frist wirft es `OSError` oder `HTTPException`."""
    until = time.monotonic() + request.patience
    outgoing = urllib.request.Request(  # noqa: S310 — die Adresse kommt aus der Einstellung des Service
        request.address, request.body, dict(request.headers)
    )
    try:
        answer = _OPENER.open(outgoing, timeout=request.patience)
    except HTTPError as refused:
        answer = refused
    with answer:
        headers = {name.lower(): value for name, value in answer.headers.items()}
        body = _body(answer, until, request.largest_body)
        return HttpAnswer(status=answer.status, headers=headers, body=body)


def _body(answer: HTTPResponse, until: float, largest: int) -> bytes:
    """Der ganze Inhalt. Die Frist der Verbindung gilt nur zwischen zwei Stücken, darum hier die Prüfung."""
    pieces: list[bytes] = []
    size = 0
    # `read1` liefert, was schon da ist; `read` wartete auf alles, wie langsam es auch tröpfelt.
    while piece := answer.read1(_AT_ONCE):
        pieces.append(piece)
        size += len(piece)
        if size > largest:
            raise OSError("the answer is too large")
        if time.monotonic() > until:
            raise TimeoutError("the answer takes too long")
    expected = answer.headers.get("Content-Length", "")
    # Ein 304 nennt die Größe des Inhalts, den es nicht mitschickt.
    is_empty = answer.status == HTTPStatus.NOT_MODIFIED
    if not is_empty and expected.isdecimal() and size < int(expected):
        raise OSError("the answer broke off")
    return b"".join(pieces)
