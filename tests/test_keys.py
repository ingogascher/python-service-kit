"""Schlüssel des Auth-Service holen (055 S-001, S-003 bis S-005)."""

import socket
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

import pytest
from pydantic import BaseModel

from python_service_kit.auth import InvalidToken, KeysUnavailable, TokenVerifier, User
from python_service_kit.jwks import JwksSource
from tests.support import (
    ISSUER,
    JWKS_PATH,
    Keys,
    KeySourceFake,
    auth_service_answering,
    jwks_of,
    raised,
    result_of,
    sign,
    valid_claims,
)

K1 = Keys("k1")
K2 = Keys("k2")
UNREACHABLE: tuple[Keys, ...] = ()
NOW = 100_000.0
SHORT_TIMEOUT_SECONDS = 0.2


class Clock:
    """Eine einstellbare Uhr in Sekunden."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> float:
        return self.now


class Refetch(BaseModel, frozen=True, arbitrary_types_allowed=True):
    """Eine Zeile aus 055 TC-004; `attempts`: wann (Sekunden vor jetzt) geholt wurde und was es da gab."""

    attempts: tuple[tuple[float, tuple[Keys, ...]], ...]
    offered: tuple[Keys, ...]
    token_of: Keys
    result: type[object]
    fetches: int


REFETCHES: dict[str, Refetch] = {
    "neuer Schlüssel nach 60 s": Refetch(
        attempts=((60, (K1,)),),
        offered=(K1, K2),
        token_of=K2,
        result=User,
        fetches=1,
    ),
    "neuer Schlüssel nach 59 s": Refetch(
        attempts=((59, (K1,)),),
        offered=(K1, K2),
        token_of=K2,
        result=InvalidToken,
        fetches=0,
    ),
    "unbekannt auch nach dem Holen": Refetch(
        attempts=((60, (K1,)),),
        offered=(K1,),
        token_of=K2,
        result=InvalidToken,
        fetches=1,
    ),
    "entfernter Schlüssel nach 4 min 59 s": Refetch(
        attempts=((299, (K1, K2)),),
        offered=(K2,),
        token_of=K1,
        result=User,
        fetches=0,
    ),
    "entfernter Schlüssel nach 5 min": Refetch(
        attempts=((300, (K1, K2)),),
        offered=(K2,),
        token_of=K1,
        result=InvalidToken,
        fetches=1,
    ),
    "nicht erreichbar nach 5 min": Refetch(
        attempts=((300, (K1,)),),
        offered=UNREACHABLE,
        token_of=K1,
        result=User,
        fetches=1,
    ),
    "gescheitert vor 1 s": Refetch(
        attempts=((360, (K1,)), (1, UNREACHABLE)),
        offered=UNREACHABLE,
        token_of=K1,
        result=User,
        fetches=0,
    ),
    "kein Schlüssel, versucht vor 1 s": Refetch(
        attempts=((1, UNREACHABLE),),
        offered=(K1,),
        token_of=K1,
        result=User,
        fetches=1,
    ),
    "kein Schlüssel, versucht vor 0,5 s": Refetch(
        attempts=((0.5, UNREACHABLE),),
        offered=(K1,),
        token_of=K1,
        result=KeysUnavailable,
        fetches=0,
    ),
}


@pytest.mark.parametrize("case", REFETCHES)
def test_tc_055_004_given_known_keys_and_the_last_attempt_when_verifying_then_fetched_only_when_due(
    case: str,
) -> None:
    # given
    row = REFETCHES[case]
    clock = Clock()
    source = KeySourceFake()
    verifier = TokenVerifier(source, ISSUER, clock=clock)
    for seconds_ago, offered in row.attempts:
        clock.now = NOW - seconds_ago
        source.offered = offered
        result_of(lambda: verifier.verify(sign(K1, valid_claims())))
    clock.now = NOW
    source.offered = row.offered
    source.fetches = 0
    token = sign(row.token_of, valid_claims())

    # when
    result = result_of(lambda: verifier.verify(token))

    # then
    assert (type(result), source.fetches) == (row.result, row.fetches)


@contextmanager
def refusing_auth_service() -> Iterator[str]:
    """Eine Adresse, an der niemand lauscht: der Port ist belegt, aber nicht offen."""
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        yield f"http://127.0.0.1:{bound.getsockname()[1]}{JWKS_PATH}"


@contextmanager
def silent_auth_service() -> Iterator[str]:
    """Nimmt die Verbindung an und antwortet nie."""
    with socket.create_server(("127.0.0.1", 0)) as listening:
        yield f"http://127.0.0.1:{listening.getsockname()[1]}{JWKS_PATH}"


FAILED_FETCHES: dict[str, Callable[[], AbstractContextManager[str]]] = {
    "Verbindung abgewiesen": refusing_auth_service,
    "keine Antwort": silent_auth_service,
    "Status 500": lambda: auth_service_answering(500, jwks_of(K1)),
    "kein JSON": lambda: auth_service_answering(200, "<html></html>"),
    "leere Liste": lambda: auth_service_answering(200, '{"keys": []}'),
}


@pytest.mark.parametrize("answer", FAILED_FETCHES)
def test_tc_055_005_given_a_failing_fetch_and_no_key_when_verifying_then_keys_unavailable_in_time(
    answer: str,
) -> None:
    with FAILED_FETCHES[answer]() as url:
        # given
        verifier = TokenVerifier(JwksSource(url, timeout_seconds=SHORT_TIMEOUT_SECONDS), ISSUER)
        token = sign(K1, valid_claims())
        started = time.monotonic()

        # when
        failure = raised(lambda: verifier.verify(token))

        # then
        assert isinstance(failure, KeysUnavailable)
        assert time.monotonic() - started < 2
        assert JwksSource(url).timeout_seconds == 5
