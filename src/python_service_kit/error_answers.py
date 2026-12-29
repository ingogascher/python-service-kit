"""Fehler eines Service mit FastAPI in einer Form (Zusatz `[fastapi]`); welche, sagen `jsonapi` und
`plain_json`.
"""

import logging
from collections.abc import Callable, Iterable
from http import HTTPStatus

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

_LOG = logging.getLogger(__name__)
_WITHOUT_CONTENT = {204, 205, 304}

_CODES = {
    400: "invalid_request",
    401: "invalid_token",
    415: "unsupported_media_type",
    500: "internal_error",
    503: "unavailable",
}

type AnswerTo = Callable[[int, Exception], Response]


def code_of(status: int) -> str:
    """Der Code zu diesem Status, in jeder Form derselbe."""
    return _CODES.get(status, HTTPStatus(status).phrase.lower().replace(" ", "_"))


def answer_errors(app: FastAPI, unavailable: Iterable[type[Exception]], answer: AnswerTo) -> None:
    """Jeden Fehler der App beantwortet `answer` mit seinem Status; Ausnahmen aus `unavailable` sind 503.

    Einen unerwarteten Fehler loggt der Webserver.
    """

    async def http_error(_: Request, error: Exception) -> Response:
        assert isinstance(error, HTTPException)  # noqa: S101 — so angemeldet
        if error.status_code in _WITHOUT_CONTENT:
            return Response(status_code=error.status_code, headers=error.headers)
        return answer(error.status_code, error)

    async def invalid_request(_: Request, error: Exception) -> Response:
        return answer(400, error)

    async def unexpected(_: Request, error: Exception) -> Response:
        return answer(500, error)

    async def no_dependency(_: Request, error: Exception) -> Response:
        _LOG.error("a dependency is unavailable", exc_info=error, extra={"event.name": "http.unavailable"})
        return answer(503, error)

    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(Exception, unexpected)
    for kind in unavailable:
        app.add_exception_handler(kind, no_dependency)
