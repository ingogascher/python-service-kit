"""Logs nach dem Log-Vertrag (`logs/log-entry.v1`, Zusatz `[logs]`): eine JSON-Zeile je Eintrag auf stdout.

Name, Version und Umgebung kommen aus den OTel-Variablen (`OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES`),
Trace und Span aus dem laufenden OTel-Kontext. `configure()` richtet den ganzen Prozess ein, auch Uvicorn
(README).
"""

import json
import logging
import math
import os
import re
import sys
import traceback
import urllib.parse
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from types import TracebackType

from opentelemetry import trace

from python_service_kit.settings import Settings

_LEVELS = {
    "DEBUG": ("DEBUG", 5),
    "INFO": ("INFO", 9),
    "WARNING": ("WARN", 13),
    "ERROR": ("ERROR", 17),
    "CRITICAL": ("FATAL", 21),
}

# Bibliotheken, die auf INFO jeden Schritt loggen, erst ab WARNING; Uvicorns Zugriffslog nennt sonst
# Query-Strings.
_QUIET = ("pika", "httpx", "httpx2", "httpcore", "httpcore2", "uvicorn.access")

# Was Python an jedem LogRecord setzt; alles andere ist `extra`, vom Service oder von einer Bibliothek.
# `color_message` ist Uvicorns Meldung mit Farben, eine Wiederholung der Meldung.
_PYTHON_FIELDS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message",
    "asctime",
    "color_message",
}

# Die Regeln des Vertrags für `extra`, von Hand aus log-entry.v1 übernommen; der Vertragstest hält beide
# zusammen.
_NAME = re.compile(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*")
_NAME_MAX = 128
_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "CONNECT", "TRACE", "_OTHER"}
_EMPTY = "(empty)"


def _text(longest: int, pattern: str = r"(?s).*", shortest: int = 0) -> Callable[[object], bool]:
    rule = re.compile(pattern)
    return lambda value: (
        isinstance(value, str) and shortest <= len(value) <= longest and rule.fullmatch(value) is not None
    )


def _is_status(value: object) -> bool:
    return type(value) is int and 100 <= value <= 599


