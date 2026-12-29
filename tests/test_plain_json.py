"""Fehler in einfachem JSON (018 S-006)."""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from python_service_kit import plain_json


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    plain_json.install(app, unavailable=[ConnectionRefusedError])

    @app.get("/notes/{number}")
    def note(number: int) -> None:
        raise {
            1: HTTPException(409, "schon da", {"Retry-After": "5"}),
            2: ConnectionRefusedError(),
            3: RuntimeError("geheim"),
        }[number]

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        pytest.param("/notes/1", 409, "conflict", id="error of the way"),
        pytest.param("/notes/2", 503, "unavailable", id="dependency away"),
        pytest.param("/notes/3", 500, "internal_error", id="unexpected"),
        pytest.param("/notes/x", 400, "invalid_request", id="invalid"),
        pytest.param("/nothing", 404, "not_found", id="unknown way"),
    ],
)
def test_tc_018_004_given_a_failing_request_when_sending_then_only_its_code(
    client: TestClient, path: str, status: int, code: str
) -> None:
    # given
    failing = path

    # when
    response = client.get(failing)

    # then
    assert (response.status_code, response.json()) == (status, {"error": code})
    assert response.headers.get("Retry-After") == ("5" if status == 409 else None)
