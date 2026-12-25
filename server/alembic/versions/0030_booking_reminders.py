"""automatic booking reminders

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-24

One row per reminder, claimed before it's sent so a client never gets the same
one twice, and a switch to keep a booking quiet.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: Union[str, None] = "0029"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("reminders_off", sa.Boolean(), server_default="false", nullable=False))
    op.create_table(
        "booking_reminders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column("claimed_at", sa.TIMESTAMP(), nullable=False),
        sa.Column("sent_at", sa.TIMESTAMP(), nullable=True),
        sa.UniqueConstraint("booking_id", "key", name="uq_booking_reminder"),
    )


def downgrade() -> None:
    op.drop_table("booking_reminders")
    op.drop_column("bookings", "reminders_off")
