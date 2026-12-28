"""Liest die Verträge eines Service (`schemas/`): Beschreibungen seiner Wege, seine Events und ihre Felder."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from python_service_kit.overview.errors import OverviewError

CONTRACTS = Path("schemas/schemas")
OPERATIONS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})


class Field(BaseModel, frozen=True):
    """Ein Feld eines Events."""

    name: str
    type: str
    is_required: bool


class Event(BaseModel, frozen=True):
    """Ein Event, das der Service sendet oder empfängt; `fields` ist None ohne Schema im Vertrag."""

    name: str
    is_sent: bool
    fields: tuple[Field, ...] | None

    @property
    def direction(self) -> str:
        """Die Richtung, wie die Übersicht sie nennt."""
        return "gesendet" if self.is_sent else "empfangen"


def route_descriptions(root: Path, service: str) -> dict[tuple[str, str], str]:
    """Zu Methode und Pfad der Text aus dem OpenAPI-Vertrag des Service (`summary`, sonst `description`)."""
    contract = _load(root / CONTRACTS / "http" / f"{service}.openapi.yaml", yaml.safe_load) or {}
    return {
        (method.upper(), path): " ".join(str(op.get("summary") or op.get("description") or "").split())
        for path, item in (contract.get("paths") or {}).items()
        for method, op in item.items()
        if method in OPERATIONS
    }


def service_events(root: Path, service: str) -> list[Event]:
    """Die Events, die der Service laut Registry sendet und empfängt, nach Namen."""
    registry = _load(root / CONTRACTS / "event-registry.yaml", yaml.safe_load) or {}
    events = []
    for name, entry in sorted((registry.get("events") or {}).items()):
        if entry.get("publisher") == service:
            events.append(Event(name=name, is_sent=True, fields=_fields(root, name)))
        if service in (entry.get("consumers") or []):
            events.append(Event(name=name, is_sent=False, fields=_fields(root, name)))
    return events


def _fields(root: Path, event: str) -> tuple[Field, ...] | None:
    """Die Felder der obersten Ebene aus dem JSON-Schema des Events."""
    schema = _load(root / CONTRACTS / "events" / f"{event}.schema.json", json.loads)
    if schema is None:
        return None
    required = schema.get("required", [])
    return tuple(
        Field(name=name, type=_type_text(prop), is_required=name in required)
        for name, prop in sorted(schema.get("properties", {}).items())
    )


def _type_text(prop: dict[str, Any]) -> str:
    """Der Typ eines Felds: „string (uuid)“, „null | string“ oder der Verweis auf ein anderes Schema."""
    kind = prop.get("type", "")
    text = " | ".join(sorted(kind)) if isinstance(kind, list) else str(kind)
    if "format" in prop:
        text = f"{text} ({prop['format']})"
    return text or str(prop.get("$ref", ""))


def _load(file: Path, parse: Callable[[str], Any]) -> Any:
    """Der Inhalt einer Vertragsdatei; None, wenn es sie nicht gibt."""
    if not file.exists():
        return None
    try:
        return parse(file.read_text(encoding="utf-8"))
    except (yaml.YAMLError, json.JSONDecodeError) as error:
        raise OverviewError(f"übersicht: {file} nicht lesbar: {error}") from error
