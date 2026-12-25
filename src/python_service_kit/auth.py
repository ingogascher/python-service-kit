"""Token-Prüfung: wer fragt — der Benutzer, den das geprüfte Token des Auth-Service nennt (Vorhaben 036, 055).

Dieselben Regeln wie der Go-Baustein `tokencheck` aus go-service-kit, außer dem Spielraum beim Ablauf; dazu
überspringt das Holen einen fehlerhaften Eintrag der Schlüsselliste, statt sie ganz zu verwerfen. Ohne
FastAPI: die Abhängigkeiten für FastAPI liegen in `python_service_kit.fastapi` (Zusatz `[fastapi]`).
"""

import logging
import re
import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from threading import Lock
from typing import Self

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from python_service_kit.jwks import JwksSource, KeyFetchError, KeySource

logger = logging.getLogger(__name__)

ALGORITHM = "EdDSA"
# Ein Token, das das Gateway angenommen hat, darf auf dem Weg hierher ablaufen; erneuern kann nur das Gateway.
EXPIRY_LEEWAY_SECONDS = 30
DEFAULT_ROLES = ("admin", "user", "guest")
DEFAULT_AUTH_SERVICE_URL = "http://auth-service:8080"
DEFAULT_TOKEN_ISSUER = "auth-service"  # noqa: S105 — der Name des Ausstellers, kein Geheimnis
JWKS_PATH = "/.well-known/jwks.json"
# Wann nach einem Versuch wieder geholt wird: spätestens, bei unbekannter Schlüssel-ID, ohne jeden Schlüssel.
REFRESH_SECONDS = 5 * 60
UNKNOWN_KEY_SECONDS = 60
NO_KEYS_SECONDS = 1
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
    role: str
    session_id: str


class _KeyCache:
    """Die bekannten Schlüssel der Quelle und wann wieder geholt wird.

    Threads teilen sich einen Cache (FastAPI prüft im Thread-Pool): Die Sperre gilt auch beim Holen, so
    holt immer nur einer, und die übrigen nehmen sein Ergebnis.
    """

    def __init__(self, source: KeySource, clock: Callable[[], float]) -> None:
        self._source = source
        self._clock = clock
        self._lock = Lock()
        self._keys: Mapping[str, Ed25519PublicKey] = {}
        self._last_attempt: float | None = None

    def key(self, key_id: str) -> Ed25519PublicKey:
        """Der Schlüssel dieser ID; InvalidToken bei unbekannter ID, KeysUnavailable ohne jeden Schlüssel."""
        with self._lock:
            self._fetch_if_older_than(REFRESH_SECONDS if self._keys else NO_KEYS_SECONDS)
            if not self._keys:
                raise KeysUnavailable("no public key of the auth service known")
            if key_id not in self._keys:
                self._fetch_if_older_than(UNKNOWN_KEY_SECONDS)
            if key_id not in self._keys:
                raise InvalidToken("unknown key id")
            return self._keys[key_id]

    def _fetch_if_older_than(self, seconds: float) -> None:
        """Holt neu, wenn der letzte Versuch so lange her ist; scheitert es, bleiben die alten Schlüssel."""
        if self._last_attempt is not None and self._clock() - self._last_attempt < seconds:
            return
        self._last_attempt = self._clock()
        try:
            self._keys = self._source.fetch()
        except KeyFetchError as error:
            # Die Frist zählt ab dem Scheitern: Wer derweil an der Sperre wartete, holt nicht noch einmal.
            self._last_attempt = self._clock()
            logger.warning("public keys of the auth service not fetched: %s", error)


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
        self.source = source
        self.issuer = issuer
        self.roles = frozenset(roles)
        self._keys = _KeyCache(source, clock)

    @classmethod
    def from_env(cls, environ: Mapping[str, str], roles: Collection[str] = DEFAULT_ROLES) -> Self:
        """Die Token-Prüfung aus AUTH_SERVICE_URL und AUTH_TOKEN_ISSUER, ohne Aufruf des Auth-Service."""
        auth_service_url = environ.get("AUTH_SERVICE_URL") or DEFAULT_AUTH_SERVICE_URL
        issuer = environ.get("AUTH_TOKEN_ISSUER") or DEFAULT_TOKEN_ISSUER
        return cls(JwksSource(auth_service_url + JWKS_PATH), issuer, roles)

    def verify(self, token: str | None) -> User:
        """Der Benutzer des Tokens, sonst InvalidToken; KeysUnavailable, wenn kein Schlüssel bekannt ist."""
        if not token:
            raise InvalidToken("no token")
        try:
            key_id = jwt.get_unverified_header(token).get("kid")
            if not key_id:
                raise InvalidToken("no key id")
            claims = jwt.decode(
                token,
                self._keys.key(key_id),
                algorithms=[ALGORITHM],
                issuer=self.issuer,
                leeway=EXPIRY_LEEWAY_SECONDS,
                options={"require": ["exp", "iss", "sub"]},
            )
        except jwt.PyJWTError as error:
            raise InvalidToken(str(error)) from error
        return self._user_of(claims)

    def _user_of(self, claims: dict[str, object]) -> User:
        user_id = _text(claims, "sub")
        if not is_canonical_id(user_id):
            raise InvalidToken("sub is not a canonical user id")
        role = _text(claims, "role")
        if role not in self.roles:
            raise InvalidToken("role is not in the role set")
        return User(id=user_id, name=_text(claims, "name"), role=role, session_id=_text(claims, "sid"))


def _text(claims: dict[str, object], claim: str) -> str:
    """Die Angabe als nicht leerer Text, sonst InvalidToken."""
    value = claims.get(claim)
    if not isinstance(value, str) or not value:
        raise InvalidToken(f"{claim} missing")
    return value
