"""Antworten, Fehler und Medientyp von JSON:API (003 S-018 bis S-020)."""

import logging
from collections.abc import Iterator
from typing import Annotated, Self

import psycopg  # noqa: TID251 — Beispiel einer fremden Ausnahme, keine Datenbank
import pytest
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel, model_validator

from python_service_kit import jsonapi
from python_service_kit.auth import TokenVerifier, User
from python_service_kit.fastapi import require_roles
from tests.support import ISSUER, Keys, KeySourceFake, sign, valid_claims

KEYS = Keys()
SIGNED_IN = {"Authorization": f"Bearer {sign(KEYS, valid_claims())}"}
NOTE = {"data": {"type": "notes", "attributes": {"title": "Milk"}}}
NO_TITLE = '{"data": {"type": "notes", "attributes": {}}}'
TITLE = {"pointer": "/data/attributes/title"}
INVALID = "invalid_request"
AS_JSON_API = {"Content-Type": jsonapi.MEDIA_TYPE}


class Note(BaseModel):
    title: str
    colour: str | None = None


class Span(BaseModel):
    """Zwei Parameter, die zueinander passen müssen."""

    first: int
    last: int

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.first > self.last:
            raise ValueError("first is after last")
        return self


def resource(number: int) -> jsonapi.Resource[Note]:
    return jsonapi.Resource(type="notes", id=f"n{number}", attributes=Note(title=f"Note {number}"))


def plain(number: int) -> dict[str, object]:
    return {"type": "notes", "id": f"n{number}", "attributes": {"title": f"Note {number}"}}


def app_with(*offered: Keys) -> FastAPI:
    app = FastAPI()
    app.state.verifier = TokenVerifier(KeySourceFake(*offered), ISSUER)
    jsonapi.install(app, unavailable=[psycopg.OperationalError])

    @app.get("/notes")
    def notes(count: int) -> JSONResponse:
        return jsonapi.document(resource(number) for number in range(1, count + 1))

    @app.get("/notes/{number}")
    def note(number: int) -> JSONResponse:
        return jsonapi.document(resource(number))

    @app.post("/notes")
    def write(document: jsonapi.RequestDocument[Note]) -> JSONResponse:
        return jsonapi.document(
            jsonapi.Resource(type="notes", id="n1", attributes=document.data.attributes), 201
        )

    @app.post("/refresh")
    def refresh() -> JSONResponse:
        return jsonapi.document([])

    @app.get("/admin")
    def admin(_: Annotated[User, Depends(require_roles("admin"))]) -> JSONResponse:
        return jsonapi.document([])

    @app.get("/unchanged")
    def unchanged() -> JSONResponse:
        raise HTTPException(304, headers={"ETag": "n1"})

    @app.get("/span")
    def span(_: Annotated[Span, Query()]) -> JSONResponse:
        return jsonapi.document([])

    @app.get("/stored")
    def stored() -> JSONResponse:
        raise psycopg.OperationalError("connection to 10.0.0.1 refused")

    return app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app_with(KEYS)) as client:
        yield client


@pytest.mark.parametrize(
    ("path", "data"),
    [
        pytest.param("/notes/1", plain(1), id="one"),
        pytest.param("/notes?count=2", [plain(1), plain(2)], id="two in order"),
        pytest.param("/notes?count=0", [], id="none"),
    ],
)
def test_tc_003_021_given_notes_when_fetching_then_objects_of_json_api(
    client: TestClient, path: str, data: object
) -> None:
    # given
    service = client

    # when
    answer = service.get(path)

    # then
    assert answer.status_code == 200
    assert answer.headers["content-type"] == "application/vnd.api+json"
    assert answer.json() == {"data": data}


@pytest.mark.parametrize(
    ("method", "path", "content", "headers", "status", "code", "source"),
    [
        pytest.param("GET", "/admin", None, {}, 401, "invalid_token", None, id="no token"),
        pytest.param("GET", "/admin", None, SIGNED_IN, 403, "forbidden", None, id="role not allowed"),
        pytest.param("GET", "/nowhere", None, {}, 404, "not_found", None, id="unknown way"),
        pytest.param("DELETE", "/notes", None, {}, 405, "method_not_allowed", None, id="wrong method"),
        pytest.param("POST", "/notes", NO_TITLE, AS_JSON_API, 400, INVALID, TITLE, id="field missing"),
        pytest.param("GET", "/notes", None, {}, 400, INVALID, {"parameter": "count"}, id="parameter missing"),
        pytest.param("POST", "/notes", "{", AS_JSON_API, 400, INVALID, {"pointer": ""}, id="no JSON"),
        pytest.param("GET", "/span?first=2&last=1", None, {}, 400, INVALID, None, id="parameters do not fit"),
        pytest.param("GET", "/stored", None, {}, 503, "unavailable", None, id="database unreachable"),
    ],
)  # fmt: skip
def test_tc_003_022_given_a_failing_request_when_sending_then_error_of_json_api(
    client: TestClient,
    method: str,
    path: str,
    content: str | None,
    headers: dict[str, str],
    status: int,
    code: str,
    source: dict[str, str] | None,
) -> None:
    # given
    service = client

    # when
    answer = service.request(method, path, content=content, headers=headers)

    # then
    assert answer.status_code == status
    assert answer.headers["content-type"] == "application/vnd.api+json"
    (error,) = answer.json()["errors"]
    assert (error["status"], error["code"], error.get("source")) == (str(status), code, source)
    assert error["title"]
    assert "10.0.0.1" not in answer.text


def test_tc_003_022_given_an_unreachable_database_when_sending_then_the_reason_is_in_the_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    # given
    service = client

    # when
    answer = service.get("/stored")

    # then
    assert answer.status_code == 503
    (record,) = [record for record in caplog.records if record.name.startswith("python_service_kit")]
    assert record.levelno == logging.ERROR
    assert record.exc_info and isinstance(record.exc_info[1], psycopg.OperationalError)


def test_tc_003_022_given_a_status_without_content_when_sending_then_no_content(client: TestClient) -> None:
    # given
    service = client

    # when
    answer = service.get("/unchanged")

    # then
    assert (answer.status_code, answer.content, answer.headers["etag"]) == (304, b"", "n1")


def test_tc_003_022_given_no_known_keys_when_sending_a_token_then_503_of_json_api() -> None:
    # given
    service = TestClient(app_with())

    # when
    answer = service.get("/admin", headers=SIGNED_IN)

    # then
    assert answer.status_code == 503
    assert answer.headers["content-type"] == "application/vnd.api+json"
    assert answer.json()["errors"][0]["code"] == "unavailable"


@pytest.mark.parametrize(
    ("path", "json", "media_type", "status"),
    [
        pytest.param("/notes", NOTE, "application/vnd.api+json", 201, id="json api"),
        pytest.param("/notes", NOTE, "application/json", 415, id="json"),
        pytest.param("/notes", NOTE, "", 415, id="not named"),
        pytest.param("/refresh", None, None, 200, id="no content"),
    ],
)
def test_tc_003_023_given_a_media_type_when_sending_content_then_only_json_api(
    client: TestClient, path: str, json: object, media_type: str | None, status: int
) -> None:
    # given
    headers = {} if media_type is None else {"Content-Type": media_type}

    # when
    answer = client.post(path, json=json, headers=headers)

    # then
    assert answer.status_code == status
    assert answer.headers["content-type"] == "application/vnd.api+json"
