"""`GET /healthz` für einen Service mit FastAPI (Zusatz `[fastapi]`)."""

from collections.abc import Callable

from fastapi import APIRouter, Response, status


def health_router(is_healthy: Callable[[], bool] = lambda: True) -> APIRouter:
    """Der Weg `/healthz`: 200, wenn `is_healthy` ja sagt, sonst 503; ohne Prüfung gesund, sobald der Service
    läuft.
    """
    router = APIRouter()

    @router.get("/healthz")
    def healthz() -> Response:
        healthy = is_healthy()
        return Response(status_code=status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE)

    return router
