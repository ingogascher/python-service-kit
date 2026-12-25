"""Token-Prüfung: wer fragt — der Benutzer, den das geprüfte Token des Auth-Service nennt (Vorhaben 036).

Übernommen ohne Änderung des Verhaltens aus my-entertainment `user-data-service` (`src/shared/auth.py`). Ohne
FastAPI: die Abhängigkeit für FastAPI liegt in `python_service_kit.fastapi` (Zusatz `[fastapi]`).
"""

import re
import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Self

import jwt

from python_service_kit.jwks import KeySource

ALGORITHM = "EdDSA"
# Ein Token, das das Gateway angenommen hat, darf auf dem Weg hierher ablaufen; erneuern kann nur das Gateway.
EXPIRY_LEEWAY_SECONDS = 30
DEFAULT_ROLES = ("admin", "user", "guest")
NIL_ID = "00000000-0000-0000-0000-000000000000"
CANONICAL_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def is_canonical_id(value: str) -> bool:
    """Kleinbuchstaben-UUID 8-4-4-4-12, nicht die Null-UUID."""
    return value != NIL_ID and CANONICAL_ID.fullmatch(value) is not None


class InvalidToken(Exception):
    """Das Token fehlt, ist gefälscht, abgelaufen oder nicht im aktuellen Format."""


class KeysUnavailable(Exception):
    """Kein Schlüssel des Auth-Service ist bekannt: das Token ist nicht prüfbar, nicht abgelehnt."""


@dataclass(frozen=True)
class User:
    """Die stabile Kennung, an der andere Daten hängen, Name zur Anzeige, Rolle und Sitzung."""

    id: str
    name: str
    role: str = ""
    session_id: str = ""


class TokenVerifier:
    """Prüft ein Token des Auth-Service mit den Schlüsseln der Quelle, dem Aussteller und dem Rollensatz."""

    def __init__(
        self,
        source: KeySource,
        issuer: str,
        roles: Collection[str] = DEFAULT_ROLES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Holt noch keinen Schlüssel; `clock` zählt Sekunden für die Fristen des Holens."""
        self._own_settings = roles != DEFAULT_ROLES or clock is not time.monotonic
        self.source = source
        self.issuer = issuer

    @classmethod
    def from_env(cls, environ: Mapping[str, str], roles: Collection[str] = DEFAULT_ROLES) -> Self:
        """Die Token-Prüfung aus AUTH_SERVICE_URL und AUTH_TOKEN_ISSUER, ohne Aufruf des Auth-Service."""
        raise NotImplementedError

    def verify(self, token: str | None) -> User:
        """Der Benutzer des Tokens, sonst InvalidToken."""
        if not token:
            raise InvalidToken("no token")
        if self._own_settings:
            raise NotImplementedError
        try:
            claims = jwt.decode(
                token,
                next(iter(self.source.fetch().values())),
                algorithms=[ALGORITHM],
                issuer=self.issuer,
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
