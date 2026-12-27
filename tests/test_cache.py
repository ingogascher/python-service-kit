"""Der Cache gegen ein Wegwerf-Redis (009 TC-001 bis TC-005)."""

import random
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from python_service_kit.cache import Area, Cache, SourceFailed
from python_service_kit.health import health_router
from tests.broker_support import Proxy, wait_until
from tests.cache_support import (
    HOUR,
    USER,
    Clock,
    Source,
    config,
    entries,
    let_expire,
    redis_itself,
    remaining,
)

pytestmark = pytest.mark.cache

VERSION = 2
WEEK = timedelta(weeks=1)


@pytest.fixture(autouse=True)
def empty_redis() -> Iterator[None]:
    """Jeder Test beginnt ohne Einträge."""
    redis_itself().flushall()
    yield


def notes(address: str | None = None, clock: Callable[[], float] = time.monotonic) -> Area:
    """Ein frisch gestarteter Service und seine Einträge."""
    return Cache(config(address), clock).area("note", VERSION)


def nothing() -> None:
    """Kein Eintrag."""


def store(content: bytes = b"stored", version: int = VERSION) -> None:
    """Ein früherer Lauf des Service hat etwas abgelegt."""
    Cache(config()).area("note", version).fetch("Größe/1", Source(content).load)


def store_expired() -> None:
    """Ein abgelaufener Eintrag."""
    store()
    let_expire()


def store_unreadable() -> None:
    """Ein beschädigter Eintrag."""
    store()
    (name,) = entries()
    redis_itself().set(name, b"\x00nonsense", keepttl=True)


# 1,7 MB, die sich wie echter Text nur zum Teil verkleinern lassen.
LARGE = "".join(random.Random(1).choices("äöüß∑∫√ abcdefgh", k=1_250_000)).encode()  # noqa: S311


@pytest.mark.parametrize(
    ("given", "content", "requests"),
    [
        pytest.param(store, b"stored", 0, id="valid entry"),
        pytest.param(nothing, b"new", 1, id="no entry"),
        pytest.param(store_expired, b"new", 1, id="expired"),
        pytest.param(lambda: store(version=VERSION - 1), b"new", 1, id="earlier version"),
        pytest.param(lambda: store(LARGE), LARGE, 0, id="1.7 MB"),
        pytest.param(store_unreadable, b"new", 1, id="unreadable"),
    ],
)
def test_tc_009_001_from_cache_or_source(given: Callable[[], None], content: bytes, requests: int) -> None:
    # given
    given()
    source = Source()

    # when
    answer = notes().fetch("Größe/1", source.load)

    # then
    assert answer == content
    assert source.requests == requests


def test_tc_009_002_reading_does_not_prolong() -> None:
    # given
    area, source = notes(), Source(lifetime=HOUR)
    area.fetch("1", source.load)
    before = remaining()

    # when
    area.fetch("1", source.load)

    # then
    assert 59 * 60 < before <= 60 * 60
    assert remaining() <= before
    assert source.requests == 1


@pytest.mark.parametrize(
    ("lifetime", "stored"),
    [
        pytest.param(WEEK, True, id="one week"),
        pytest.param(WEEK + timedelta(seconds=1), False, id="longer"),
        pytest.param(timedelta(), False, id="zero"),
        pytest.param(timedelta(seconds=-1), False, id="negative"),
    ],
)
def test_tc_009_002_longest_lifetime(lifetime: timedelta, stored: bool) -> None:
    # given
    area, source = notes(), Source(lifetime=lifetime)

    # when
    try:
        area.fetch("1", source.load)
        refused = False
    except ValueError:
        refused = True

    # then
    assert refused is not stored
    assert len(entries()) == int(stored)


