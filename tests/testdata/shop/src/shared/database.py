"""Access to the service's own database."""

import os
from uuid import UUID

from sqlalchemy import create_engine, delete, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
    pass


class OrderRow(Base):
    __tablename__ = "orders"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    customer_id: Mapped[UUID]


class CustomerRow(Base):
    __tablename__ = "customers"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    mail: Mapped[str]


class Orders:
    """The orders of all customers."""

    def of_customer(self, customer: str) -> list[str]:
        with Session(create_engine(os.environ["DATABASE_URL"])) as session:
            found = session.scalars(select(OrderRow.id).where(OrderRow.customer_id == UUID(customer)))
            return [str(order) for order in found]

    def cancel(self, order: str) -> None:
        with Session(create_engine(os.environ["DATABASE_URL"])) as session, session.begin():
            session.execute(delete(OrderRow).where(OrderRow.id == UUID(order)))


class Customers:
    """Everybody who has ordered."""

    def count(self) -> int:
        with Session(create_engine(os.environ["DATABASE_URL"])) as session:
            return session.scalars(select(func.count()).select_from(CustomerRow)).one()
