"""Token-Prüfung: wer fragt — der Benutzer, den das geprüfte Token des Auth-Service nennt (Vorhaben 036).

Übernommen ohne Änderung des Verhaltens aus my-entertainment `user-data-service` (`src/shared/auth.py`). Ohne
FastAPI: die Abhängigkeit für FastAPI liegt in `python_service_kit.fastapi` (Zusatz `[fastapi]`).
"""

import base64
import re
from dataclasses import dataclass

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_der_public_key

ALGORITHM = "EdDSA"
# Ein Token, das das Gateway angenommen hat, darf auf dem Weg hierher ablaufen; erneuern kann nur das Gateway.
EXPIRY_LEEWAY_SECONDS = 30
TOKEN_COOKIE = "auth_token"  # noqa: S105 — der Name des Cookies, kein Geheimnis
NIL_ID = "00000000-0000-0000-0000-000000000000"
CANONICAL_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def is_canonical_id(value: str) -> bool:
    """Kleinbuchstaben-UUID 8-4-4-4-12, nicht die Null-UUID."""
    return value != NIL_ID and CANONICAL_ID.fullmatch(value) is not None


class InvalidToken(Exception):
    """Das Token fehlt, ist gefälscht, abgelaufen oder nicht im aktuellen Format."""


@dataclass(frozen=True)
class User:
    """Die stabile Kennung, an der andere Daten hängen, und der Name zur Anzeige."""

    id: str
    name: str


class TokenVerifier:
    """Prüft ein Token mit dem öffentlichen Schlüssel des Auth-Service (Base64, DER) und dem Aussteller."""

    def __init__(self, public_key_b64: str, issuer: str) -> None:
        """Wirft ValueError, wenn der Schlüssel kein Base64, kein DER oder kein Ed25519-Schlüssel ist."""
        key = load_der_public_key(base64.b64decode(public_key_b64))
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("the public key is not an Ed25519 key")
        self._key = key
        self._issuer = issuer

    def verify(self, token: str | None) -> User:
        """Der Benutzer des Tokens, sonst InvalidToken."""
        if not token:
            raise InvalidToken("no token")
        try:
            claims = jwt.decode(
                token,
                self._key,
                algorithms=[ALGORITHM],
                issuer=self._issuer,
                leeway=EXPIRY_LEEWAY_SECONDS,
                options={"require": ["exp", "iss", "sub"]},
            )
        except jwt.PyJWTError as error:
            raise InvalidToken(str(error)) from error
        return self._user_of(claims)

    @staticmethod
    def _user_of(claims: dict[str, object]) -> User:
        user_id, name = claims.get("sub"), claims.get("name")
        if not isinstance(user_id, str) or not is_canonical_id(user_id):
            raise InvalidToken("sub is not a canonical user id")
        if not isinstance(name, str) or not name:
            raise InvalidToken("name missing")
        return User(id=user_id, name=name)
