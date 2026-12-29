"""Prüfung gegen das Vertrags-Repo in den Tests eines Service (Zusatz `[contracts]`).

`Contracts(Path("schemas"))` liest das Vertrags-Repo, wie es als Submodul im Service liegt: Events,
Datenstrukturen und Logs als JSON Schema, HTTP als OpenAPI 3.1. Jede Prüfung wirft `ContractViolation` und
nennt die Stelle.
"""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from pydantic import BaseModel
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

_LOG_CONTRACT = "logs/log-entry.v1.schema.json"
_UNKNOWN_FIELD = {"additionalProperties", "unevaluatedProperties"}


class ContractViolation(AssertionError):
    """Etwas folgt dem Vertrag nicht, oder der Vertrag kennt es nicht."""


class Sample(BaseModel, frozen=True):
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
        self._root = (repository / "schemas").resolve()
        self._registry: Registry[Any] = Registry(retrieve=_load)  # type: ignore[call-arg]  # attrs-Alias, mypy kennt ihn nicht

    def check_event(self, name: str, body: bytes) -> None:
        """Der Inhalt eines gesendeten Events."""
        self._check(self._event(name).as_uri(), _json(body, f"event {name}"), f"event {name}")

    def check_log_line(self, line: str) -> None:
        """Eine Zeile, die der Service auf stdout geschrieben hat."""
        self._check((self._root / _LOG_CONTRACT).as_uri(), _json(line, "log line"), "log line")

    def check_response(
        self, api: str, method: str, path: str, status: int, media_type: str, body: bytes
    ) -> None:
        """Eine Antwort des Service `api` (`http/<api>.openapi.yaml`); eine ohne Inhalt nennt keinen
        Medientyp. Geprüft wird nur Inhalt in JSON, für den der Vertrag ein Schema hat.
        """
        what = f"{method} {path} {status}"
        file = self._existing(self._root / "http" / f"{api}.openapi.yaml", f"API {api}")
        response, place = self._response(file, method.lower(), path, str(status), what)
        content = response.get("content", {})
        if content or body:
            self._check_content(content, place, media_type, body, what)

    def check_request(self, api: str, method: str, path: str, media_type: str, body: bytes) -> None:
        """Eine Anfrage an den Service `api`, etwa in einem Ersatz für ihn; `path` ohne die Adresse des
        Servers. Geprüft wird nur Inhalt in JSON, für den der Vertrag ein Schema hat.
        """
        what = f"{method} {path}"
        file = self._existing(self._root / "http" / f"{api}.openapi.yaml", f"API {api}")
        operation, place = self._operation(file, method.lower(), path, what)
        asked = operation.get("requestBody", {})
        if not body and not asked.get("required", False):
            return
        self._check_content(asked.get("content", {}), f"{place}/requestBody", media_type, body, what)

    def samples(self, event: str) -> list[Sample]:
        """Alle Beispiele und Gegenbeispiele des Events; fehlt eine der beiden Arten, scheitert der Test."""
        schema = self._event(event)
        examples = sorted(
            {*schema.parent.glob(f"{event}.example.json"), *schema.parent.glob(f"{event}.example-*.json")}
        )
        prefix = f"{event}.counterexample-"
        counterexamples = sorted(schema.parent.glob(f"{prefix}*.json"), key=lambda path: path.stem)
        if not examples or not counterexamples:
            raise ContractViolation(
                f"event {event}: the contract has no {'counter' if examples else ''}examples"
            )
        return [Sample(body=path.read_bytes(), accepted=True) for path in examples] + [
            Sample(
                body=path.read_bytes(),
                accepted=self._only_unknown_fields(schema, path),
                reason=path.stem.removeprefix(prefix),
            )
            for path in counterexamples
        ]

    def _check_content(
        self, content: dict[str, Any], place: str, media_type: str, body: bytes, what: str
    ) -> None:
        media_type = media_type.partition(";")[0].strip()
        if media_type not in content:
            raise ContractViolation(f"{what}: the contract does not know the media type {media_type!r}")
        if "schema" in content[media_type] and _is_json(media_type):
            self._check(f"{place}/content/{_escape(media_type)}/schema", _json(body, what), what)

    def _only_unknown_fields(self, schema: Path, path: Path) -> bool:
        errors = list(self._errors(schema.as_uri(), json.loads(path.read_bytes())))
        return bool(errors) and all(map(_is_unknown_field, errors))

    def _event(self, name: str) -> Path:
        return self._existing(self._root / "events" / f"{name}.schema.json", f"event {name}")

    @staticmethod
    def _existing(path: Path, what: str) -> Path:
        if not path.is_file():
            raise ContractViolation(f"{what}: not in the contract ({path.name} is missing)")
        return path

    @staticmethod
    def _operation(file: Path, method: str, path: str, what: str) -> tuple[dict[str, Any], str]:
        """Der Weg im Vertrag und seine Adresse."""
        paths = _read(file)["paths"]
        template = next((known for known in sorted(paths, key=_placeholders) if _matches(known, path)), None)
        if template is None or method not in paths[template]:
            raise ContractViolation(f"{what}: the contract does not know the way")
        return paths[template][method], f"{file.as_uri()}#/paths/{_escape(template)}/{method}"

    def _response(
        self, file: Path, method: str, path: str, status: str, what: str
    ) -> tuple[dict[str, Any], str]:
        """Die Antwort im Vertrag und ihre Adresse; ein Verweis auf `components` ist aufgelöst."""
        operation, way = self._operation(file, method, path, what)
        responses = operation["responses"]
        known = next((key for key in (status, f"{status[0]}XX", "default") if key in responses), None)
        if known is None:
            raise ContractViolation(f"{what}: the contract does not know the status")
        reference = responses[known].get("$ref")
        if reference is None:
            return responses[known], f"{way}/responses/{known}"
        resolved = self._registry.resolver(file.as_uri()).lookup(reference)
        return resolved.contents, urljoin(file.as_uri(), reference)

    def _check(self, schema: str, value: object, what: str) -> None:
        for error in self._errors(schema, value):
            raise ContractViolation(f"{what}: {error.json_path}: {error.message}")

    def _errors(self, schema: str, value: object) -> Iterator[ValidationError]:
        validator = Draft202012Validator(
            {"$ref": schema}, registry=self._registry, format_checker=Draft202012Validator.FORMAT_CHECKER
        )
        return validator.iter_errors(value)


