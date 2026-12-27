"""Logs nach dem Log-Vertrag (`logs/log-entry.v1`, Zusatz `[logs]`): eine JSON-Zeile je Eintrag auf stdout.

Name, Version und Umgebung kommen aus den OTel-Variablen (`OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES`),
Trace und Span aus dem laufenden OTel-Kontext. `configure()` richtet den ganzen Prozess ein, auch Uvicorn
(README).
"""

import logging
from collections.abc import Mapping

# Bibliotheken, die auf INFO jeden Schritt loggen, erst ab WARNING; Uvicorns Zugriffslog nennt sonst
# Query-Strings.

# Was Python an jedem LogRecord setzt; alles andere ist `extra`, vom Service oder von einer Bibliothek.
# `color_message` ist Uvicorns Meldung mit Farben, eine Wiederholung der Meldung.

# Die Regeln des Vertrags für `extra`, von Hand aus log-entry.v1 übernommen; der Vertragstest hält beide
# zusammen.


# Diese Felder setzt nur der Formatter; ein `extra` mit so einem Namen fällt weg.

type Entry = dict[str, object]


class LogContractFormatter(logging.Formatter):
    """Formatiert jeden Eintrag als eine Zeile nach log-entry.v1, was auch immer in `extra` steht.

    Zu lange Texte werden gekürzt (`log.truncated` nennt die Felder); was den Vertrag verletzen würde, fällt
    weg und wird gezählt (`log.dropped_attributes`).
    """

    def __init__(self, env: Mapping[str, str] | None = None) -> None:
        raise NotImplementedError("__init__")

    def format(self, record: logging.LogRecord) -> str:
        """Die Zeile; scheitert das Formatieren selbst, eine Zeile ohne `extra`."""
        raise NotImplementedError("format")


def configure(level: int = logging.INFO) -> None:
    """Der ganze Prozess loggt nach dem Vertrag auf stdout; ersetzt alle anderen Handler.

    Uvicorn danach mit `log_config=None` starten, sonst setzt es seine eigenen Handler wieder ein.
    """
    raise NotImplementedError("configure")