_CONTRACT_FIELDS: Mapping[str, Callable[[object], bool]] = {
    "event.name": _text(128, r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+"),
    "http.request.method": lambda value: isinstance(value, str) and value in _METHODS,
    "http.route": _text(512, r"(?s)/.*"),
    "url.path": _text(2048, r"/[^?#]*"),
    "http.response.status_code": _is_status,
    "messaging.message.id": _text(256),
    "messaging.destination.name": _text(256),
    "user.id": _text(128),
    "service.instance.id": _text(128, shortest=1),
    "code.file.path": _text(512),
}
# Diese Felder dürfen gekürzt werden; eine gekürzte Kennung wäre eine andere und fällt deshalb weg.
_CUT_FIELDS = {"http.route": 512, "url.path": 2048, "code.file.path": 512}
# Diese Felder setzt nur der Formatter; ein `extra` mit so einem Namen fällt weg.
_OWN_FIELDS = frozenset(
    [
        "timestamp",
        "severity_text",
        "severity_number",
        "message",
        "service.name",
        "service.version",
        "deployment.environment.name",
        "code.function.name",
        "code.line.number",
        "thread.name",
        "trace_id",
        "span_id",
        "trace_flags",
        "exception.type",
        "exception.message",
        "exception.stacktrace",
        "attributes",
    ]
)
_LONGEST = {
    "message": 16384,
    "exception.type": 512,
    "exception.message": 16384,
    "exception.stacktrace": 65536,
    "code.function.name": 512,
    "thread.name": 128,
}
_MOST_ATTRIBUTES = 64
_LONGEST_LIST = 64
_TRUNCATED = "log.truncated"
_DROPPED = "log.dropped_attributes"

type Entry = dict[str, object]


class LogContractFormatter(logging.Formatter):
    """Formatiert jeden Eintrag als eine Zeile nach log-entry.v1, was auch immer in `extra` steht.

    Zu lange Texte werden gekürzt (`log.truncated` nennt die Felder); was den Vertrag verletzen würde, fällt
    weg und wird gezählt (`log.dropped_attributes`).
    """

    def __init__(self, origin: Entry) -> None:
        super().__init__()
        self._origin = origin

    def format(self, record: logging.LogRecord) -> str:
        """Die Zeile; scheitert das Formatieren selbst, eine Zeile ohne `extra`."""
        try:
            return _line(self._entry(record))
        except Exception:  # noqa: BLE001 — letzter Schutz: lieber eine knappe Zeile als keine
            message = _message(record)[: _LONGEST["message"]]
            return _line({**_head(record), "message": message, **self._origin})

    def _entry(self, record: logging.LogRecord) -> Entry:
        entry: Entry = {
            **_head(record),
            "message": _message(record),
            **self._origin,
            **_code(record),
            **_trace(),
            **_exception(record),
        }
        truncated = _truncate(entry)
        known, attributes, dropped = _sort_extra(record, truncated)
        entry |= known
        attributes = _limit(attributes, truncated, dropped)
        return entry | ({"attributes": attributes} if attributes else {})


def _line(entry: Entry) -> str:
    """Eine Zeile JSON; was sich nicht in UTF-8 ausgeben lässt (einzelne Surrogate), wird zu `?`."""
    return json.dumps(entry, ensure_ascii=False).encode("utf-8", "replace").decode("utf-8")


def _origin(settings: Settings) -> Entry:
    """Name, Version und Umgebung; was fehlt oder der Vertrag verbietet, merkt sich `settings`."""
    name = settings.matching(
        "OTEL_SERVICE_NAME", r"[a-z][a-z0-9-]{0,62}", "up to 63 lowercase letters, digits and -"
    )
    attributes = settings.text("OTEL_RESOURCE_ATTRIBUTES")
    if not attributes:
        return {}
    pairs = (pair.split("=", 1) for pair in attributes.split(",") if "=" in pair)
    resource = {key.strip(): urllib.parse.unquote(value.strip()) for key, value in pairs}
    inner = Settings({f"OTEL_RESOURCE_ATTRIBUTES {key}": value for key, value in resource.items()})
    origin: Entry = {
        "service.name": name,
        "service.version": inner.matching(
            "OTEL_RESOURCE_ATTRIBUTES service.version", r"(?s).{1,64}", "up to 64 characters"
        ),
        "deployment.environment.name": inner.matching(
            "OTEL_RESOURCE_ATTRIBUTES deployment.environment.name",
            r"dev|test|staging|prod",
            "dev, test, staging or prod",
        ),
    }
    settings.adopt(inner)
    return origin


def _head(record: logging.LogRecord) -> Entry:
    text, number = _LEVELS.get(record.levelname, ("INFO", 9))
    time = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
    return {"timestamp": time.replace("+00:00", "Z"), "severity_text": text, "severity_number": number}


def _message(record: logging.LogRecord) -> str:
    """Die Meldung; passen ihre Platzhalter nicht, der Text ohne die Werte."""
    try:
        return record.getMessage() or _EMPTY
    except Exception:  # noqa: BLE001 — ein falscher Logaufruf darf keine Zeile kosten
        return record.msg if isinstance(record.msg, str) and record.msg else _EMPTY


def _code(record: logging.LogRecord) -> Entry:
    code: Entry = {
        "code.function.name": f"{record.module}.{record.funcName}",
        "code.line.number": max(record.lineno, 1),
    }
    return code | ({"thread.name": record.threadName} if record.threadName else {})


def _trace() -> Entry:
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return {}
    return {
        "trace_id": f"{context.trace_id:032x}",
        "span_id": f"{context.span_id:016x}",
        "trace_flags": f"{context.trace_flags:02x}",
    }


def _exception(record: logging.LogRecord) -> Entry:
    if not record.exc_info or record.exc_info[0] is None:
        return {}
    kind, error, stack = record.exc_info
    return {
        "exception.type": f"{kind.__module__}.{kind.__qualname__}",
        "exception.message": str(error),
        "exception.stacktrace": "".join(traceback.format_exception(kind, error, stack)),
    }


def _truncate(entry: Entry) -> list[str]:
    """Kürzt zu lange Texte und nennt ihre Felder."""
    truncated = []
    for field, longest in _LONGEST.items():
        value = entry.get(field)
        if isinstance(value, str) and len(value) > longest:
            entry[field] = value[:longest]
            truncated.append(field)
    return truncated


def _sort_extra(record: logging.LogRecord, truncated: list[str]) -> tuple[Entry, Entry, int]:
    """Felder des Vertrags, eigene Attribute und wie viele Angaben wegfallen; Gekürztes kommt zu
    `truncated`.
    """
    known: Entry = {}
    attributes: Entry = {}
    # Für einen Aufrufstapel ohne Ausnahme hat der Vertrag kein Feld.
    dropped = 1 if record.stack_info else 0
    for name, value in vars(record).items():
        if name in _PYTHON_FIELDS:
            continue
        rule = _CONTRACT_FIELDS.get(name)
        if rule is not None and rule(short := _cut(value, _CUT_FIELDS.get(name))):
            known[name] = short
            truncated += [name] if short != value else []
        elif rule is None and _is_attribute_name(name):
            attributes[name] = _attribute(name, value, truncated)
        else:
            dropped += 1
    return known, attributes, dropped


def _is_attribute_name(name: str) -> bool:
    return name not in _OWN_FIELDS and len(name) <= _NAME_MAX and _NAME.fullmatch(name) is not None


def _cut(value: object, longest: int | None) -> object:
    """Ein Text höchstens so lang wie erlaubt, alles andere unverändert."""
    return value[:longest] if isinstance(value, str) else value


def _attribute(name: str, value: object, truncated: list[str]) -> object:
    """Text, Zahl, Wahrheitswert oder Liste davon; alles andere als Text."""
    if _is_plain(value):
        return value
    if isinstance(value, list | tuple) and len(value) <= _LONGEST_LIST and all(map(_is_plain, value)):
        return list(value)
    text = str(value)
    if len(text) > _LONGEST["message"]:
        truncated.append(f"attributes.{name}")
    return text[: _LONGEST["message"]]


def _is_plain(value: object) -> bool:
    return isinstance(value, bool | int | str) or (isinstance(value, float) and math.isfinite(value))


def _limit(attributes: Entry, truncated: list[str], dropped: int) -> Entry:
    """Höchstens so viele Attribute, wie der Vertrag erlaubt, samt der Angaben über Gekürztes und
    Verworfenes.
    """
    room = _MOST_ATTRIBUTES - 2
    dropped += max(0, len(attributes) - room)
    limited = dict(list(attributes.items())[:room])
    if truncated:
        limited[_TRUNCATED] = truncated
    if dropped:
        limited[_DROPPED] = dropped
    return limited


def configure(level: int = logging.INFO, settings: Settings | None = None) -> None:
    """Der ganze Prozess loggt nach dem Vertrag auf stdout, auch die Ausnahme, die ihn beendet; ersetzt alle
    anderen Handler.

    Mit den gelesenen, noch nicht geprüften `settings` des Service nennt `InvalidSettings` alles Fehlende auf
    einmal. Uvicorn danach mit `log_config=None` starten, sonst setzt es seine eigenen Handler wieder ein.
    """
    reading = Settings(os.environ)
    origin = _origin(reading)
    if reading.valid:
        _install(level, origin)
    everything = settings or Settings({})
    everything.adopt(reading)
    everything.check()


def _install(level: int, origin: Entry) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(LogContractFormatter(origin))
    logging.basicConfig(level=level, handlers=[handler], force=True)
    for name in _QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
    sys.excepthook = _log_the_end


def _log_the_end(kind: type[BaseException], error: BaseException, stack: TracebackType | None) -> None:
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, error, stack)
        return
    logging.getLogger(__name__).critical("the process ends", exc_info=(kind, error, stack))
