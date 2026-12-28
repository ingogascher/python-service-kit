"""Der Cache im Speicher und gegen ein Wegwerf-Redis (009 TC-001 bis TC-005, 049 TC-005, TC-006)."""

import random
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from _pytest.mark import ParameterSet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from python_service_kit.cache import Area, Cache, CacheConfig, SourceFailed
from python_service_kit.health import health_router
from python_service_kit.pytest_cache import CachePlace, empty_cache, redis_itself
from python_service_kit.settings import InvalidSettings, Settings
from tests.broker_support import Proxy, wait_until
from tests.cache_support import HOUR, USER, Clock, Source, config
from tests.support import result_of

VERSION = 2
WEEK = timedelta(weeks=1)


@pytest.fixture
def place(request: pytest.FixtureRequest) -> CachePlace:
    """Der leere Ablageort des Beispiels; ohne Angabe Redis."""
    return empty_cache(getattr(request, "param", "redis"), USER)


def each_place(
    everywhere: dict[str, tuple[object, ...]], only_redis: dict[str, tuple[object, ...]] | None = None
) -> list[ParameterSet]:
    """Jedes Beispiel einmal je Ablageort (049 TC-006), die übrigen nur mit Redis."""
    in_memory = [pytest.param("memory", *values, id=f"memory, {name}") for name, values in everywhere.items()]
    return in_memory + [
        pytest.param("redis", *values, id=f"redis, {name}", marks=pytest.mark.cache)
        for name, values in (everywhere | (only_redis or {})).items()
    ]


def nothing(_: CachePlace) -> None:
    """Kein Eintrag."""


def store(place: CachePlace, content: bytes = b"stored", version: int = VERSION) -> None:
    """Ein früherer Lauf des Service hat etwas abgelegt."""
    place.cache().area("note", version).fetch("Größe/1", Source(content).load)


def store_expired(place: CachePlace) -> None:
    """Ein abgelaufener Eintrag."""
    store(place)
    place.let_expire()


def store_unreadable(place: CachePlace) -> None:
    """Ein beschädigter Eintrag."""
    store(place)
    (name,) = place.entries()
    redis_itself().set(name, b"\x00nonsense", keepttl=True)


# 1,7 MB, die sich wie echter Text nur zum Teil verkleinern lassen.
LARGE = "".join(random.Random(1).choices("äöüß∑∫√ abcdefgh", k=1_250_000)).encode()  # noqa: S311


@pytest.mark.parametrize(
    ("place", "given", "content", "requests"),
    each_place(
        {
            "valid entry": (store, b"stored", 0),
            "no entry": (nothing, b"new", 1),
            "expired": (store_expired, b"new", 1),
            "earlier version": (lambda place: store(place, version=VERSION - 1), b"new", 1),
            "1.7 MB": (lambda place: store(place, LARGE), LARGE, 0),
        },
        only_redis={"unreadable": (store_unreadable, b"new", 1)},
    ),
    indirect=["place"],
)
def test_tc_009_001_from_cache_or_source(
    place: CachePlace, given: Callable[[CachePlace], None], content: bytes, requests: int
) -> None:
    # given
    given(place)
    source = Source()

    # when
    answer = place.cache().area("note", VERSION).fetch("Größe/1", source.load)

    # then
    assert answer == content
    assert source.requests == requests


@pytest.mark.parametrize("place", each_place({"read again": ()}), indirect=True)
def test_tc_009_002_reading_does_not_prolong(place: CachePlace) -> None:
    # given
    area, source = place.cache().area("note", VERSION), Source(lifetime=HOUR)
    area.fetch("1", source.load)
    before = place.remaining()

    # when
    area.fetch("1", source.load)

    # then
    assert 59 * 60 < before <= 60 * 60
    assert place.remaining() <= before
    assert source.requests == 1


@pytest.mark.parametrize(
    ("place", "lifetime", "stored"),
    each_place(
        {
            "one week": (WEEK, True),
            "longer": (WEEK + timedelta(seconds=1), False),
            "zero": (timedelta(), False),
            "negative": (timedelta(seconds=-1), False),
        }
    ),
    indirect=["place"],
)
def test_tc_009_002_longest_lifetime(place: CachePlace, lifetime: timedelta, stored: bool) -> None:
    # given
    area, source = place.cache().area("note", VERSION), Source(lifetime=lifetime)

    # when
    try:
        area.fetch("1", source.load)
        refused = False
    except ValueError:
        refused = True

    # then
    assert refused is not stored
    assert len(place.entries()) == int(stored)


def service_of(place: CachePlace, redis_there: bool) -> Cache:
    """Der Cache eines frisch gestarteten Service, auf Wunsch mit einem Redis, das es nicht gibt."""
    return place.cache() if redis_there else Cache(config("127.0.0.1:1"))


