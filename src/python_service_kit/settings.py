"""Einstellungen eines Service aus Umgebungsvariablen: alle Fehler auf einmal, nie mit ihrem Wert."""

from collections.abc import Mapping
from datetime import timedelta


class InvalidSettings(Exception):
    """Einstellungen fehlen oder sind ungültig; die Meldung nennt jede Variable, nie ihren Wert."""


class Settings:
    """Liest Einstellungen und merkt sich jeden Fehler; `check` wirft, wenn es welche gibt.

    Erst alles lesen, dann `check` aufrufen: Bis dahin steht für eine fehlerhafte Einstellung ein leerer Wert.
    """

    def __init__(self, env: Mapping[str, str]) -> None:
        raise NotImplementedError("__init__")

    def text(self, name: str, default: str | None = None) -> str:
        """Der Wert; fehlt er oder ist er leer, die Vorgabe. Ohne Vorgabe ist er nötig."""
        raise NotImplementedError("text")

    def duration(self, name: str, default: timedelta | None = None) -> timedelta:
        """Eine positive Dauer wie `5s`, `1h30m` oder `500ms`."""
        raise NotImplementedError("duration")

    def address(self, name: str, *schemes: str) -> str:
        """Eine Adresse mit einem dieser Schemata und ohne Zugangsdaten: die stehen in eigenen Variablen."""
        raise NotImplementedError("address")

    def check(self) -> None:
        """Wirft `InvalidSettings`, wenn eine gelesene Einstellung fehlt oder ungültig ist."""
        raise NotImplementedError("check")
