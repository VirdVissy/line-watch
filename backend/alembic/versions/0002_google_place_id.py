"""add google_place_id to venues

Revision ID: 0002_google_place_id
Revises: 0001_initial
Create Date: 2026-04-17

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_google_place_id"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "venues",
        sa.Column("google_place_id", sa.String(length=128), nullable=True),
    )
    op.create_index(
        "ix_venues_google_place_id",
        "venues",
        ["google_place_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_venues_google_place_id", table_name="venues")
    op.drop_column("venues", "google_place_id")
