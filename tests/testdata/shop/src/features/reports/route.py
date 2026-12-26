"""The route of the reports."""

from fastapi import APIRouter
from shared import statistics

router = APIRouter()


@router.get("/reports/daily")
def daily() -> list[str]:
    return statistics.customers_of_today()
