"""Prüfung gegen Verträge und Beispiele für Empfänger (003 S-016, S-017)."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from python_service_kit.contracts import Contracts, ContractViolation
from tests.support import raised, result_of

REPOSITORY = Path(__file__).parent / "testdata" / "contracts"
EVENT = "note.changed.v1"
JSON_API = "application/vnd.api+json"
JSON = "application/json"
VALID = {"note_id": "n1", "version": "2026-01-01T10:00:00Z", "state": "active", "note": {"title": "Milk"}}
NOTE = {"type": "notes", "id": "n1", "attributes": {"title": "Milk"}}
LINE = {
    "timestamp": "2026-01-01T10:00:00.000Z",
    "severity_text": "INFO",
    "severity_number": 9,
    "message": "started",
    "service.name": "notes-service",
    "service.version": "1",
    "deployment.environment.name": "test",
}


def event(name: str = EVENT, **changes: object) -> None:
    Contracts(REPOSITORY).check_event(name, json.dumps(VALID | changes).encode())


def answer(path: str = "/notes/n1", status: int = 200, **changes: object) -> None:
    Contracts(REPOSITORY).check_response(
        "notes-service", "GET", path, status, JSON_API, json.dumps({"data": NOTE | changes}).encode()
    )


def error_answer() -> None:
    Contracts(REPOSITORY).check_response("notes-service", "GET", "/notes", 503, JSON_API, b'{"errors": []}')


def answer_of(path: str, status: int, title: object = "Milk") -> None:
    Contracts(REPOSITORY).check_response(
        "ways-service", "GET", path, status, "application/json", json.dumps({"title": title}).encode()
    )


def other_answer(status: int, media_type: str, body: bytes) -> None:
    Contracts(REPOSITORY).check_response("ways-service", "GET", "/other", status, media_type, body)


def request(body: bytes = b'{"title": "Milk"}', path: str = "/titles", media_type: str = JSON) -> None:
    Contracts(REPOSITORY).check_request("ways-service", "POST", path, media_type, body)


def line(**changes: object) -> None:
    Contracts(REPOSITORY).check_log_line(
        json.dumps({k: v for k, v in (LINE | changes).items() if v is not None})
    )


@pytest.mark.parametrize(
    "check",
    [
        event,
        answer,
        error_answer,
        line,
        request,
        pytest.param(
            lambda: Contracts(REPOSITORY).check_request("ways-service", "GET", "/other", "", b""),
            id="request without a body",
        ),
        pytest.param(lambda: answer_of("/shared", 200), id="answer in a second file"),
        pytest.param(lambda: answer_of("/shared", 201), id="status as a number"),
        pytest.param(lambda: answer_of("/ranges", 204), id="status as a range"),
        pytest.param(lambda: answer_of("/ranges", 404), id="any other status"),
        pytest.param(lambda: other_answer(200, "text/plain; charset=utf-8", b"hello"), id="text"),
        pytest.param(lambda: other_answer(201, "application/json", b"{}"), id="without a schema"),
    ],
)
def test_tc_003_019_given_a_contract_when_checking_what_follows_it_then_passed(
    check: Callable[[], None],
) -> None:
    # given
    follows_the_contract = check

    # when
    error = raised(follows_the_contract)

    # then
    assert error is None


@pytest.mark.parametrize(
    ("check", "place"),
    [
        pytest.param(lambda: event(note={"title": ""}), "$.note.title", id="included part"),
        pytest.param(lambda: event(version="yesterday"), "$.version", id="invalid time"),
        pytest.param(lambda: answer(id=7), "$.data.id", id="wrong type in the answer"),
        pytest.param(lambda: line(**{"service.name": None}), "service.name", id="line without origin"),
        pytest.param(lambda: event("note.gone.v1"), "note.gone.v1", id="unknown event"),
        pytest.param(lambda: answer("/note"), "/note", id="unknown way"),
        pytest.param(lambda: answer(status=404), "404", id="unknown status"),
        pytest.param(
            lambda: Contracts(REPOSITORY).check_event(EVENT, b"{"), f"{EVENT}: not JSON", id="no JSON"
        ),
        pytest.param(lambda: answer_of("/shared", 200, 7), "$.title", id="wrong type in a second file"),
        pytest.param(lambda: answer_of("/shared", 201, 7), "$.title", id="wrong type, status as a number"),
        pytest.param(lambda: answer_of("/ranges", 204, 7), "$.title", id="wrong type, status as a range"),
        pytest.param(lambda: answer_of("/ranges", 404, 7), "$.title", id="wrong type, any other status"),
        pytest.param(lambda: request(b'{"title": 7}'), "$.title", id="wrong type in the request"),
        pytest.param(lambda: request(b""), "POST /titles", id="request without its body"),
        pytest.param(lambda: request(media_type="text/plain"), "text/plain", id="request as text"),
        pytest.param(lambda: request(path="/title"), "/title", id="request on an unknown way"),
    ],
)
def test_tc_003_019_given_a_contract_when_checking_what_breaks_it_then_the_place_is_named(
    check: Callable[[], None], place: str
) -> None:
    # given
    breaks_the_contract = check

    # when
    error = raised(breaks_the_contract)

    # then
    assert isinstance(error, ContractViolation)
    assert place in str(error)


def test_tc_003_020_given_examples_and_counterexamples_when_asking_then_all_with_their_fate() -> None:
    # given
    repository = REPOSITORY

    # when
    samples = Contracts(repository).samples(EVENT)

    # then
    assert [(sample.reason, sample.accepted) for sample in samples] == [
        (None, True),
        (None, True),
        ("unknown-field", True),
        ("without-title", False),
    ]
    assert json.loads(samples[0].body)["note"] == {"title": "Milk"}


def test_tc_003_020_given_a_contract_of_parts_when_asking_then_an_unknown_field_is_accepted_too() -> None:
    # given
    repository = REPOSITORY

    # when
    samples = Contracts(repository).samples("note.composed.v1")

    # then
    assert [(sample.reason, sample.accepted) for sample in samples] == [
        (None, True),
        ("unknown-field", True),
        ("unknown-field-in-choice", True),
        ("without-id", False),
        ("wrong-choice", False),
    ]
    assert [sample.accepted for sample in Contracts(repository).samples("note.free.v1")] == [True, False]


@pytest.mark.parametrize(
    "name", ["note.untold.v1", "note.unproven.v1"], ids=["no examples", "no counterexamples"]
)
def test_tc_003_020_given_a_kind_is_missing_when_asking_then_failed(name: str) -> None:
    # given
    repository = REPOSITORY

    # when
    result = result_of(lambda: Contracts(repository).samples(name))

    # then
    assert isinstance(result, ContractViolation)
    assert name in str(result)
