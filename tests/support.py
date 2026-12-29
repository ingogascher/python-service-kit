"""Standard-Testdaten der Token-Prüfung (036, 055): Schlüsselpaare, Claims, Signieren, Auth-Service-Ersatz."""

import base64
import json
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from python_service_kit.auth import TokenVerifier
from python_service_kit.jwks import KeyFetchError

ISSUER = "test-issuer"
USER_ID = "11111111-2222-4333-8444-555555555555"
USER_NAME = "alice"
USER_ROLE = "user"
SESSION_ID = "66666666-7777-4888-8999-000000000000"
ONE_HOUR = 3600
JWKS_PATH = "/.well-known/jwks.json"


class Keys:
    """Ein Ed25519-Paar mit Schlüssel-ID, wie es der Auth-Service hat; öffentlich auch als Base64 (DER)."""

    def __init__(self, kid: str = "k1") -> None:
        self.kid = kid
        self.private = Ed25519PrivateKey.generate()
        self.public = self.private.public_key()
        der = self.public.public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        self.public_b64 = base64.b64encode(der).decode()


class KeySourceFake:
    """Ersatz des Auth-Service: bietet diese Schlüssel an (keine: nicht erreichbar) und zählt Abrufe."""

    def __init__(self, *offered: Keys) -> None:
        self.offered = offered
        self.fetches = 0

    def fetch(self) -> Mapping[str, Ed25519PublicKey]:
        self.fetches += 1
        if not self.offered:
            raise KeyFetchError("unreachable")
        return {keys.kid: keys.public for keys in self.offered}


def valid_claims() -> dict[str, Any]:
    """Die Claims eines aktuellen, gültigen Tokens."""
    return {
        "sub": USER_ID,
        "name": USER_NAME,
        "role": USER_ROLE,
        "sid": SESSION_ID,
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
    """Genau diese Claims signieren, mit der Schlüssel-ID dieses Paars."""
    return jwt.encode(claims, keys.private, algorithm="EdDSA", headers={"kid": keys.kid})


def verifier_for(keys: Keys) -> TokenVerifier:
    """Die Token-Prüfung mit dem öffentlichen Schlüssel dieses Paars und dem Standard-Aussteller."""
    return TokenVerifier(KeySourceFake(keys), ISSUER)


def jwks_of(keys: Keys) -> str:
    """Die Schlüsselliste mit diesem Paar, wie der Auth-Service sie anbietet."""
    x = base64.urlsafe_b64encode(keys.public.public_bytes_raw()).decode().rstrip("=")
    entry = {"kty": "OKP", "crv": "Ed25519", "x": x, "kid": keys.kid, "alg": "EdDSA", "use": "sig"}
    return json.dumps({"keys": [entry]})


@contextmanager
def auth_service_answering(status: int, body: str) -> Iterator[str]:
    """Ein lokaler HTTP-Ersatz des Auth-Service: die Adresse seiner Schlüssel, jede Antwort ist diese."""

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 — Name vorgegeben von http.server
            self.send_response(status if self.path == JWKS_PATH else 404)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, format: str, *args: object) -> None:
            """Kein Zugriffslog im Testlauf."""

    with serving(Answer) as address:
        yield f"{address}{JWKS_PATH}"


@contextmanager
def serving(handler: type[BaseHTTPRequestHandler]) -> Iterator[str]:
    """Die Adresse eines lokalen HTTP-Ersatzes."""
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()


def result_of[T](action: Callable[[], T]) -> T | Exception:
    """Was die Aktion liefert, oder der Fehler, den sie wirft — damit die Erwartung im then-Block steht."""
    try:
        return action()
    except Exception as error:  # noqa: BLE001 — jeder Fehler ist das Ergebnis, das der Test prüft
        return error


def raised(action: Callable[[], object]) -> Exception | None:
    """Nur der Fehler, den die Aktion wirft, sonst None."""
    result = result_of(action)
    return result if isinstance(result, Exception) else None
