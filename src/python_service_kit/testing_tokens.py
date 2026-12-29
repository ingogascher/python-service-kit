"""Hilfe für die Tests eines Service: gültige Tokens für Testpersonen, ohne den Auth-Service."""

import time
from collections.abc import Mapping
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel

from python_service_kit.auth import ALGORITHM, DEFAULT_TOKEN_ISSUER, TokenVerifier

_KEY_ID = "test"
_LIFETIME_SECONDS = 3600


class Person(BaseModel, frozen=True):
    """Eine Testperson."""

    id: UUID
    name: str
    role: str


class TokenIssuer:
    """Steht im Test für den Auth-Service: signiert Tokens wie er, mit einem eigenen Schlüssel."""

    def __init__(self) -> None:
        self._key = Ed25519PrivateKey.generate()

    def token(self, person: Person) -> str:
        """Ein gültiges Token dieser Person, eine Stunde lang."""
        claims = {
            "sub": str(person.id),
            "name": person.name,
            "role": person.role,
            "sid": "login",
            "iss": DEFAULT_TOKEN_ISSUER,
            "exp": int(time.time()) + _LIFETIME_SECONDS,
        }
        return jwt.encode(claims, self._key, algorithm=ALGORITHM, headers={"kid": _KEY_ID})

    def verifier(self) -> TokenVerifier:
        """Die Token-Prüfung, die nur die Tokens dieses Ausstellers annimmt."""
        return TokenVerifier(self, DEFAULT_TOKEN_ISSUER)

    def fetch(self) -> Mapping[str, Ed25519PublicKey]:
        """Der öffentliche Schlüssel, als Quelle für eine `TokenVerifier`."""
        return {_KEY_ID: self._key.public_key()}
