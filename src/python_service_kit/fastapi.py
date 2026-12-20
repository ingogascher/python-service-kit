"""FastAPI-Abhängigkeit der Token-Prüfung (Zusatz `[fastapi]`, Vorhaben 036).

Der Service hinterlegt seine `TokenVerifier` beim Einrichten der App in `app.state.verifier`.
"""

from fastapi import HTTPException, Request, status

from python_service_kit.auth import TOKEN_COOKIE, InvalidToken, TokenVerifier, User


def current_user(request: Request) -> User:
    """FastAPI-Abhängigkeit: der Benutzer dieser Anfrage aus dem Cookie `auth_token`, sonst 401."""
    verifier: TokenVerifier = request.app.state.verifier
    try:
        return verifier.verify(request.cookies.get(TOKEN_COOKIE))
    except InvalidToken as error:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "authentication required") from error
