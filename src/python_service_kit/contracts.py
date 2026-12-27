"""Prüfung gegen das Vertrags-Repo in den Tests eines Service (Zusatz `[contracts]`).

`Contracts(Path("schemas"))` liest das Vertrags-Repo, wie es als Submodul im Service liegt: Events,
Datenstrukturen und Logs als JSON Schema, HTTP als OpenAPI 3.1. Jede Prüfung wirft `ContractViolation` und
nennt die Stelle.
"""

from dataclasses import dataclass
from pathlib import Path


class ContractViolation(AssertionError):
    """Etwas folgt dem Vertrag nicht, oder der Vertrag kennt es nicht."""


@dataclass(frozen=True)
class Sample:
    """Ein Beispiel oder Gegenbeispiel eines Events.

    `accepted`: Der Empfänger verarbeitet es; so auch ein Gegenbeispiel, das nur ein unbekanntes Feld zu viel
    hat.
    `reason` ist der Grund aus dem Dateinamen des Gegenbeispiels.
    """

    body: bytes
    accepted: bool
    reason: str | None = None


class Contracts:
    """Die Verträge aus einem Vertrags-Repo."""

    def __init__(self, repository: Path) -> None:
        raise NotImplementedError("__init__")

    def check_event(self, name: str, body: bytes) -> None:
        """Der Inhalt eines gesendeten Events."""
        raise NotImplementedError("check_event")

    def check_log_line(self, line: str) -> None:
        """Eine Zeile, die der Service auf stdout geschrieben hat."""
        raise NotImplementedError("check_log_line")

    def check_response(
        self, api: str, method: str, path: str, status: int, media_type: str, body: bytes
    ) -> None:
        """Eine Antwort des Service `api` (`http/<api>.openapi.yaml`); eine ohne Inhalt nennt keinen
        Medientyp.
        """
        raise NotImplementedError("check_response")

    def samples(self, event: str) -> list[Sample]:
        """Alle Beispiele und Gegenbeispiele des Events; fehlt eine der beiden Arten, scheitert der Test."""
        raise NotImplementedError("samples")
