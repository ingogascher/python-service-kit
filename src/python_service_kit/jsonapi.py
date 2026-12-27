"""JSON:API für einen Service mit FastAPI (Zusatz `[fastapi]`): Antworten, Fehler, Medientyp.

`install(app)` gilt für jeden Weg des Service. Verknüpfungen, Blättern und der Header `Accept` gehören nicht
dazu.
"""

import logging
from collections.abc import Iterable, Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

_LOG = logging.getLogger(__name__)
_WITHOUT_CONTENT = {204, 205, 304}

MEDIA_TYPE = "application/vnd.api+json"

_CODES = {
    400: "invalid_request",
    401: "invalid_token",
    415: "unsupported_media_type",
    500: "internal_error",
    503: "unavailable",
}
_BODY = "body"
_INVALID_JSON = "json_invalid"


class JsonApiResponse(JSONResponse):
    """Eine Antwort im Medientyp von JSON:API."""

    media_type = MEDIA_TYPE


class Resource[A: BaseModel](BaseModel):
    """Ein Objekt aus Typ, Kennung und Attributen."""

    type: str
    id: str
    attributes: A


class NewResource[A: BaseModel](BaseModel):
    """Ein Objekt in einer Anfrage; seine Kennung vergibt der Service."""

    type: str
    attributes: A


class RequestDocument[A: BaseModel](BaseModel):
    """Der Inhalt einer Anfrage: `{"data": {"type": …, "attributes": …}}`."""

    data: NewResource[A]


def document[A: BaseModel](
    data: Resource[A] | Iterable[Resource[A]], status_code: int = HTTPStatus.OK
) -> JsonApiResponse:
    """Die Antwort mit einem Objekt oder einer Liste; fehlende Werte stehen nicht darin."""
    content = _plain(data) if isinstance(data, Resource) else [_plain(resource) for resource in data]
    return JsonApiResponse({"data": content}, status_code)


def _plain(resource: Resource[Any]) -> dict[str, Any]:
    return resource.model_dump(mode="json", by_alias=True, exclude_none=True)


def install(app: FastAPI, unavailable: Iterable[type[Exception]] = ()) -> None:
    """Jeder Fehler der App in der Form von JSON:API; Ausnahmen aus `unavailable` antworten 503.

    Einen unerwarteten Fehler loggt der Webserver; in der Antwort steht nur, dass es ihn gab.
    """
    app.add_middleware(_MediaTypeCheck)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(Exception, _unexpected)
    for kind in unavailable:
        app.add_exception_handler(kind, _unavailable)


def _error(
    status: int, title: str | None = None, source: Mapping[str, str] | None = None
) -> dict[str, object]:
    phrase = HTTPStatus(status).phrase
    error: dict[str, object] = {
        "status": str(status),
        "code": _CODES.get(status, phrase.lower().replace(" ", "_")),
        "title": title or phrase,
    }
    return error | ({"source": source} if source else {})


def _answer(
    status: int, errors: list[dict[str, object]], headers: Mapping[str, str] | None = None
) -> JsonApiResponse:
    return JsonApiResponse({"errors": errors}, status, headers)


async def _http_error(_: Request, error: Exception) -> Response:
    assert isinstance(error, HTTPException)  # noqa: S101 — so angemeldet
    if error.status_code in _WITHOUT_CONTENT:
        return Response(status_code=error.status_code, headers=error.headers)
    title = error.detail if isinstance(error.detail, str) else None
    return _answer(error.status_code, [_error(error.status_code, title)], error.headers)


async def _invalid_request(_: Request, error: Exception) -> JsonApiResponse:
    assert isinstance(error, RequestValidationError)  # noqa: S101 — so angemeldet
    errors = [_error(400, problem["msg"], _source(problem)) for problem in error.errors()]
    return _answer(400, errors)


def _source(problem: Mapping[str, Any]) -> dict[str, str]:
    """Die Stelle: im Inhalt als JSON Pointer, sonst der Name von Parameter oder Header."""
    place, *path = problem["loc"]
    if place != _BODY and not path:  # mehrere Parameter passen nicht zusammen
        return {}
    if place != _BODY:
        return {"header" if place == "header" else "parameter": str(path[0])}
    if problem["type"] == _INVALID_JSON:
        return {"pointer": ""}
    return {"pointer": "".join(f"/{str(step).replace('~', '~0').replace('/', '~1')}" for step in path)}


async def _unexpected(_: Request, __: Exception) -> JsonApiResponse:
    return _answer(500, [_error(500)])


async def _unavailable(_: Request, error: Exception) -> JsonApiResponse:
    _LOG.error("a dependency is unavailable", exc_info=error, extra={"event.name": "http.unavailable"})
    return _answer(503, [_error(503)])


class _MediaTypeCheck:
    """Lehnt einen Inhalt mit anderem Medientyp ab, bevor ihn jemand liest."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and _has_foreign_body(Request(scope)):
            await _answer(415, [_error(415, f"content must be {MEDIA_TYPE}")])(scope, receive, send)
            return
        await self._app(scope, receive, send)


def _has_foreign_body(request: Request) -> bool:
    has_body = request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    return has_body and media_type != MEDIA_TYPE
