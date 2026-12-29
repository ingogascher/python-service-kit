"""JSON:API für einen Service mit FastAPI (Zusatz `[fastapi]`): Antworten, Fehler, Medientyp.

`install(app)` gilt für jeden Weg des Service. Verknüpfungen, Blättern und der Header `Accept` gehören nicht
dazu.
"""

from collections.abc import Iterable, Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from python_service_kit.error_answers import answer_errors, code_of

MEDIA_TYPE = "application/vnd.api+json"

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
    answer_errors(app, unavailable, _answer_to)


def _error(
    status: int, title: str | None = None, source: Mapping[str, str] | None = None
) -> dict[str, object]:
    phrase = HTTPStatus(status).phrase
    error: dict[str, object] = {
        "status": str(status),
        "code": code_of(status),
        "title": title or phrase,
    }
    return error | ({"source": source} if source else {})


def _answer(
    status: int, errors: list[dict[str, object]], headers: Mapping[str, str] | None = None
) -> JsonApiResponse:
    return JsonApiResponse({"errors": errors}, status, headers)


def _answer_to(status: int, error: Exception) -> JsonApiResponse:
    if isinstance(error, RequestValidationError):
        errors = [_error(status, problem["msg"], _source(problem)) for problem in error.errors()]
        return _answer(status, errors)
    if isinstance(error, HTTPException):
        title = error.detail if isinstance(error.detail, str) else None
        return _answer(status, [_error(status, title)], error.headers)
    return _answer(status, [_error(status)])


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
