"""Merkt sich Antworten fremder Quellen in Redis, in Tests im Speicher (Zusatz `[cache]`)."""

import logging
import time
from collections.abc import Callable
from compression import zstd
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import timedelta
from threading import Lock
from typing import Self

import redis
from opentelemetry import metrics
from pydantic import BaseModel, Field, model_validator
from redis.backoff import NoBackoff
from redis.retry import Retry

from python_service_kit.settings import Settings

LONGEST_LIFETIME = timedelta(weeks=1)
FAILURE_LIFETIME = timedelta(seconds=10)
# Genauer kennt Redis keine Dauer.
_SHORTEST_LIFETIME = timedelta(milliseconds=1)
# So lange fragt der Dienst nach einem Ausfall gar nicht erst nach Redis.
PAUSE = timedelta(seconds=30)
# Lesen und Ablegen warten je höchstens so lange; eine Anfrage braucht beides.
_PATIENCE = timedelta(milliseconds=200)

_LOCATION = "CACHE_LOCATION"
_CONTENT, _FAILURE = b"c", b"f"
# Die Prüfsumme erkennt einen beschädigten Eintrag.
_COMPRESSION: dict[int, int] = {zstd.CompressionParameter.checksum_flag: 1}

_log = logging.getLogger(__name__)
_lookups = metrics.get_meter(__name__).create_counter(
    "cache.lookups", description="Fragen an den Cache, je Bereich und Ergebnis (hit, miss)"
)


def _count(area: str, result: str, lookups: int = 1) -> None:
    _lookups.add(lookups, {"cache.area": area, "cache.result": result})


class SourceFailed(Exception):
    """Die Quelle wurde gefragt und hat nicht geliefert; `reason` sagt es dem Dienst, etwa `not-found`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CacheConfig(BaseModel, frozen=True, hide_input_in_errors=True):
    """Zugang eines Service; seine Einträge beginnen mit dem Namen des Benutzers.

    `in_memory` legt sie in den Speicher des Prozesses statt nach Redis: nur für Tests, `url` und `password`
    zählen dann nicht.
    """

    url: str
    user: str
    password: str = Field(repr=False)
    in_memory: bool = False

    @classmethod
    def from_settings(cls, settings: Settings) -> CacheConfig:
        """Aus `CACHE_URL`, `CACHE_USER` und `CACHE_PASSWORD`; `CACHE_LOCATION=memory` braucht sie nicht und
        gilt nur in der Umgebung `test`.
        """
        location = settings.matching(_LOCATION, "redis|memory", "redis or memory", default="redis")
        if location == "memory":
            settings.only_in_test(_LOCATION)
            return cls(url="", user="", password="", in_memory=True)
        return cls(
            url=settings.address("CACHE_URL", "redis", "rediss"),
            user=settings.text("CACHE_USER"),
            password=settings.text("CACHE_PASSWORD"),
        )


class Fresh(BaseModel, frozen=True, hide_input_in_errors=True):
    """Was die Quelle geliefert hat und wie lange es gilt, höchstens `LONGEST_LIFETIME`."""

    content: bytes
    lifetime: timedelta

    @model_validator(mode="after")
    def _lives_long_enough(self) -> Self:
        if not _SHORTEST_LIFETIME <= self.lifetime <= LONGEST_LIFETIME:
            raise ValueError(f"lifetime must be between {_SHORTEST_LIFETIME} and {LONGEST_LIFETIME}")
        return self


class Cache:
    """Der Zugang eines Service zu Redis. Ohne Redis arbeitet er weiter, er merkt sich nur nichts."""

    def __init__(self, config: CacheConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self._entries: _RedisEntries | _MemoryEntries = (
            _MemoryEntries(clock) if config.in_memory else _RedisEntries(config, clock)
        )
        self._user = config.user
        self._lock = Lock()
        self._areas: dict[tuple[str, int], Area] = {}

    def area(self, name: str, version: int) -> Area:
        """Einträge einer Art, je Name und Version immer dieselben; eine höhere Version lässt die bisherigen
        nicht mehr gelten.
        """
        with self._lock:
            if (name, version) not in self._areas:
                self._areas[name, version] = self._new_area(name, version)
            return self._areas[name, version]

    def _new_area(self, name: str, version: int) -> Area:
        # Ab 0 zählen: Entstünde der Zähler erst mit der ersten Frage, fehlte sie jeder Auswertung.
        for result in ("hit", "miss"):
            _count(name, result, 0)
        return Area(self._entries, name, f"{self._user}:{name}:{version}:")


class Area:
    """Einträge einer Art, siehe `Cache.area`."""

    def __init__(self, entries: _RedisEntries | _MemoryEntries, name: str, prefix: str) -> None:
        self._entries = entries
        self._name = name
        self._prefix = prefix
        self._lock = Lock()
        self._running: dict[str, Future[bytes]] = {}

    def fetch(self, key: str, load: Callable[[], Fresh]) -> bytes:
        """Der gemerkte Inhalt, sonst der von `load`; fragen mehrere zugleich, holt ihn nur einer.

        Wirft `load` `SourceFailed`, gilt das `FAILURE_LIFETIME` lang; andere Ausnahmen werden nicht gemerkt.
        """
        with self._lock:
            running = self._running.get(key)
            if running is None:
                mine = self._running[key] = Future[bytes]()
        if running is not None:
            return running.result()
        try:
            mine.set_result(self._remembered_or_loaded(key, load))
        except BaseException as failure:
            mine.set_exception(failure)
            raise
        finally:
            with self._lock:
                del self._running[key]
        return mine.result()

    def _remembered_or_loaded(self, key: str, load: Callable[[], Fresh]) -> bytes:
        entry = self._entries.read(self._prefix + key, self._name)
        if entry is not None:
            kind, content = entry
            if kind == _FAILURE:
                raise SourceFailed(content.decode(errors="surrogatepass"))
            return content
        try:
            fresh = load()
        except SourceFailed as failure:
            self._entries.write(self._prefix + key, _FAILURE, _encode(failure.reason), FAILURE_LIFETIME)
            raise
        self._entries.write(self._prefix + key, _CONTENT, fresh.content, fresh.lifetime)
        return fresh.content


class _MemoryEntries:
    """Einträge im Speicher des Prozesses, mit denselben Regeln wie in Redis."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._lock = Lock()
        # Je Name Art, Inhalt und bis wann der Eintrag gilt.
        self.stored: dict[str, tuple[bytes, bytes, float]] = {}

    def read(self, name: str, area: str) -> tuple[bytes, bytes] | None:
        """Art und Inhalt des Eintrags; keiner, wenn er fehlt oder abgelaufen ist."""
        with self._lock:
            entry = self._valid(name)
        _count(area, "miss" if entry is None else "hit")
        return entry

    def write(self, name: str, kind: bytes, content: bytes, lifetime: timedelta) -> None:
        """Legt den Eintrag ab; ein Fehler ersetzt nie einen gültigen."""
        with self._lock:
            if kind != _FAILURE or self._valid(name) is None:
                self.stored[name] = kind, content, self._clock() + lifetime.total_seconds()

    def _valid(self, name: str) -> tuple[bytes, bytes] | None:
        entry = self.stored.get(name)
        if entry is None or self._clock() >= entry[2]:
            return None
        return entry[:2]


