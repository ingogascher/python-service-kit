"""Token-Prüfung ohne FastAPI (036 S-002 bis S-004, 055 S-001, S-002, S-006 bis S-008)."""

from collections.abc import Callable

import jwt
import pytest

from python_service_kit.auth import InvalidToken, TokenVerifier, User
from python_service_kit.jwks import JwksSource
from tests.support import (
    ISSUER,
    SESSION_ID,
    USER_ID,
    USER_NAME,
    USER_ROLE,
    Keys,
    KeySourceFake,
    expired_since,
    raised,
    result_of,
    sign,
    valid_claims,
    verifier_for,
    with_value,
    without,
)


def none_algorithm_token(keys: Keys) -> str:
    return jwt.encode(valid_claims(), None, algorithm="none", headers={"kid": keys.kid})  # type: ignore[arg-type]


REJECTED_TOKENS: dict[str, Callable[[Keys], str]] = {
    "keins (leer)": lambda keys: "",
    "anderer Ed25519-Schlüssel": lambda keys: sign(Keys(), valid_claims()),
    "Aussteller other-issuer": lambda keys: sign(keys, with_value("iss", "other-issuer")),
    "ohne exp": lambda keys: sign(keys, without("exp")),
    "ohne iss": lambda keys: sign(keys, without("iss")),
    "ohne sub": lambda keys: sign(keys, without("sub")),
    "Algorithmus none": none_algorithm_token,
    "HS256 mit dem öffentlichen Schlüssel": lambda keys: jwt.encode(
        valid_claims(), keys.public_b64, algorithm="HS256", headers={"kid": keys.kid}
    ),
}

UNUSABLE_USERS: dict[str, Callable[[Keys], str]] = {
    "sub mit Großbuchstabe": lambda keys: sign(
        keys, with_value("sub", "11111111-2222-4333-8444-55555555555A")
    ),
    "sub ist ein Name": lambda keys: sign(keys, with_value("sub", "alice")),
    "sub ist die Null-UUID": lambda keys: sign(
        keys, with_value("sub", "00000000-0000-0000-0000-000000000000")
    ),
    "name fehlt": lambda keys: sign(keys, without("name")),
    "name leer": lambda keys: sign(keys, with_value("name", "")),
}


# 055 TC-002: nur im genannten Punkt anders als ein gültiges Token.
INCOMPLETE_TOKENS: dict[str, Callable[[Keys], str]] = {
    "ohne Schlüssel-ID": lambda keys: jwt.encode(valid_claims(), keys.private, algorithm="EdDSA"),
    "ohne sid": lambda keys: sign(keys, without("sid")),
    "ohne role": lambda keys: sign(keys, without("role")),
    "role superuser": lambda keys: sign(keys, with_value("role", "superuser")),
}

DEFAULT_JWKS_URL = "http://auth-service:8080/.well-known/jwks.json"
# 055 TC-006: Umgebung → Adresse der Schlüssel, Aussteller.
ENVIRONMENTS: dict[str, tuple[dict[str, str], str, str]] = {
    "fehlt": ({}, DEFAULT_JWKS_URL, "auth-service"),
    "leer": ({"AUTH_SERVICE_URL": "", "AUTH_TOKEN_ISSUER": ""}, DEFAULT_JWKS_URL, "auth-service"),
    "gesetzt": (
        {"AUTH_SERVICE_URL": "http://auth:9000", "AUTH_TOKEN_ISSUER": "shop"},
        "http://auth:9000/.well-known/jwks.json",
        "shop",
    ),
}


def test_tc_055_001_given_a_valid_token_when_verifying_then_the_user_with_role_and_session() -> None:
    """055 TC-001 (ersetzt 036 TC-001)."""
    # given
    keys = Keys()
    verifier = verifier_for(keys)
    token = sign(keys, valid_claims())

    # when
    user = verifier.verify(token)

    # then
    assert user == User(id=USER_ID, name=USER_NAME, role=USER_ROLE, session_id=SESSION_ID)


@pytest.mark.parametrize("token", INCOMPLETE_TOKENS)
def test_tc_055_002_given_no_key_id_session_or_known_role_when_verifying_then_invalid_token(
    token: str,
) -> None:
    # given
    keys = Keys()
    verifier = verifier_for(keys)
    raw = INCOMPLETE_TOKENS[token](keys)

    # when
    failure = raised(lambda: verifier.verify(raw))

    # then
    assert isinstance(failure, InvalidToken)


@pytest.mark.parametrize(("role", "accepted"), [("editor", True), ("user", False)])
def test_tc_055_003_given_an_own_role_set_when_verifying_then_only_its_roles_count(
    role: str, accepted: bool
) -> None:
    # given
    keys = Keys()
    verifier = TokenVerifier(KeySourceFake(keys), ISSUER, roles=("admin", "editor"))
    token = sign(keys, with_value("role", role))

    # when
    result = result_of(lambda: verifier.verify(token))

    # then
    if accepted:
        assert isinstance(result, User)
        assert result.role == role
    else:
        assert isinstance(result, InvalidToken)


@pytest.mark.parametrize("environment", ENVIRONMENTS)
def test_tc_055_006_given_the_environment_when_setting_up_then_key_address_and_issuer(
    environment: str,
) -> None:
    """055 TC-006 (ersetzt 036 TC-002)."""
    # given
    environ, jwks_url, issuer = ENVIRONMENTS[environment]

    # when
    verifier = TokenVerifier.from_env(environ)

    # then
    assert isinstance(verifier.source, JwksSource)
    assert verifier.source.url == jwks_url
    assert verifier.issuer == issuer


@pytest.mark.parametrize("token", REJECTED_TOKENS)
def test_tc_036_003_given_a_missing_forged_or_incomplete_token_when_verifying_then_invalid_token(
    token: str,
) -> None:
    # given
    keys = Keys()
    verifier = verifier_for(keys)
    raw = REJECTED_TOKENS[token](keys)

    # when
    failure = raised(lambda: verifier.verify(raw))

    # then
    assert isinstance(failure, InvalidToken)


@pytest.mark.parametrize("token", UNUSABLE_USERS)
def test_tc_036_004_given_an_unusable_id_or_name_when_verifying_then_invalid_token(token: str) -> None:
    # given
    keys = Keys()
    verifier = verifier_for(keys)
    raw = UNUSABLE_USERS[token](keys)

    # when
    failure = raised(lambda: verifier.verify(raw))

    # then
    assert isinstance(failure, InvalidToken)


def test_tc_036_005_given_a_token_expired_10_seconds_ago_when_verifying_then_it_still_counts() -> None:
    # given
    keys = Keys()
    verifier = verifier_for(keys)
    token = sign(keys, expired_since(10))

    # when
    user = verifier.verify(token)

    # then
    assert (user.id, user.name) == (USER_ID, USER_NAME)


def test_tc_036_006_given_a_token_expired_60_seconds_ago_when_verifying_then_invalid_token() -> None:
    # given
    keys = Keys()
    verifier = verifier_for(keys)
    token = sign(keys, expired_since(60))

    # when
    failure = raised(lambda: verifier.verify(token))

    # then
    assert isinstance(failure, InvalidToken)
