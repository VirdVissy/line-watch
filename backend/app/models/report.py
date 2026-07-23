import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class WaitReport(Base):
    """Crowdsourced wait time observation for a venue."""

    __tablename__ = "wait_reports"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    venue_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("venues.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )

    wait_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    crowd_level: Mapped[int | None] = mapped_column(Integer)  # 1..5
    cover_charge: Mapped[float | None] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(String(280))
    # Flagged at ingest when the report is wildly inconsistent with the
    # venue's recent consensus (see services.reports.assess_outlier). Stored
    # but excluded from live aggregates, trend signals, and training data.
    is_outlier: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    reported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    venue = relationship("Venue", back_populates="reports")

    __table_args__ = (
        Index("ix_wait_reports_venue_time", "venue_id", "reported_at"),
    )
