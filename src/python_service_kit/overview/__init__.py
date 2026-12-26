"""Übersicht eines Python-Service unter `docs/overview/` (Zusatz `[overview]`, Vorhaben 054).

Aufbau, Texte und Marken wie der Generator der Go-Services (`overview` in go-service-kit): Die Übersicht des
Haupt-Repos liest beide gleich.
"""

from python_service_kit.overview.errors import OverviewError
from python_service_kit.overview.generator import check, generate

__all__ = ["OverviewError", "check", "generate"]
