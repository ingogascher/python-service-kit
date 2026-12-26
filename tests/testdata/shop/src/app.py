"""Assembles the slices into one application."""

from fastapi import FastAPI
from features.orders.route import router as orders_router
from features.reports.route import router as reports_router
from shared.health import router as health_router

from python_service_kit.auth import TokenVerifier


def create_app(verifier: TokenVerifier) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.verifier = verifier
    app.include_router(health_router)
    app.include_router(orders_router, prefix="/shop")
    app.include_router(reports_router, prefix="/shop")
    return app
