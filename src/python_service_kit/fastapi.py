"""FastAPI-Abhängigkeiten der Token-Prüfung (Zusatz `[fastapi]`, Vorhaben 036 und 055).

Der Service hinterlegt seine `TokenVerifier` beim Einrichten der App in `app.state.verifier`.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from python_service_kit.auth import InvalidToken, KeysUnavailable, TokenVerifier, User

# Ohne eigene Antwort (auto_error): fehlt das Token, antwortet current_user wie bei jedem ungültigen.
_bearer = HTTPBearer(bearerFormat="JWT", auto_error=False)


def current_user(
    request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> User:
    """FastAPI-Abhängigkeit: der Benutzer dieser Anfrage aus dem Header `Authorization: Bearer`.

    Sonst 401; 503, solange kein Schlüssel des Auth-Service bekannt ist.
    """
    verifier: TokenVerifier = request.app.state.verifier
    try:
        return verifier.verify(credentials.credentials if credentials else None)
    except InvalidToken as error:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required") from error
    except KeysUnavailable as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "token keys unavailable") from error


class RequiredRoles(BaseModel, frozen=True):
    """Die Abhängigkeit, die `require_roles` liefert; die Übersicht liest ihre Rollen."""

    roles: tuple[str, ...]

    def __call__(self, user: Annotated[User, Depends(current_user)]) -> User:
        """Der Benutzer, wenn er eine der Rollen hat, sonst 403."""
        if user.role not in self.roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "role not allowed")
        return user


def require_roles(*roles: str) -> RequiredRoles:
    """FastAPI-Abhängigkeit für einen Weg nur für diese Rollen; liefert den Benutzer, sonst 403."""
    return RequiredRoles(roles=roles)
