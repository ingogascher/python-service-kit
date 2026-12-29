"""Hilfe für die Tests eines Service (Zusatz `[fastapi]`): unerwartete Fehler im Log wie im Betrieb."""

import logging
from collections.abc import Sequence

from starlette.types import ASGIApp, Receive, Scope, Send


def logging_errors(app: ASGIApp) -> ASGIApp:
    """Die App hinter einem Webserver, der ihre unerwarteten Fehler loggt wie Uvicorn.

    Starlettes `TestClient` tut das nicht. Der Fehler geht danach weiter.
    """

    async def serve(scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await app(scope, receive, send)
        except Exception:
            logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
            raise

    return serve


def logged_errors(records: Sequence[logging.LogRecord]) -> list[BaseException]:
    """Die Ausnahmen, die im Log stehen, etwa in `caplog.records`."""
    return [record.exc_info[1] for record in records if record.exc_info and record.exc_info[1]]
