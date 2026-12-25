"""private calendar links

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-24

The secret part of each calendar link, kept so it can be shown again and reset.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: Union[str, None] = "0030"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "calendar_feeds",
        sa.Column("key", sa.String(20), primary_key=True),
        sa.Column("token", sa.String(64), nullable=False, unique=True),
    )


def downgrade() -> None:
    op.drop_table("calendar_feeds")