def _is_unknown_field(error: ValidationError) -> bool:
    """Ob nur ein unbekanntes Feld stört; bei `anyOf` und `oneOf` genügt das in einer der Möglichkeiten."""
    if error.validator in _UNKNOWN_FIELD and error.validator_value is False:
        return True
    branches: dict[object, list[ValidationError]] = {}
    for inner in error.context or ():
        branches.setdefault(inner.schema_path[0], []).append(inner)
    return any(all(map(_is_unknown_field, branch)) for branch in branches.values())


def _load(uri: str) -> Resource[Any]:
    """Eine Datei des Vertrags-Repos, damit auch ein Verweis auf eine zweite Datei gilt.

    Ihr `$id` ist nur der eigene Dateiname; ohne ihn zählt die Adresse der Datei.
    """
    contents = _read(Path(unquote(urlsplit(uri).path)))
    contents.pop("$id", None)
    return Resource.from_contents(contents, default_specification=DRAFT202012)


def _read(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    contents: dict[str, Any] = (
        _text_keys(yaml.safe_load(text)) if path.suffix == ".yaml" else json.loads(text)
    )
    return contents


def _text_keys(value: Any) -> Any:
    """Dasselbe mit jedem Schlüssel als Text: YAML liest einen Status ohne Anführungszeichen als Zahl."""
    if isinstance(value, dict):
        return {str(key): _text_keys(inner) for key, inner in value.items()}
    return [_text_keys(inner) for inner in value] if isinstance(value, list) else value


def _json(text: str | bytes, what: str) -> object:
    try:
        return json.loads(text)
    except ValueError as error:
        raise ContractViolation(f"{what}: not JSON") from error


def _is_json(media_type: str) -> bool:
    return media_type == "application/json" or media_type.endswith("+json")


def _escape(step: str) -> str:
    """Ein Schritt eines JSON Pointer in einer Adresse."""
    return step.replace("~", "~0").replace("/", "~1").replace("{", "%7B").replace("}", "%7D")


def _placeholders(template: str) -> int:
    return template.count("{")


def _matches(template: str, path: str) -> bool:
    """Ob der Pfad zur Vorlage passt; ein Platzhalter steht für einen Abschnitt."""
    pattern = "".join(
        "[^/]+" if part.startswith("{") else re.escape(part) for part in re.split(r"(\{[^}]*\})", template)
    )
    return re.fullmatch(pattern, path.partition("?")[0]) is not None
