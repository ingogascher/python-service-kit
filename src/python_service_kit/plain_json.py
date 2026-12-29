"""Einfaches JSON für einen Service mit FastAPI, den kein Browser anspricht (Zusatz `[fastapi]`): jeder Fehler
als `{"error": Code}`.
"""

from collections.abc import Iterable

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from python_service_kit.error_answers import answer_errors, code_of


def install(app: FastAPI, unavailable: Iterable[type[Exception]] = ()) -> None:
    """Jeder Fehler der App in dieser Form; Ausnahmen aus `unavailable` antworten 503."""
    answer_errors(app, unavailable, _answer)


def _answer(status: int, error: Exception) -> JSONResponse:
    headers = error.headers if isinstance(error, HTTPException) else None
    return JSONResponse({"error": code_of(status)}, status, headers)
