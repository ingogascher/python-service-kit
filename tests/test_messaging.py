"""Events gegen das Wegwerf-RabbitMQ (003 S-003, S-006 bis S-012, S-014, S-015)."""

import json
import logging
import os
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event as Flag
from typing import Any

import pytest
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel
from pydantic_core import core_schema
from sqlalchemy import MetaData, NullPool, Table, create_engine, select

from python_service_kit import jsonapi
from python_service_kit.database import migrate, open_database
from python_service_kit.messaging import events, outbox
from python_service_kit.messaging.events import Event, Handler, new_event, typed
from python_service_kit.messaging.receiver import Receiver
from tests import database_support
from tests.broker_support import (
    DEAD_LETTERS,
    EVENT,
    QUEUE,
    RECEIVER,
    SENDER,
    Proxy,
    channel_as,
    config_of,
    depth,
    empty_queues,
    give_back,
    no_way_to_wait,
    publish,
    take,
    wait_until,
)
from tests.notes_service import MIGRATIONS, NoteChanged, create_app
from tests.notes_store import NoteRow, Notes, StoredNote
from tests.support import result_of

pytestmark = pytest.mark.broker

RECORDED = json.loads((Path(__file__).parent / "recordings" / "go-event.json").read_text())
SECRET = "Buy milk for the secret party"  # noqa: S105 — Inhalt einer Notiz, kein Geheimnis
BODY = json.dumps(
    {"note_id": "n1", "version": "2026-01-01T10:00:00Z", "state": "active", "note": {"title": SECRET}}
).encode()
TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACE = {"traceparent": f"00-{TRACE_ID}-00f067aa0ba902b7-01"}
PYTHON_FIELDS = set(vars(logging.makeLogRecord({})))
WAITING = "names of the waiting events"
NOTE_IDS = "SELECT id FROM note"


@pytest.fixture(autouse=True)
def queues() -> None:
    """Jeder Test beginnt mit leeren Warteschlangen."""
    empty_queues()


