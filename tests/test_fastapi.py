"""FastAPI-Abhängigkeit der Token-Prüfung (036 S-005, S-008)."""

from collections.abc import Callable
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from python_service_kit.auth import User
from python_service_kit.fastapi import current_user
from tests.support import COOKIE, USER_ID, USER_NAME, Keys, sign, valid_claims, verifier_for

ME = "/me"


def client_for(keys: Keys) -> TestClient:
    """Eine App mit der Token-Prüfung im Zustand der App und einem Weg, der den Benutzer nennt."""
    app = FastAPI()
    app.state.verifier = verifier_for(keys)

    @app.get(ME)
    def me(user: Annotated[User, Depends(current_user)]) -> dict[str, str]:
        return {"id": user.id, "name": user.name}

    return TestClient(app, raise_server_exceptions=False)


COOKIES: dict[str, Callable[[Keys], str | None]] = {
    "kein Cookie": lambda keys: None,
    "anderer Schlüssel": lambda keys: sign(Keys(), valid_claims()),
}


def test_tc_036_007_given_a_valid_token_cookie_when_calling_the_route_then_200_with_id_and_name() -> None:
    # given
    keys = Keys()
    client = client_for(keys)
    client.cookies.set(COOKIE, sign(keys, valid_claims()))

    # when
    response = client.get(ME)

    # then
    assert response.status_code == 200
    assert response.json() == {"id": USER_ID, "name": USER_NAME}


@pytest.mark.parametrize("cookie", COOKIES)
def test_tc_036_008_given_no_valid_token_cookie_when_calling_the_route_then_401(cookie: str) -> None:
    # given
    keys = Keys()
    client = client_for(keys)
    token = COOKIES[cookie](keys)
    if token is not None:
        client.cookies.set(COOKIE, token)

    # when
    response = client.get(ME)

    # then
    assert response.status_code == 401
