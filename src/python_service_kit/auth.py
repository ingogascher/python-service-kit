"""Token-Prüfung: wer fragt — der Benutzer, den das geprüfte Token des Auth-Service nennt (Vorhaben 036).

Ohne FastAPI: die Abhängigkeit für FastAPI liegt in `python_service_kit.fastapi` (Zusatz `[fastapi]`).
"""

from dataclasses import dataclass

ALGORITHM = "EdDSA"
# Ein Token, das das Gateway angenommen hat, darf auf dem Weg hierher ablaufen; erneuern kann nur das Gateway.
EXPIRY_LEEWAY_SECONDS = 30
TOKEN_COOKIE = "auth_token"  # noqa: S105 — der Name des Cookies, kein Geheimnis


def is_canonical_id(value: str) -> bool:
    """Kleinbuchstaben-UUID 8-4-4-4-12, nicht die Null-UUID."""
    raise NotImplementedError


class InvalidToken(Exception):
    """Das Token fehlt, ist gefälscht, abgelaufen oder nicht im aktuellen Format."""


@dataclass(frozen=True)
class User:
    """Die stabile Kennung, an der andere Daten hängen, und der Name zur Anzeige."""

    id: str
    name: str


class TokenVerifier:
    """Prüft ein Token mit dem öffentlichen Schlüssel des Auth-Service."""

    def __init__(self, public_key_b64: str, issuer: str) -> None:
        self._public_key_b64 = public_key_b64
        self._issuer = issuer

    def verify(self, token: str | None) -> User:
        """Der Benutzer des Tokens, sonst InvalidToken."""
        raise NotImplementedError
