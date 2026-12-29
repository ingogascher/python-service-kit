"""Die Hilfen für die Tests eines Service (051)."""

import logging
from contextlib import closing
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from python_service_kit.auth import InvalidToken, User
from python_service_kit.database import UNAVAILABLE, open_database
from python_service_kit.pytest_databases import only_postgres
from python_service_kit.testing import database_away
from python_service_kit.testing_errors import logged_errors, logging_errors
from python_service_kit.testing_tokens import Person, TokenIssuer
from tests.support import USER_ID, USER_NAME, USER_ROLE, raised
from tests.test_database import ask

ALICE = Person(id=UUID(USER_ID), name=USER_NAME, role=USER_ROLE)


@only_postgres
def test_database_away_given_an_open_connection_when_away_then_no_answer_until_the_end(url: str) -> None:
    # given
    with closing(open_database(url)) as connected, connected.transaction() as session:
        session.execute(select(1))

        # when
        with database_away(url):
            ended = raised(lambda: session.execute(select(1)))
            with closing(open_database(url)) as newcomer:
                refused = raised(lambda: ask(newcomer))
        session.rollback()
        afterwards = raised(lambda: ask(connected))

    # then
    assert isinstance(ended, UNAVAILABLE)
    assert isinstance(refused, UNAVAILABLE)
    assert afterwards is None


def test_logging_errors_given_a_failing_app_when_asking_then_only_its_error_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # given
    unexpected = RuntimeError("unexpected")
    app = FastAPI()

    @app.get("/works")
    def works() -> None:
        logging.getLogger("notes").error("no exception")

    @app.get("/fails")
    def fails() -> None:
        raise unexpected

    client = TestClient(logging_errors(app), raise_server_exceptions=False)

    # when
    statuses = [client.get(path).status_code for path in ("/works", "/fails")]

    # then
    assert statuses == [200, 500]
    assert logged_errors(caplog.records) == [unexpected]


def test_token_issuer_given_a_person_when_verifying_then_only_the_token_of_this_issuer() -> None:
    # given
    issuer, stranger = TokenIssuer(), TokenIssuer()

    # when
    user = issuer.verifier().verify(issuer.token(ALICE))
    foreign = raised(lambda: issuer.verifier().verify(stranger.token(ALICE)))

    # then
    assert user == User(id=USER_ID, name=USER_NAME, role=USER_ROLE, session_id="login")
    assert isinstance(foreign, InvalidToken)
