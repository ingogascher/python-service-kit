"""Gespeicherte Events, ohne RabbitMQ (003 S-015)."""

import logging
from collections.abc import Iterator
from contextlib import closing

import pytest
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy.exc import IntegrityError

from python_service_kit.database import migrate, open_database
from python_service_kit.logs import LogContractFormatter
from python_service_kit.messaging import outbox
from python_service_kit.messaging.events import Event, new_event
from tests.notes_service import MIGRATIONS
from tests.support import raised

SECRET = "Buy milk for the secret party"  # noqa: S105 — Inhalt einer Notiz, kein Geheimnis


@pytest.fixture
def spans() -> Iterator[InMemorySpanExporter]:
    """Die Spans der Datenbankabfragen, wie OpenTelemetry sie verschickt."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    SQLAlchemyInstrumentor().instrument(tracer_provider=provider)
    yield exporter
    SQLAlchemyInstrumentor().uninstrument()


def test_tc_049_015_given_a_stored_event_when_storing_it_again_then_the_log_names_nothing_of_it(
    url: str, spans: InMemorySpanExporter
) -> None:
    # given
    migrate(url, MIGRATIONS)
    event = new_event("notes.note_changed.v1", {"title": SECRET})
    store(url, event)

    # when
    error = raised(lambda: store(url, event))

    # then
    assert isinstance(error, IntegrityError)
    line = logged(error)
    assert "IntegrityError" in line
    assert SECRET not in line
    assert str(event.id) not in line
    failed = [span.status.description for span in spans.get_finished_spans() if span.status.description]
    assert failed
    assert str(event.id) not in "".join(failed)


def store(url: str, event: Event) -> None:
    """Speichert das Event in einer eigenen Transaktion."""
    with closing(open_database(url)) as database, database.transaction() as session:
        outbox.add(session, event)


def logged(error: Exception) -> str:
    """Die Logzeile des Service mit dieser Ausnahme."""
    record = logging.LogRecord(
        "service", logging.ERROR, __file__, 1, "failed", None, (type(error), error, error.__traceback__)
    )
    return LogContractFormatter({}).format(record)
