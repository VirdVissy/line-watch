"""initial schema with PostGIS

Revision ID: 0001_initial
Revises:
Create Date: 2026-04-16

"""
from typing import Sequence, Union

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("CREATE EXTENSION IF NOT EXISTS \"uuid-ossp\"")

    venue_category = postgresql.ENUM(
        "bar",
        "club",
        "restaurant",
        "cafe",
        "bakery",
        "music_venue",
        "speakeasy",
        "rooftop",
        name="venue_category",
        create_type=False,
    )
    venue_category.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("handle", sa.String(length=50), nullable=False, unique=True),
        sa.Column("reputation", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("report_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_users_handle", "users", ["handle"])

    op.create_table(
        "venues",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("category", venue_category, nullable=False),
        sa.Column("address", sa.String(length=300)),
        sa.Column("neighborhood", sa.String(length=100)),
        sa.Column("description", sa.Text()),
        sa.Column("capacity", sa.Integer()),
        sa.Column("price_tier", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("popularity_score", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column(
            "location",
            geoalchemy2.types.Geography(
                geometry_type="POINT", srid=4326, from_text="ST_GeogFromText", name="geography"
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_venues_name", "venues", ["name"])
    op.create_index("ix_venues_category", "venues", ["category"])
    op.create_index("ix_venues_neighborhood", "venues", ["neighborhood"])
    op.create_index("ix_venues_location_gix", "venues", ["location"], postgresql_using="gist")

    op.create_table(
        "wait_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "venue_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("venues.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("wait_minutes", sa.Integer(), nullable=False),
        sa.Column("crowd_level", sa.Integer()),
        sa.Column("cover_charge", sa.Float()),
        sa.Column("note", sa.String(length=280)),
        sa.Column(
            "reported_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_wait_reports_venue_id", "wait_reports", ["venue_id"])
    op.create_index("ix_wait_reports_reported_at", "wait_reports", ["reported_at"])
    op.create_index(
        "ix_wait_reports_venue_time", "wait_reports", ["venue_id", "reported_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_wait_reports_venue_time", table_name="wait_reports")
    op.drop_index("ix_wait_reports_reported_at", table_name="wait_reports")
    op.drop_index("ix_wait_reports_venue_id", table_name="wait_reports")
    op.drop_table("wait_reports")

    op.drop_index("ix_venues_location_gix", table_name="venues")
    op.drop_index("ix_venues_neighborhood", table_name="venues")
    op.drop_index("ix_venues_category", table_name="venues")
    op.drop_index("ix_venues_name", table_name="venues")
    op.drop_table("venues")

    op.drop_index("ix_users_handle", table_name="users")
    op.drop_table("users")

    op.execute("DROP TYPE IF EXISTS venue_category")
