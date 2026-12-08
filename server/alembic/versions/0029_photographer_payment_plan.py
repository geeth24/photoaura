"""who shoots a booking, and how it's paid

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-07

A booking can be shot by Kevin at his own rate, and can be paid on a plan
other than 10/40/50: in full, half and half, or custom percents.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: Union[str, None] = "0028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("photographer", sa.String(20), server_default="geeth", nullable=False))
    op.add_column("bookings", sa.Column("payment_plan", sa.String(20), server_default="standard", nullable=False))
    op.add_column("bookings", sa.Column("payment_split", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("bookings", "payment_split")
    op.drop_column("bookings", "payment_plan")
    op.drop_column("bookings", "photographer")
