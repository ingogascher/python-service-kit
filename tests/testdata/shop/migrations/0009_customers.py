"""The people who order. The first of the chain, although its file is named like a later one."""

import sqlalchemy as sa
from alembic import op

revision = "0009_customers"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("mail", sa.Text(), nullable=False, unique=True),
    )
    op.create_table("customer_import", sa.Column("mail", sa.Text(), primary_key=True))
