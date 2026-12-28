"""Liest die HTTP-Wege eines Service aus seiner FastAPI-App: Sie wird geladen, nie gestartet."""

import importlib
import inspect
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts
from pydantic import BaseModel

from python_service_kit.fastapi import RequiredRoles, current_user
from python_service_kit.overview.errors import OverviewError

# Der Health-Endpunkt jedes Service aus my-claude-template.
HEALTH_PATH = "/healthz"
SIGNED_IN = "angemeldet"
NO_OWN_CHECK = "ohne eigene Prüfung"


class Route(BaseModel, frozen=True):
    """Ein Weg: Methode, vollständiger Pfad, Zugang und das Modul, in dem seine Funktion steht."""

    method: str
    path: str
    access: str
    module: str


def read_routes(source_root: Path, app: str) -> list[Route]:
    """Die Wege der App `modul:name` in der Reihenfolge ihrer Registrierung, ohne den Health-Endpunkt.

    Gemountete Anwendungen und WebSockets haben keine Methode und fehlen.
    """
    _make_importable(source_root)
    return [
        Route(
            method=method,
            path=context.path_format,
            access=_access(context),
            module=context.endpoint.__module__,
        )
        for context in iter_route_contexts(_load_app(app).routes)
        if context.methods and context.path_format and context.path_format != HEALTH_PATH
        for method in _own_methods(context.methods)
    ]


def _make_importable(source_root: Path) -> None:
    """Macht die Module des Service bis zum Ende des Prozesses ladbar, ohne Bytecode ins Repo zu schreiben."""
    sys.path.insert(0, str(source_root))
    sys.dont_write_bytecode = True


def _load_app(app: str) -> FastAPI:
    module, _, name = app.partition(":")
    try:
        loaded = getattr(importlib.import_module(module), name)
        built = loaded if isinstance(loaded, FastAPI) else _call_with_stand_ins(loaded)
    except Exception as error:
        raise OverviewError(
            f"übersicht: die App „{app}“ lädt nicht ({type(error).__name__}: {error}) — `app` "
            "unter [tool.python-service-kit.overview] nennt die App oder die Funktion, die sie baut"
        ) from error
    if not isinstance(built, FastAPI):
        raise OverviewError(f"übersicht: „{app}“ ist keine FastAPI-App und baut keine")
    return built


def _call_with_stand_ins(build: Callable[..., Any]) -> Any:
    """Baut die App mit Platzhaltern für ihre Zutaten (Token-Prüfung, Datenbank …): Nur die Wege zählen."""
    parameters = inspect.signature(build).parameters.values()
    required = [
        p for p in parameters if p.default is p.empty and p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)
    ]
    return build(**{p.name: MagicMock() for p in required})


def _own_methods(methods: set[str]) -> list[str]:
    """Die Methoden ohne das HEAD, das Starlette zu GET ergänzt."""
    return sorted(methods - {"HEAD"}) if "GET" in methods else sorted(methods)


def _access(context: Any) -> str:
    """Was der Weg über das Kit verlangt, auch über seinen Router oder eine andere Abhängigkeit."""
    calls = list(_dependency_calls(getattr(context, "dependant", None)))
    required = [call.roles for call in calls if isinstance(call, RequiredRoles)]
    if required:
        return ", ".join(role for role in required[0] if all(role in roles for roles in required))
    return SIGNED_IN if current_user in calls else NO_OWN_CHECK


def _dependency_calls(dependant: Dependant | None) -> Iterator[Callable[..., Any] | None]:
    for dependency in dependant.dependencies if dependant else ():
        yield dependency.call
        yield from _dependency_calls(dependency)
