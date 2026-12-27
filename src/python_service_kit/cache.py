"""Merkt sich Antworten fremder Quellen in Redis (Zusatz `[cache]`)."""

import logging
import time
from collections.abc import Callable
from compression import zstd
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from threading import Lock

import redis
from opentelemetry import metrics
from redis.backoff import NoBackoff
from redis.retry import Retry

LONGEST_LIFETIME = timedelta(weeks=1)
FAILURE_LIFETIME = timedelta(seconds=10)
# So lange fragt der Dienst nach einem Ausfall gar nicht erst nach Redis.
PAUSE = timedelta(seconds=30)
# Lesen und Ablegen warten je höchstens so lange; eine Anfrage braucht beides.
_PATIENCE = timedelta(milliseconds=200)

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


@dataclass(frozen=True)
class CacheConfig:
    """Zugang eines Service; seine Einträge beginnen mit dem Namen des Benutzers."""

    url: str
    user: str
    password: str


@dataclass(frozen=True)
class Fresh:
    """Was die Quelle geliefert hat und wie lange es gilt, höchstens `LONGEST_LIFETIME`."""

    content: bytes
    lifetime: timedelta

    def __post_init__(self) -> None:
        if not timedelta() < self.lifetime <= LONGEST_LIFETIME:
            raise ValueError(f"lifetime must be positive and at most {LONGEST_LIFETIME}")


class Cache:
    """Der Zugang eines Service zu Redis. Ohne Redis arbeitet er weiter, er merkt sich nur nichts."""

    def __init__(self, config: CacheConfig, clock: Callable[[], float] = time.monotonic) -> None:
        self._entries = _Entries(config, clock)
        self._user = config.user

    def area(self, name: str, version: int) -> Area:
        """Einträge einer Art; eine höhere Version lässt die bisherigen nicht mehr gelten."""
        # Ab 0 zählen: Entstünde der Zähler erst mit der ersten Frage, fehlte sie jeder Auswertung.
        for result in ("hit", "miss"):
            _count(name, result, 0)
        return Area(self._entries, name, f"{self._user}:{name}:{version}:")


class Area:
    """Einträge einer Art, siehe `Cache.area`."""

    def __init__(self, entries: _Entries, name: str, prefix: str) -> None:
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
                raise SourceFailed(content.decode())
            return content
        try:
            fresh = load()
        except SourceFailed as failure:
            self._entries.write(self._prefix + key, _FAILURE, failure.reason.encode(), FAILURE_LIFETIME)
            raise
        self._entries.write(self._prefix + key, _CONTENT, fresh.content, fresh.lifetime)
        return fresh.content


class _Entries:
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

    def read(self, name: str, area: str) -> tuple[bytes, bytes] | None:
        """Art und Inhalt des Eintrags; keiner, wenn er fehlt, nicht lesbar ist oder Redis nicht antwortet."""
        answered, packed = self._in_time(lambda: self._redis.get(name))
        entry = _unpack(packed) if isinstance(packed, bytes) else None
        if answered:
            _count(area, "miss" if entry is None else "hit")
        return entry

    def write(self, name: str, kind: bytes, content: bytes, lifetime: timedelta) -> None:
        """Legt den Eintrag ab, wenn Redis antwortet."""
        packed = zstd.compress(kind + content, options=_COMPRESSION)
        self._in_time(lambda: self._redis.set(name, packed, px=lifetime))

    def _in_time(self, command: Callable[[], object]) -> tuple[bool, object]:
        """Ob Redis rechtzeitig geantwortet hat, und seine Antwort."""
        if self._pause_until is not None and self._clock() < self._pause_until:
            return False, None
        try:
            answer = self._threads.submit(command).result(_PATIENCE.total_seconds())
        except (redis.RedisError, OSError, TimeoutError) as failure:
            if self._pause_until is None:
                _log.warning("cache does not answer, asking the sources directly: %s", type(failure).__name__)
            self._pause_until = self._clock() + PAUSE.total_seconds()
            return False, None
        if self._pause_until is not None:
            self._pause_until = None
            _log.info("cache answers again")
        return True, answer


def _unpack(packed: bytes) -> tuple[bytes, bytes] | None:
    try:
        entry = zstd.decompress(packed)
    except zstd.ZstdError:
        return None
    return entry[:1], entry[1:]