class _RedisEntries:
    """Liest und legt ab, ohne je zu werfen; nach einem Ausfall lässt es Redis eine Weile in Ruhe."""

    def __init__(self, config: CacheConfig, clock: Callable[[], float]) -> None:
        seconds = _PATIENCE.total_seconds()
        self._redis = redis.Redis.from_url(
            config.url,
            username=config.user,
            password=config.password,
            socket_connect_timeout=seconds,
            socket_timeout=seconds,
            retry=Retry(NoBackoff(), 0),
        )
        # Eigene Threads begrenzen auch, was sich nicht abbrechen lässt, etwa eine hängende Namensauflösung.
        self._threads = ThreadPoolExecutor(max_workers=32, thread_name_prefix="cache")
        self._clock = clock
        self._pause_until: float | None = None
        self._pause_lock = Lock()

    def read(self, name: str, area: str) -> tuple[bytes, bytes] | None:
        """Art und Inhalt des Eintrags; keiner, wenn er fehlt, nicht lesbar ist oder Redis nicht antwortet."""
        answered, packed = self._in_time(lambda: self._redis.get(_encode(name)))
        entry = _unpack(packed) if isinstance(packed, bytes) else None
        if answered:
            _count(area, "miss" if entry is None else "hit")
        return entry

    def write(self, name: str, kind: bytes, content: bytes, lifetime: timedelta) -> None:
        """Legt den Eintrag ab, wenn Redis antwortet; ein Fehler ersetzt nie einen vorhandenen Eintrag."""
        packed = zstd.compress(kind + content, options=_COMPRESSION)
        self._in_time(lambda: self._redis.set(_encode(name), packed, px=lifetime, nx=kind == _FAILURE))

    def _in_time(self, command: Callable[[], object]) -> tuple[bool, object]:
        """Ob Redis rechtzeitig geantwortet hat, und seine Antwort."""
        pause_until = self._pause_until
        if pause_until is not None and self._clock() < pause_until:
            return False, None
        running = self._threads.submit(command)
        try:
            answer = running.result(_PATIENCE.total_seconds())
        except redis.ResponseError as failure:  # Redis ist da und lehnt nur diesen Befehl ab
            _log.warning("cache refuses a command: %s", failure)
            return False, None
        except (redis.RedisError, OSError, TimeoutError) as failure:
            if running.cancel():  # kam gar nicht an die Reihe: viele fragen zugleich, Redis ist nicht schuld
                return False, None
            if self._pause(self._clock() + PAUSE.total_seconds()) is None:
                _log.warning("cache does not answer, asking the sources directly: %s", type(failure).__name__)
            return False, None
        if self._pause(None) is not None:
            _log.info("cache answers again")
        return True, answer

    def _pause(self, until: float | None) -> float | None:
        """Setzt das Ende der Pause und nennt das bisherige: Nur wer etwas ändert, schreibt ins Log."""
        with self._pause_lock:
            before, self._pause_until = self._pause_until, until
        return before


def _encode(text: str) -> bytes:
    """Auch halbe Zeichen, wie sie in fremden Texten vorkommen."""
    return text.encode(errors="surrogatepass")


def _unpack(packed: bytes) -> tuple[bytes, bytes] | None:
    try:
        entry = zstd.decompress(packed)
    except zstd.ZstdError:
        return None
    return entry[:1], entry[1:]
