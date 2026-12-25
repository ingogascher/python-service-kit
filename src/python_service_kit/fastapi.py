"""FastAPI-Abhängigkeiten der Token-Prüfung (Zusatz `[fastapi]`, Vorhaben 036 und 055).

Der Service hinterlegt seine `TokenVerifier` beim Einrichten der App in `app.state.verifier`.
"""

from collections.abc import Callable

from fastapi import Request

from python_service_kit.auth import User


def current_user(request: Request) -> User:
    """FastAPI-Abhängigkeit: der Benutzer dieser Anfrage aus dem Header `Authorization: Bearer`."""
    raise NotImplementedError


def require_roles(*roles: str) -> Callable[[Request], User]:
    """FastAPI-Abhängigkeit für einen Weg, den nur diese Rollen aufrufen dürfen; liefert den Benutzer."""

    def user_with_role(request: Request) -> User:
        raise NotImplementedError

    return user_with_role