@pytest.mark.parametrize(
    ("place", "different", "fails", "redis_there", "requests"),
    each_place(
        {
            "same": (False, False, True, 1),
            "same, source fails": (False, True, True, 1),
            "ten different": (True, False, True, 10),
        },
        only_redis={"same, no redis": (False, False, False, 1)},
    ),
    indirect=["place"],
)
def test_tc_009_003_ten_at_once(
    place: CachePlace, different: bool, fails: bool, redis_there: bool, requests: int
) -> None:
    # given
    cache, source, all_asked = service_of(place, redis_there), Source(), Event()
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
        wait_until(lambda: source.requests == requests, patience=5)
        time.sleep(0.3)  # wer jetzt noch nicht wartet, fragte die Quelle selbst
        all_asked.set()
        answers = {result_of(each.result) for each in asked}

    # then
    assert answers == {"down" if fails else b"new"}
    assert source.requests == requests


@pytest.mark.parametrize(
    ("place", "failure", "redis_there", "expired", "answer", "requests"),
    each_place(
        {
            "down, at once": (SourceFailed("down"), True, False, "down", 1),
            "down, entry expired": (SourceFailed("down"), True, True, b"new", 2),
            "does not exist": (SourceFailed("not-found"), True, False, "not-found", 1),
            "source not asked": (RuntimeError("own limit"), True, False, b"new", 2),
        },
        only_redis={"down, no redis": (SourceFailed("down"), False, False, b"new", 2)},
    ),
    indirect=["place"],
)
def test_tc_009_004_remembered_failure(
    place: CachePlace,
    failure: Exception,
    redis_there: bool,
    expired: bool,
    answer: bytes | str,
    requests: int,
) -> None:
    # given
    area, source = service_of(place, redis_there).area("note", VERSION), Source()
    source.failure = failure
    with pytest.raises(type(failure)):
        area.fetch("1", source.load)
    lives = place.remaining() if isinstance(failure, SourceFailed) and redis_there else None
    if expired:
        place.let_expire()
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


@pytest.mark.parametrize("place", each_place({"another process was faster": ()}), indirect=True)
def test_tc_009_004_failure_never_replaces_content(place: CachePlace) -> None:
    # given
    area, source = place.cache().area("note", VERSION), Source()
    source.failure = SourceFailed("down")
    source.before_answer = lambda: store(place)  # ein anderer Prozess war schneller

    # when
    with pytest.raises(SourceFailed):
        area.fetch("Größe/1", source.load)

    # then
    assert area.fetch("Größe/1", source.load) == b"stored"


ACCESS = {"CACHE_URL": "redis://cache:6379", "CACHE_USER": USER, "CACHE_PASSWORD": "hidden-value"}
MEMORY = {"CACHE_LOCATION": "memory"}


def in_environment(name: str) -> dict[str, str]:
    return {"DEPLOYMENT_ENVIRONMENT_NAME": name}


@pytest.mark.parametrize(
    ("env", "in_memory"),
    [
        pytest.param(ACCESS | in_environment("test"), False, id="nothing set, test"),
        pytest.param(MEMORY | in_environment("test"), True, id="memory, test"),
        pytest.param(MEMORY | in_environment("dev"), None, id="memory, dev"),
        pytest.param(MEMORY | in_environment("production"), None, id="memory, production"),
        pytest.param(MEMORY, None, id="memory, no environment"),
    ],
)
def test_tc_049_005_given_a_place_and_an_environment_when_reading_then_memory_only_in_test(
    env: dict[str, str], in_memory: bool | None
) -> None:
    # given
    settings = Settings(env)

    # when
    config = result_of(lambda: CacheConfig.from_settings(settings))
    refused = result_of(settings.check)

    # then
    assert isinstance(config, CacheConfig)
    if in_memory is None:
        assert isinstance(refused, InvalidSettings)
        assert "CACHE_LOCATION" in str(refused)
    else:
        assert refused is None
        assert config.in_memory is in_memory


def notes(address: str | None = None, clock: Callable[[], float] = time.monotonic) -> Area:
    """Ein frisch gestarteter Service und seine Einträge in Redis, auf Wunsch über eine Zwischenstelle."""
    return Cache(config(address), clock).area("note", VERSION)


@pytest.mark.cache
def test_tc_009_005_refused_command_is_no_outage(place: CachePlace) -> None:
    # given
    store(place)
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


@pytest.mark.cache
@pytest.mark.usefixtures("place")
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


@pytest.mark.cache
def test_tc_009_005_redis_is_back(place: CachePlace) -> None:
    # given
    store(place)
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
