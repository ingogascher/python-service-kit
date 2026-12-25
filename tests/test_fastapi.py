"""FastAPI-Abhängigkeiten der Token-Prüfung (036 S-008, 055 S-009, S-010)."""

from collections.abc import Callable
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from python_service_kit.auth import TokenVerifier, User
from python_service_kit.fastapi import current_user, require_roles
from tests.support import (
    ISSUER,
    USER_ID,
    USER_NAME,
    USER_ROLE,
    Keys,
    KeySourceFake,
    sign,
    valid_claims,
    with_value,
)

ME = "/me"
STAFF = "/staff"
COOKIE = "access_token"
OTHER_USER_ID = "99999999-2222-4333-8444-555555555555"
K1 = Keys()
STANDARD_USER = {"id": USER_ID, "name": USER_NAME, "role": USER_ROLE}


def client_for(keys_known: bool) -> TestClient:
    """Eine App mit der Token-Prüfung im Zustand der App; jeder Weg nennt den Benutzer."""
    app = FastAPI()
    app.state.verifier = TokenVerifier(KeySourceFake(K1) if keys_known else KeySourceFake(), ISSUER)

    @app.get(ME)
    def me(user: Annotated[User, Depends(current_user)]) -> dict[str, str]:
        return {"id": user.id, "name": user.name, "role": user.role}

    @app.get(STAFF)
    def staff(user: Annotated[User, Depends(require_roles("admin", "user"))]) -> dict[str, str]:
        return {"id": user.id, "name": user.name, "role": user.role}

    return TestClient(app, raise_server_exceptions=False)


def valid_token() -> str:
    return sign(K1, valid_claims())


def bearer(token: str) -> str:
    return f"Bearer {token}"


type Text = Callable[[], str] | None

# 055 TC-007: Authorization, Cookie, Schlüssel bekannt, Antwort.
REQUESTS: dict[str, tuple[Text, Text, bool, int]] = {
    "Bearer gültig": (lambda: bearer(valid_token()), None, True, 200),
    "Bearer gültig, Cookie eines anderen": (
        lambda: bearer(valid_token()),
        lambda: sign(K1, with_value("sub", OTHER_USER_ID)),
        True,
        200,
    ),
    "nur Cookie": (None, valid_token, True, 401),
    "Basic": (lambda: "Basic YWxpY2U6cGFzcw==", None, True, 401),
    "nichts": (None, None, True, 401),
    "fremder Schlüssel": (lambda: bearer(sign(Keys(), valid_claims())), None, True, 401),
    "kein Schlüssel bekannt": (lambda: bearer(valid_token()), None, False, 503),
}

# 055 TC-008: Rolle des Tokens (None: kein Token), Schlüssel bekannt, Antwort.
ROLES: dict[str, tuple[str | None, bool, int]] = {
    "user": ("user", True, 200),
    "guest": ("guest", True, 403),
    "kein Token": (None, True, 401),
    "kein Schlüssel bekannt": ("user", False, 503),
}


@pytest.mark.parametrize("request_of", REQUESTS)
def test_tc_055_007_given_a_request_when_calling_the_route_then_only_the_bearer_token_counts(
    request_of: str,
) -> None:
    """055 TC-007 (ersetzt 036 TC-007, 036 TC-008)."""
    # given
    authorization, cookie, keys_known, status = REQUESTS[request_of]
    client = client_for(keys_known)
    if cookie is not None:
        client.cookies.set(COOKIE, cookie())
    headers = {"Authorization": authorization()} if authorization is not None else {}

    # when
    response = client.get(ME, headers=headers)

    # then
    assert response.status_code == status
    if status == 200:
        assert response.json() == STANDARD_USER


@pytest.mark.parametrize("role_case", ROLES)
def test_tc_055_008_given_a_route_for_roles_when_calling_it_then_only_these_roles_get_through(
    role_case: str,
) -> None:
    # given
    role, keys_known, status = ROLES[role_case]
    client = client_for(keys_known)
    headers = {"Authorization": bearer(sign(K1, with_value("role", role)))} if role is not None else {}

    # when
    response = client.get(STAFF, headers=headers)

    # then
    assert response.status_code == status
    if status == 200:
        assert response.json() == STANDARD_USER
