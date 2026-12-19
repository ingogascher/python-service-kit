"""Standard-Testdaten der Token-Prüfung (036): ein Schlüsselpaar wie beim Auth-Service, Claims, Signieren."""

import base64
import time
from collections.abc import Callable
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from python_service_kit.auth import TokenVerifier

ISSUER = "test-issuer"
USER_ID = "11111111-2222-4333-8444-555555555555"
USER_NAME = "alice"
COOKIE = "auth_token"
ONE_HOUR = 3600


class Keys:
    """Ein Ed25519-Paar, wie es der Auth-Service hat; der öffentliche Schlüssel als Base64 (DER)."""

    def __init__(self) -> None:
        self.private = Ed25519PrivateKey.generate()
        der = self.private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.public_b64 = base64.b64encode(der).decode()


def valid_claims() -> dict[str, Any]:
    """Die Claims eines aktuellen, gültigen Tokens."""
    return {
        "sub": USER_ID,
        "name": USER_NAME,
        "role": "user",
        "iss": ISSUER,
        "exp": int(time.time()) + ONE_HOUR,
    }


def with_value(claim: str, value: object) -> dict[str, Any]:
    """Gültige Claims, ein Claim mit diesem Wert."""
    return valid_claims() | {claim: value}


def without(claim: str) -> dict[str, Any]:
    """Gültige Claims ohne diesen Claim."""
    claims = valid_claims()
    del claims[claim]
    return claims


def expired_since(seconds: int) -> dict[str, Any]:
    """Gültige Claims, abgelaufen vor so vielen Sekunden."""
    return with_value("exp", int(time.time()) - seconds)


def sign(keys: Keys, claims: dict[str, Any]) -> str:
    """Genau diese Claims signieren."""
    return jwt.encode(claims, keys.private, algorithm="EdDSA")


def verifier_for(keys: Keys) -> TokenVerifier:
    """Die Token-Prüfung mit dem öffentlichen Schlüssel dieses Paars und dem Standard-Aussteller."""
    return TokenVerifier(keys.public_b64, ISSUER)


def raised(action: Callable[[], object]) -> Exception | None:
    """Der Fehler, den die Aktion wirft, oder None — damit die Erwartung im then-Block steht."""
    try:
        action()
    except Exception as error:  # noqa: BLE001 — jeder Fehler ist das Ergebnis, das der Test prüft
        return error
    return None
