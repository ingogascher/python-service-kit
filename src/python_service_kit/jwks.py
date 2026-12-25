"""Die öffentlichen Schlüssel des Auth-Service: woher die Token-Prüfung sie holt (Vorhaben 055)."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

FETCH_TIMEOUT_SECONDS = 5.0


class KeySource(Protocol):
    """Liefert die öffentlichen Schlüssel nach Schlüssel-ID."""

    def fetch(self) -> Mapping[str, Ed25519PublicKey]:
        """Die Schlüssel von jetzt, mindestens einer; sonst KeyFetchError."""
        ...


class KeyFetchError(Exception):
    """Das Holen der Schlüssel ist gescheitert."""


@dataclass(frozen=True)
class JwksSource:
    """Holt die Schlüssel als JSON Web Key Set (RFC 7517, Ed25519 nach RFC 8037) von einer Adresse."""

    url: str
    timeout_seconds: float = FETCH_TIMEOUT_SECONDS

    def fetch(self) -> Mapping[str, Ed25519PublicKey]:
        """Die Ed25519-Schlüssel der Adresse nach Schlüssel-ID, sonst KeyFetchError."""
        raise NotImplementedError
