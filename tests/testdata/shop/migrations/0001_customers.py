"""The people who order."""

import sqlalchemy as sa
from alembic import op

revision = "0001_customers"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("mail", sa.Text(), nullable=False, unique=True),
    )