@pytest.mark.parametrize(
    ("different", "fails", "redis_there", "requests"),
    [
        pytest.param(False, False, True, 1, id="same"),
        pytest.param(False, True, True, 1, id="same, source fails"),
        pytest.param(True, False, True, 10, id="ten different"),
        pytest.param(False, False, False, 1, id="same, no redis"),
    ],
)
def test_tc_009_003_ten_at_once(different: bool, fails: bool, redis_there: bool, requests: int) -> None:
    # given
    cache, source, all_asked = Cache(config(None if redis_there else "127.0.0.1:1")), Source(), Event()
    source.failure = SourceFailed("down") if fails else None
    source.before_answer = lambda: all_asked.wait(10)

    def ask(number: int) -> bytes | str:
        try:
            return cache.area("note", VERSION).fetch(str(number if different else 0), source.load)
        except SourceFailed as failure:
            return failure.reason

    # when
    with ThreadPoolExecutor(10) as people:
        asked = [people.submit(ask, number) for number in range(10)]
        assert wait_until(lambda: source.requests == requests)
        time.sleep(0.3)  # wer jetzt noch nicht wartet, fragte die Quelle selbst
        all_asked.set()
        answers = {each.result() for each in asked}

    # then
    assert answers == {"down" if fails else b"new"}
    assert source.requests == requests


@pytest.mark.parametrize(
    ("failure", "redis_there", "expired", "answer", "requests"),
    [
        pytest.param(SourceFailed("down"), True, False, "down", 1, id="down, at once"),
        pytest.param(SourceFailed("down"), True, True, b"new", 2, id="down, entry expired"),
        pytest.param(SourceFailed("not-found"), True, False, "not-found", 1, id="does not exist"),
        pytest.param(RuntimeError("own limit"), True, False, b"new", 2, id="source not asked"),
        pytest.param(SourceFailed("down"), False, False, b"new", 2, id="down, no redis"),
    ],
)
def test_tc_009_004_remembered_failure(
    failure: Exception, redis_there: bool, expired: bool, answer: bytes | str, requests: int
) -> None:
    # given
    area, source = notes(None if redis_there else "127.0.0.1:1"), Source()
    source.failure = failure
    with pytest.raises(type(failure)):
        area.fetch("1", source.load)
    lives = remaining() if isinstance(failure, SourceFailed) and redis_there else None
    if expired:
        let_expire()
    source.failure = None

    # when
    try:
        found: bytes | str = area.fetch("1", source.load)
    except SourceFailed as again:
        found = again.reason

    # then
    assert found == answer
    assert source.requests == requests
    assert lives is None or 5 < lives <= 10


def test_tc_009_004_failure_never_replaces_content() -> None:
    # given
    area, source = notes(), Source()
    source.failure = SourceFailed("down")
    source.before_answer = store  # ein anderer Prozess war schneller

    # when
    with pytest.raises(SourceFailed):
        area.fetch("Größe/1", source.load)

    # then
    assert area.fetch("Größe/1", source.load) == b"stored"


def test_tc_009_005_refused_command_is_no_outage() -> None:
    # given
    store()
    area = notes()
    redis_itself().acl_setuser(USER, enabled=True, commands=["-set"])

    # when
    try:
        refused = area.fetch("\ud83d", Source().load)
    finally:
        redis_itself().acl_setuser(USER, enabled=True, commands=["+set"])

    # then
    assert refused == b"new"
    assert area.fetch("Größe/1", Source().load) == b"stored"


def is_healthy() -> bool:
    """Was `/healthz` eines Service sagt, der den Cache nutzt."""
    service = FastAPI()
    service.include_router(health_router())
    return TestClient(service).get("/healthz").status_code == 200


def stopped(redis: Proxy) -> None:
    """Redis ist weg."""
    redis.cut()


def silent(redis: Proxy) -> None:
    """Redis nimmt Verbindungen an und antwortet nie."""
    redis.silence()


@pytest.mark.parametrize("fails", [stopped, silent])
@pytest.mark.parametrize("from_the_start", [False, True], ids=["later", "from the start"])
def test_tc_009_005_without_redis(fails: Callable[[Proxy], None], from_the_start: bool) -> None:
    # given
    proxy = Proxy(config().url)
    if from_the_start:
        fails(proxy)
    area = notes(proxy.address)
    if not from_the_start:
        area.fetch("1", Source(b"stored").load)
        fails(proxy)

    # when
    begin = time.monotonic()
    answer = area.fetch("1", Source().load)
    took = time.monotonic() - begin

    # then
    assert answer == b"new"
    assert took <= 0.5
    assert is_healthy()


def test_tc_009_005_redis_is_back() -> None:
    # given
    store()
    proxy, clock = Proxy(config().url), Clock()
    area = notes(proxy.address, clock)
    proxy.cut()
    area.fetch("Größe/1", Source().load)
    proxy.restore()
    clock.now += 30

    # when
    answer = area.fetch("Größe/1", Source().load)

    # then
    assert answer == b"stored"
