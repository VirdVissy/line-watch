"""add is_outlier flag to wait_reports

Revision ID: 0003_report_outlier
Revises: 0002_google_place_id
Create Date: 2026-07-22

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_report_outlier"
down_revision: Union[str, None] = "0002_google_place_id"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "wait_reports",
        sa.Column("is_outlier", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("wait_reports", "is_outlier")
