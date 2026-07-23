import enum
import uuid
from datetime import datetime

from geoalchemy2 import Geography
from sqlalchemy import (
    DateTime,
    Enum,
    Float,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class VenueCategory(str, enum.Enum):
    bar = "bar"
    club = "club"
    restaurant = "restaurant"
    cafe = "cafe"
    bakery = "bakery"
    music_venue = "music_venue"
    speakeasy = "speakeasy"
    rooftop = "rooftop"


class Venue(Base):
    __tablename__ = "venues"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    category: Mapped[VenueCategory] = mapped_column(
        Enum(VenueCategory, name="venue_category"), nullable=False, index=True
    )
    google_place_id: Mapped[str | None] = mapped_column(
        String(128), unique=True, index=True, nullable=True
    )
    address: Mapped[str | None] = mapped_column(String(300))
    neighborhood: Mapped[str | None] = mapped_column(String(100), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    capacity: Mapped[int | None] = mapped_column(Integer)
    price_tier: Mapped[int] = mapped_column(Integer, default=2)  # 1..4
    popularity_score: Mapped[float] = mapped_column(Float, default=0.5)  # 0..1 prior

    location: Mapped[object] = mapped_column(
        Geography(geometry_type="POINT", srid=4326), nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    reports = relationship("WaitReport", back_populates="venue", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_venues_location_gix", "location", postgresql_using="gist"),
    )
