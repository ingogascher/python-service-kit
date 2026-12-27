"""`GET /healthz` für einen Service mit FastAPI (Zusatz `[fastapi]`)."""

from collections.abc import Callable

from fastapi import APIRouter


def health_router(is_healthy: Callable[[], bool] = lambda: True) -> APIRouter:
    """Der Weg `/healthz`: 200, wenn `is_healthy` ja sagt, sonst 503; ohne Prüfung gesund, sobald der Service
    läuft.
    """
    raise NotImplementedError("health_router")
