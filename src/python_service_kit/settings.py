"""Einstellungen eines Service aus Umgebungsvariablen: alle Fehler auf einmal, nie mit ihrem Wert."""

import re
from collections.abc import Mapping
from datetime import timedelta
from urllib.parse import urlsplit

_DURATION = re.compile(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h))+")
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")
_SECONDS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}


TEST = "test"


def environments(env: Mapping[str, str]) -> set[str]:
    """Jede Umgebung, die `DEPLOYMENT_ENVIRONMENT_NAME` und `OTEL_RESOURCE_ATTRIBUTES` nennen: genau eine,
    außer sie widersprechen sich. Fehlt die erste Angabe, ist die leere dabei.
    """
    named = {env.get("DEPLOYMENT_ENVIRONMENT_NAME", "")}
    for pair in env.get("OTEL_RESOURCE_ATTRIBUTES", "").split(","):
        key, _, value = pair.partition("=")
        if key.strip() == "deployment.environment.name":
            named.add(value.strip())
    return named


class InvalidSettings(Exception):
    """Einstellungen fehlen oder sind ungültig; die Meldung nennt jede Variable, nie ihren Wert."""


class Settings:
    """Liest Einstellungen und merkt sich jeden Fehler; `check` wirft, wenn es welche gibt.

    Erst alles lesen, dann `check` aufrufen: Bis dahin steht für eine fehlerhafte Einstellung ein leerer Wert.
    """

    def __init__(self, env: Mapping[str, str]) -> None:
        self._env = env
        self._problems: list[str] = []

    def text(self, name: str, default: str | None = None) -> str:
        """Der Wert; fehlt er oder ist er leer, die Vorgabe. Ohne Vorgabe ist er nötig."""
        value = self._env.get(name, "")
        if value:
            return value
        if default is None:
            self._problems.append(f"{name} (missing)")
        return default or ""

    def matching(self, name: str, pattern: str, want: str, default: str | None = None) -> str:
        """Ein Wert, der ganz auf den Ausdruck passt; `want` sagt in der Meldung, was erlaubt ist. Ohne
        Vorgabe ist er nötig.
        """
        value = self.text(name, default)
        if value and not re.fullmatch(pattern, value):
            self._problems.append(f"{name} (want {want})")
        return value

    def duration(self, name: str, default: timedelta | None = None) -> timedelta:
        """Eine positive Dauer wie `5s`, `1h30m` oder `500ms`."""
        value = self.text(name, "" if default is not None else None)
        if not value:
            return default or timedelta()
        seconds = sum(float(number) * _SECONDS[unit] for number, unit in _DURATION_PART.findall(value))
        if not _DURATION.fullmatch(value) or seconds <= 0:
            self._problems.append(f"{name} (want a positive duration such as 5s)")
            return timedelta()
        return timedelta(seconds=seconds)

    def address(self, name: str, *schemes: str, default: str | None = None) -> str:
        """Eine Adresse mit einem dieser Schemata ohne `?…` und ohne Zugangsdaten: die stehen in eigenen
        Variablen. Ohne Vorgabe ist sie nötig.
        """
        value = self.text(name, default)
        if value and not _is_plain_address(value, schemes):
            self._problems.append(f"{name} (want {schemes[0]}://host… without user, password and query)")
        return value

    def only_in_test(self, name: str) -> None:
        """Merkt sich einen Fehler, wenn die Umgebung nicht `test` ist: Diese Einstellung gilt nur dort."""
        if environments(self._env) != {TEST}:
            self._problems.append(f"{name} (only in the environment {TEST})")

    @property
    def valid(self) -> bool:
        """Ob bisher alles Gelesene da und gültig ist."""
        return not self._problems

    def adopt(self, other: Settings) -> None:
        """Übernimmt die Fehler einer anderen Lesung, damit `check` alle zusammen nennt."""
        self._problems += other._problems

    def check(self) -> None:
        """Wirft `InvalidSettings`, wenn eine gelesene Einstellung fehlt oder ungültig ist."""
        if self._problems:
            raise InvalidSettings("missing or invalid settings: " + ", ".join(self._problems))


def _is_plain_address(value: str, schemes: tuple[str, ...]) -> bool:
    try:
        parts = urlsplit(value)
        _ = parts.port  # wirft bei einem ungültigen Port
    except ValueError:
        return False
    return parts.scheme in schemes and bool(parts.hostname) and "@" not in parts.netloc and not parts.query
