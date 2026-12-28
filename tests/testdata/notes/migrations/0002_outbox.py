"""Wartende Events, wie python_service_kit.messaging.outbox sie verlangt."""

import sqlalchemy as sa
from alembic import op

revision = "0002_outbox"
down_revision = "0001_note"


def upgrade() -> None:
    op.create_table(
        "event_outbox",
        sa.Column("position", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", sa.JSON(), nullable=False),
        sa.Column("trace", sa.JSON(), nullable=False),
    )
    sender = op.create_table("event_outbox_sender", sa.Column("id", sa.Integer(), primary_key=True))
    op.bulk_insert(sender, [{"id": 1}])
