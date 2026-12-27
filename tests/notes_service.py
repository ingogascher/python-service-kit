"""Der Beispiel-Service der Tests: Notizen mit JSON:API, PostgreSQL und Events, gebaut nur aus dem Kit.

`python -m tests.notes_service` startet ihn als eigenen Prozess.
"""

import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

import psycopg
import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from pydantic import AwareDatetime, BaseModel

from python_service_kit import jsonapi, logs
from python_service_kit.database import answers, open_pool
from python_service_kit.health import health_router
from python_service_kit.messaging import outbox
from python_service_kit.messaging.connection import RabbitConfig
from python_service_kit.messaging.events import new_event
from python_service_kit.settings import Settings

MIGRATIONS = Path(__file__).parent / "testdata" / "notes" / "migrations"
CHANGED = "note.changed.v1"
NOTES = "notes"


class Note(BaseModel):
    """Die Attribute einer Notiz."""

    title: str


class NoteChanged(BaseModel):
    """Das Event: der volle Stand einer Notiz."""

    note_id: str
    version: AwareDatetime
    state: Literal["active", "withdrawn"]
    note: Note
    counts: dict[str, int] = {}


def create_app(env: Mapping[str, str]) -> FastAPI:
    """Der Service mit den Einstellungen aus dieser Umgebung."""
    settings = Settings(env)
    url = settings.text("DATABASE_URL")
    config = RabbitConfig.from_settings(settings)
    settings.check()
    pool = open_pool(url)
    sender = outbox.OutboxSender(pool, config)

    @asynccontextmanager
    async def running(_: FastAPI) -> AsyncIterator[None]:
        sender.start()
        yield
        sender.stop()
        pool.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=running)
    jsonapi.install(app, unavailable=(psycopg.OperationalError, PoolTimeout))
    app.include_router(health_router(lambda: answers(url)))

    @app.get("/notes")
    def list_notes() -> JSONResponse:
        with pool.connection() as connection:
            rows = connection.execute("SELECT id, title FROM note ORDER BY id").fetchall()
        return jsonapi.document(
            jsonapi.Resource(type=NOTES, id=id, attributes=Note(title=title)) for id, title in rows
        )

    @app.post("/notes")
    def write_note(document: jsonapi.RequestDocument[Note]) -> JSONResponse:
        note, note_id, now = document.data.attributes, str(uuid4()), datetime.now(UTC)
        with pool.connection() as connection:
            connection.execute("INSERT INTO note VALUES (%s, %s, %s)", (note_id, now, note.title))
            changed = NoteChanged(note_id=note_id, version=now, state="active", note=note)
            outbox.add(connection, new_event(CHANGED, changed))
        sender.wake()
        return jsonapi.document(jsonapi.Resource(type=NOTES, id=note_id, attributes=note), 201)

    @app.get("/broken")
    def broken() -> JSONResponse:
        raise RuntimeError("secret detail")

    return app


if __name__ == "__main__":
    logs.configure()
    uvicorn.run(create_app(os.environ), host="127.0.0.1", port=int(os.environ["PORT"]), log_config=None)
