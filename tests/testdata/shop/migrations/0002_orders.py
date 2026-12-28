"""What they order; the table of the import is no longer needed."""

import sqlalchemy as sa
from alembic import op

revision = "0002_orders"
down_revision = "0009_customers"


def upgrade() -> None:
    op.drop_table("customer_import")
    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("ordered_at", sa.DateTime(timezone=True), nullable=False),
    )
