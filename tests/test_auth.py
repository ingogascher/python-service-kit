"""Token-Prüfung ohne FastAPI (036 S-001 bis S-004)."""

import base64
from collections.abc import Callable

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from python_service_kit.auth import InvalidToken, TokenVerifier
from tests.support import (
    ISSUER,
    USER_ID,
    USER_NAME,
    Keys,
    expired_since,
    raised,
    sign,
    valid_claims,
    verifier_for,
    with_value,
    without,
)


def ec_p256_public_key_b64() -> str:
    der = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    return base64.b64encode(der).decode()


UNUSABLE_KEYS: dict[str, Callable[[], str]] = {
    "kein Base64": lambda: "%%% kein base64 %%%",
    "Base64, aber kein DER": lambda: base64.b64encode(b"kein DER").decode(),
    "EC P-256 statt Ed25519": ec_p256_public_key_b64,
}


def none_algorithm_token(keys: Keys) -> str:
    del keys
    return jwt.encode(valid_claims(), None, algorithm="none")  # type: ignore[arg-type]


REJECTED_TOKENS: dict[str, Callable[[Keys], str]] = {
    "keins (leer)": lambda keys: "",
    "anderer Ed25519-Schlüssel": lambda keys: sign(Keys(), valid_claims()),
    "Aussteller other-issuer": lambda keys: sign(keys, with_value("iss", "other-issuer")),
    "ohne exp": lambda keys: sign(keys, without("exp")),
    "ohne iss": lambda keys: sign(keys, without("iss")),
    "ohne sub": lambda keys: sign(keys, without("sub")),
    "Algorithmus none": none_algorithm_token,
    "HS256 mit dem öffentlichen Schlüssel": lambda keys: jwt.encode(
        valid_claims(), keys.public_b64, algorithm="HS256"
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


def test_tc_036_001_given_a_valid_token_when_verifying_then_the_user_comes_from_sub_and_name() -> None:
    # given
    keys = Keys()
    verifier = verifier_for(keys)
    token = sign(keys, valid_claims())

    # when
    user = verifier.verify(token)

    # then
    assert (user.id, user.name) == (USER_ID, USER_NAME)


@pytest.mark.parametrize("key", UNUSABLE_KEYS)
def test_tc_036_002_given_an_unusable_key_when_setting_up_then_it_fails(key: str) -> None:
    # given
    public_key_b64 = UNUSABLE_KEYS[key]()

    # when
    failure = raised(lambda: TokenVerifier(public_key_b64, ISSUER))

    # then
    assert isinstance(failure, ValueError)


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
