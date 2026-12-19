"""FastAPI-Abhängigkeit der Token-Prüfung (Zusatz `[fastapi]`, Vorhaben 036)."""

from fastapi import Request

from python_service_kit.auth import User


def current_user(request: Request) -> User:
    """FastAPI-Abhängigkeit: der Benutzer dieser Anfrage, sonst 401."""
    raise NotImplementedError
