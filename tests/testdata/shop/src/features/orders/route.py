"""The routes of the orders."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from shared.database import Orders

from python_service_kit.auth import User
from python_service_kit.fastapi import current_user, require_roles

ORDER_PLACED = "order.placed.v1"
BY_ID = "/{order_id}"

router = APIRouter(prefix="/orders")


# overview:data
class Order(BaseModel):
    """An order as the client sends it."""

    article: str
    amount: int | None = None


@router.get("")
def list_orders(user: Annotated[User, Depends(current_user)]) -> list[str]:
    return Orders().of_customer(user.id)


@router.delete(BY_ID)
def cancel_order(order_id: str, _: Annotated[User, Depends(require_roles("admin"))]) -> str:
    Orders().cancel(order_id)
    return ORDER_PLACED