@pytest.fixture(scope="module")
def spans() -> Iterator[InMemorySpanExporter]:
    """Alle Spans dieses Prozesses, auch die der Datenbankabfragen."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    SQLAlchemyInstrumentor().instrument()
    yield exporter
    SQLAlchemyInstrumentor().uninstrument()


@pytest.fixture
def url(url: str) -> str:
    """Eine Datenbank mit Notizen und Outbox."""
    migrate(url, MIGRATIONS)
    return url


def Delivery(id: str, name: str, occurred_at: datetime | None, attempt: int, body: bytes) -> events.Delivery:
    """Die erwartete Zustellung; die Klasse selbst nimmt nur benannte Angaben."""
    return events.Delivery(id=id, name=name, occurred_at=occurred_at, attempt=attempt, body=body)


def rows(url: str, asked: str) -> list[tuple[Any, ...]]:
    """Was gespeichert ist: die Namen der wartenden Events (`WAITING`) oder die Kennungen der Notizen."""
    if asked == NOTE_IDS:
        return database_support.rows(url, select(NoteRow.id))
    waiting = Table("event_outbox", MetaData(), autoload_with=create_engine(url, poolclass=NullPool))
    return database_support.rows(url, select(waiting.c.name).order_by(waiting.c.position))


@contextmanager
def receiving(handler: Handler, broker: str | None = None) -> Iterator[None]:
    """Der Empfänger läuft, solange der Block dauert."""
    receiver = Receiver(config_of(RECEIVER, broker), EVENT, handler)
    receiver.start()
    try:
        yield
    finally:
        receiver.stop()


@contextmanager
def sending(url: str, broker: str | None = None, **changes: Any) -> Iterator[None]:
    """Der Sender läuft, solange der Block dauert."""
    database = open_database(url)
    sender = outbox.OutboxSender(database, config_of(SENDER, broker, **changes))
    sender.start()
    try:
        yield
    finally:
        sender.stop()
        database.close()


def store(url: str, *new: Event) -> None:
    """Speichert die Events in einer bestätigten Transaktion."""
    with closing(open_database(url)) as database, database.transaction() as session:
        for event in new:
            outbox.add(session, event)


def numbered(number: int) -> Event:
    return new_event(EVENT, {"number": number})


def proxied(connected: bool = True) -> tuple[Proxy, str]:
    """Eine Zwischenstelle vor RabbitMQ und die Adresse darüber."""
    proxy = Proxy(os.environ["TEST_RABBITMQ_URL"], connected)
    return proxy, f"amqp://{proxy.address}/"


def environment(url: str, broker: str) -> dict[str, str]:
    return {
        "DATABASE_URL": url,
        "RABBITMQ_URL": broker,
        "RABBITMQ_USER": SENDER,
        "RABBITMQ_PASSWORD": os.environ["TEST_RABBITMQ_PASSWORD"],
        "RABBITMQ_RETRY_INTERVAL": "200ms",
    }


def named(spans: InMemorySpanExporter, name: str) -> ReadableSpan | None:
    return next((span for span in spans.get_finished_spans() if span.name.startswith(name)), None)


def test_tc_003_004_given_two_services_when_a_request_changes_a_note_then_one_trace_to_the_receiver(
    url: str, spans: InMemorySpanExporter
) -> None:
    # given
    app = create_app(environment(url, os.environ["TEST_RABBITMQ_URL"]))
    FastAPIInstrumentor.instrument_app(app)
    note = {"data": {"type": "notes", "attributes": {"title": "Milk"}}}

    # when
    with receiving(lambda _: None), TestClient(app) as client:
        spans.clear()
        answer = client.post("/notes", json=note, headers={"Content-Type": jsonapi.MEDIA_TYPE})
        arrived = wait_until(lambda: named(spans, f"process {EVENT}") is not None)

    # then
    assert answer.status_code == 201
    assert arrived
    request, query, send, process = (
        named(spans, name) for name in ("POST /notes", "INSERT", f"send {EVENT}", f"process {EVENT}")
    )
    assert request and query and send and process
    assert request.context and query.context and send.context and process.context and process.parent
    assert {span.context.trace_id for span in (query, send, process) if span.context} == {
        request.context.trace_id
    }
    assert process.parent.span_id == send.context.span_id


@pytest.mark.parametrize("committed", [True, False], ids=["committed", "rolled back"])
def test_tc_003_008_given_a_change_with_event_when_the_transaction_ends_then_both_or_neither(
    url: str, committed: bool
) -> None:
    # given
    received: list[events.Delivery] = []
    with closing(open_database(url)) as database, database.transaction() as session:
        Notes(session).save(StoredNote(id="n1", version=datetime.now(UTC), title="Milk"))
        outbox.add(session, numbered(1))

        # when
        session.commit() if committed else session.rollback()

    # then
    store(url, numbered(2))
    with receiving(received.append), sending(url):
        assert wait_until(lambda: any(json.loads(delivery.body) == {"number": 2} for delivery in received))
    assert [json.loads(delivery.body)["number"] for delivery in received] == ([1, 2] if committed else [2])
    assert rows(url, "SELECT id FROM note") == ([("n1",)] if committed else [])


def test_tc_003_009_given_an_outage_and_a_restart_when_rabbitmq_is_back_then_all_arrive_in_order(
    url: str,
) -> None:
    # given
    proxy, address = proxied(connected=False)
    with sending(url, address):
        store(url, *map(numbered, (1, 2, 3)))
    with sending(url, address):
        waiting = len(rows(url, WAITING))

        # when
        proxy.restore()
        arrived = wait_until(lambda: rows(url, WAITING) == [])

    # then
    assert waiting == 3
    assert arrived
    assert [json.loads(message["payload"])["number"] for message in take(QUEUE)] == [1, 2, 3]


def test_tc_003_009_given_nobody_listens_when_connecting_then_the_log_names_the_reason(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # given
    nobody = "amqp://127.0.0.1:1/"

    # when
    with receiving(lambda _: None, nobody):
        reported = wait_until(
            lambda: any(event_name(record) == "messaging.connection_failed" for record in caplog.records)
        )

    # then
    assert reported
    assert all(
        "refused" in str(reason)
        for reason in reasons_of(caplog, "messaging.connection_failed", "error.reason")
    )


def reasons_of(caplog: pytest.LogCaptureFixture, name: str, field: str) -> list[object]:
    """Diese Angabe aus jedem Eintrag des Kits mit diesem Namen."""
    found = [vars(record).get(field) for record in caplog.records if event_name(record) == name]
    assert found, f"no entry {name}"
    return found


def test_tc_003_010_given_a_forbidden_event_first_when_sending_then_both_wait_and_the_log_names_it(
    url: str, caplog: pytest.LogCaptureFixture
) -> None:
    # given
    forbidden = new_event("note.read.v1", {"title": SECRET})
    store(url, forbidden, numbered(2))

    # when
    with sending(url):
        reported = wait_until(
            lambda: any(event_name(record) == "messaging.publish_failed" for record in caplog.records)
        )

    # then
    assert reported
    assert rows(url, WAITING) == [("note.read.v1",), (EVENT,)]
    failure = next(record for record in caplog.records if event_name(record) == "messaging.publish_failed")
    assert failure.levelno == logging.ERROR
    assert vars(failure)["event"] == "note.read.v1"
    assert vars(failure)["messaging.message.id"] == str(forbidden.id)
    assert not mentions(caplog, SECRET)


def event_name(record: logging.LogRecord) -> object:
    return vars(record).get("event.name")


def mentions(caplog: pytest.LogCaptureFixture, text: str) -> bool:
    """Ob ein Eintrag den Text nennt, in der Meldung, einer Angabe oder der Ausnahme."""
    return any(
        text in f"{record.getMessage()} {extra_of(record)} {record.exc_info} {record.exc_text}"
        for record in caplog.records
    )


def extra_of(record: logging.LogRecord) -> dict[str, object]:
    """Die eigenen Angaben, ohne die Zahlen von Python: In einem Zeitstempel stünde der Text zufällig."""
    return {name: value for name, value in vars(record).items() if name not in PYTHON_FIELDS}


def test_tc_003_011_given_more_than_one_batch_when_sending_then_without_a_pause(url: str) -> None:
    # given
    store(url, *map(numbered, range(250)))

    # when
    with sending(url, retry_interval=timedelta(minutes=1)):
        sent = wait_until(lambda: rows(url, WAITING) == [], patience=30)

    # then
    assert sent
    assert depth(QUEUE) == 250


def test_tc_003_012_given_an_event_when_sending_then_the_agreed_message(url: str) -> None:
    # given
    event = Event(
        id=numbered(1).id, name=EVENT, occurred_at=datetime(2026, 1, 1, tzinfo=UTC), body=BODY, trace=TRACE
    )
    store(url, event)

    # when
    with sending(url):
        sent = wait_until(lambda: rows(url, WAITING) == [])

    # then
    assert sent
    with channel_as(RECEIVER) as channel:
        method, properties, body = channel.basic_get(QUEUE, auto_ack=True)
    assert method and properties and body
    assert (method.exchange, method.routing_key) == ("events", EVENT)
    assert (properties.message_id, properties.type, properties.timestamp) == (
        str(event.id),
        EVENT,
        1767225600,
    )
    assert (properties.delivery_mode, properties.content_type) == (2, "application/json")
    assert properties.user_id == SENDER
    assert str((properties.headers or {})["traceparent"]).split("-")[1] == TRACE_ID
    assert json.loads(body) == json.loads(BODY)


def test_tc_003_012_given_a_message_of_the_go_kit_when_receiving_then_everything_arrives() -> None:
    # given
    received: list[events.Delivery] = []

    # when
    with receiving(received.append):
        publish(
            RECORDED["body"].encode(),
            RECORDED["message_id"],
            RECORDED["headers"],
            timestamp=RECORDED["timestamp"],
        )
        arrived = wait_until(lambda: bool(received))

    # then
    assert arrived
    assert received == [
        Delivery(
            RECORDED["message_id"],
            RECORDED["type"],
            datetime.fromtimestamp(RECORDED["timestamp"], UTC),
            1,
            RECORDED["body"].encode(),
        )
    ]


def test_tc_003_013_given_an_accepted_event_when_processing_succeeds_then_done() -> None:
    # given
    received: list[events.Delivery] = []

    # when
    with receiving(received.append):
        publish(BODY)
        wait_until(lambda: bool(received))

    # then
    assert len(received) == 1
    assert (depth(QUEUE), depth(DEAD_LETTERS)) == (0, 0)


def test_tc_003_013_given_an_accepted_event_when_the_connection_ends_meanwhile_then_it_comes_again() -> None:
    # given
    proxy, address = proxied()
    received: list[events.Delivery] = []
    working, go_on = Flag(), Flag()

    def work(delivery: events.Delivery) -> None:
        received.append(delivery)
        working.set()
        go_on.wait(20)

    with receiving(work, address):
        publish(BODY)
        assert working.wait(20)

        # when
        proxy.cut()
        go_on.set()
        proxy.restore()
        again = wait_until(lambda: len(received) == 2)

    # then
    assert again
    assert [delivery.id for delivery in received] == ["m1", "m1"]
    assert depth(QUEUE) == 0


def failing(times: int, seen: list[tuple[int, str, bytes, str]]) -> Handler:
    """Scheitert so oft und merkt sich je Versuch Nummer, Kennung, Inhalt und Trace."""

    def handle(delivery: events.Delivery) -> None:
        context = trace.get_current_span().get_span_context()
        seen.append((delivery.attempt, delivery.id, delivery.body, f"{context.trace_id:032x}"))
        if len(seen) <= times:
            raise RuntimeError(f"cannot store {delivery.body.decode()}")

    return handle


@pytest.mark.parametrize(
    ("failures", "attempts", "dead"),
    [pytest.param(2, [1, 2, 3], 0, id="first two times"), pytest.param(99, [1, 2, 3, 4, 5], 1, id="always")],
)
def test_tc_003_014_given_failing_work_when_a_foreign_event_arrives_then_tried_again_then_dead_letter(
    failures: int, attempts: list[int], dead: int, caplog: pytest.LogCaptureFixture
) -> None:
    # given
    caplog.set_level(logging.INFO)
    seen: list[tuple[int, str, bytes, str]] = []

    # when
    with receiving(failing(failures, seen)):
        publish(BODY, headers=TRACE)
        wait_until(lambda: len(seen) == len(attempts) and depth(DEAD_LETTERS) == dead)

    # then
    assert seen == [(attempt, "m1", BODY, TRACE_ID) for attempt in attempts]
    assert (depth(QUEUE), depth(DEAD_LETTERS)) == (0, dead)
    assert not mentions(caplog, SECRET)


def test_tc_003_014_given_an_event_given_back_when_it_arrives_then_the_first_attempt_again() -> None:
    # given
    seen: list[tuple[int, str, bytes, str]] = []
    with receiving(failing(5, seen)):
        publish(BODY, headers=TRACE)
        assert wait_until(lambda: depth(DEAD_LETTERS) == 1)
        (message,) = take(DEAD_LETTERS)

        # when
        give_back(message)
        arrived = wait_until(lambda: len(seen) == 6)

    # then
    assert arrived
    assert seen[-1] == (1, "m1", BODY, TRACE_ID)
    assert depth(DEAD_LETTERS) == 0


def test_tc_003_014_given_no_way_to_wait_when_work_fails_then_dead_letter_and_no_other_harmed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # given
    received: list[str] = []

    def handle(delivery: events.Delivery) -> None:
        received.append(delivery.id)
        if delivery.id == "bad":
            raise RuntimeError("cannot store")

    publish(BODY, "bad")
    publish(BODY, "good")

    # when
    with no_way_to_wait(), receiving(handle):
        settled = wait_until(lambda: depth(DEAD_LETTERS) == 1 and "good" in received)

    # then
    assert settled
    assert received.count("good") == 1
    assert [message["properties"]["message_id"] for message in take(DEAD_LETTERS)] == ["bad"]
    assert depth(QUEUE) == 0
    assert set(reasons_of(caplog, "messaging.retry_failed", "error.type")) == {"RuntimeError"}


def changed(**changes: object) -> bytes:
    return json.dumps(json.loads(BODY) | changes).encode()


@pytest.mark.parametrize(
    ("body", "processed"),
    [
        pytest.param(f"{{{SECRET}".encode(), False, id="no JSON"),
        pytest.param(changed(note={"text": SECRET}), False, id="title missing"),
        pytest.param(changed(note={"title": 4711}), False, id="title is a number"),
        pytest.param(changed(state=SECRET), False, id="unknown state"),
        pytest.param(changed(counts={"milk": "5"}), False, id="number as text"),
        pytest.param(changed(version=1767225600), False, id="time as a number"),
        pytest.param(changed(counts={SECRET: "x"}), False, id="wrong value under a free name"),
        pytest.param(changed(colour="red"), True, id="additional field"),
    ],
)
def test_tc_003_016_given_a_typed_receiver_when_an_event_arrives_then_unreadable_at_once_in_dead_letter(
    body: bytes, processed: bool, caplog: pytest.LogCaptureFixture
) -> None:
    # given
    caplog.set_level(logging.INFO)
    received: list[NoteChanged] = []
    handler = typed(NoteChanged, lambda _, payload: received.append(payload))

    # when
    with receiving(handler):
        publish(body)
        wait_until(lambda: bool(received) or depth(DEAD_LETTERS) == 1)

    # then
    assert (len(received), depth(DEAD_LETTERS)) == ((1, 0) if processed else (0, 1))
    assert not any(event_name(record) == "messaging.retry_scheduled" for record in caplog.records)
    assert not mentions(caplog, SECRET)
    assert not mentions(caplog, "4711")


def test_tc_003_016_given_a_time_out_of_range_when_the_event_arrives_then_at_once_in_dead_letter(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # given
    received: list[events.Delivery] = []

    # when
    with receiving(received.append):
        publish(BODY, timestamp=1767225600000)
        dead = wait_until(lambda: depth(DEAD_LETTERS) == 1, patience=10)

    # then
    assert dead
    assert received == []
    assert not any(event_name(record) == "messaging.settle_failed" for record in caplog.records)


class Whole(int):
    """Eine Zahl mit eigener Prüfung, für die es kein JSON Schema gibt."""

    @classmethod
    def __get_pydantic_core_schema__(cls, *_: object) -> core_schema.CoreSchema:
        return core_schema.no_info_plain_validator_function(cls)


class Level(BaseModel):
    level: Whole


def test_tc_003_016_given_a_model_without_a_schema_when_an_event_arrives_then_read_like_any_other() -> None:
    # given
    levels: list[object] = []

    # when
    handler = result_of(lambda: typed(Level, lambda _, payload: levels.append(payload.level)))

    # then
    assert callable(handler)
    handler(Delivery("m1", EVENT, None, 1, b'{"level": "7"}'))
    assert levels == [7]


def test_tc_003_018_given_a_receiving_service_when_the_connection_breaks_then_answers_and_receives_again(
    url: str,
) -> None:
    # given
    proxy, address = proxied()
    received: list[events.Delivery] = []
    app = create_app(environment(url, address))
    with receiving(received.append, address), TestClient(app) as client:
        publish(BODY, "before")
        assert wait_until(lambda: len(received) == 1)

        # when
        proxy.cut()
        meanwhile = client.get("/notes").status_code
        proxy.restore()
        publish(BODY, "after")
        arrived = wait_until(lambda: len(received) == 2)

    # then
    assert meanwhile == 200
    assert arrived
    assert received[-1].id == "after"


def test_tc_003_018_given_an_event_in_process_when_the_connection_breaks_then_the_line_names_the_event(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # given
    proxy, address = proxied()
    begun, cut = Flag(), Flag()

    def wait_for_the_break(_: events.Delivery) -> None:
        begun.set()
        cut.wait(10)

    with receiving(wait_for_the_break, address):
        publish(BODY, "m7")
        assert begun.wait(10)

        # when
        proxy.cut()
        time.sleep(0.5)  # der Empfänger bemerkt den Abbruch, erst dann endet die Verarbeitung
        cut.set()
        wait_until(lambda: bool(unsettled(caplog)))
        proxy.restore()

    # then
    line = unsettled(caplog)[0]
    assert (line["event"], line["messaging.message.id"]) == (EVENT, "m7")


def unsettled(caplog: pytest.LogCaptureFixture) -> list[dict[str, object]]:
    return [extra_of(line) for line in caplog.records if event_name(line) == "messaging.settle_failed"]
