"""Die öffentlichen Schlüssel des Auth-Service: woher die Token-Prüfung sie holt (Vorhaben 055)."""

import json
import urllib.request
from collections.abc import Mapping
from http.client import HTTPException
from typing import Protocol

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from jwt.algorithms import OKPAlgorithm

FETCH_TIMEOUT_SECONDS = 5.0
# Mehr liest die Quelle nicht; eine Schlüsselliste ist viel kleiner.
MAX_JWKS_BYTES = 64 * 1024


class KeyFetchError(Exception):
    """Das Holen der Schlüssel ist gescheitert."""


class KeySource(Protocol):
    """Liefert die öffentlichen Schlüssel nach Schlüssel-ID."""

    def fetch(self) -> Mapping[str, Ed25519PublicKey]:
        """Die Schlüssel von jetzt, mindestens einer; sonst KeyFetchError."""
        ...


class JwksSource:
    """Holt die Schlüssel als JSON Web Key Set (RFC 7517, Ed25519 nach RFC 8037) von einer Adresse."""

    def __init__(self, url: str, timeout_seconds: float = FETCH_TIMEOUT_SECONDS) -> None:
        self.url = url
        self.timeout_seconds = timeout_seconds

    def fetch(self) -> Mapping[str, Ed25519PublicKey]:
        """Die Ed25519-Schlüssel der Adresse nach Schlüssel-ID, sonst KeyFetchError."""
        try:
            # Die Adresse kommt aus der Einstellung des Service, nie aus einer Anfrage.
            with urllib.request.urlopen(self.url, timeout=self.timeout_seconds) as response:  # noqa: S310
                key_set = json.loads(response.read(MAX_JWKS_BYTES))
        except (OSError, HTTPException, ValueError) as error:
            raise KeyFetchError(f"{self.url}: {error}") from error
        keys = _signing_keys(key_set)
        if not keys:
            raise KeyFetchError(f"{self.url}: no usable Ed25519 key")
        return keys


def _signing_keys(key_set: object) -> dict[str, Ed25519PublicKey]:
    """Die brauchbaren Schlüssel der Liste; andere Arten und fehlerhafte Einträge zählen nicht."""
    entries = key_set.get("keys") if isinstance(key_set, dict) else None
    if not isinstance(entries, list):
        return {}
    return {
        entry["kid"]: key
        for entry in entries
        if isinstance(entry, dict) and (key := _signing_key(entry)) is not None
    }


def _signing_key(entry: dict[str, object]) -> Ed25519PublicKey | None:
    kid = entry.get("kid")
    if not isinstance(kid, str) or not kid or entry.get("use", "sig") != "sig":
        return None
    try:
        key = OKPAlgorithm.from_jwk(entry)
    except jwt.InvalidKeyError, TypeError, ValueError:
        return None
    return key if isinstance(key, Ed25519PublicKey) else None
