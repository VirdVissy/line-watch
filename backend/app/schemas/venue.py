from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict

from app.models.venue import VenueCategory


class VenueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    category: VenueCategory
    address: Optional[str]
    neighborhood: Optional[str]
    description: Optional[str]
    capacity: Optional[int]
    price_tier: int
    popularity_score: float
    lat: float
    lng: float


class VenueWithLive(VenueOut):
    live_wait_minutes: Optional[float] = None
    live_report_count: int = 0
    last_report_at: Optional[datetime] = None
    distance_m: Optional[float] = None
    predicted_wait_minutes: Optional[float] = None
    trend: Optional[str] = None  # "rising" | "falling" | "steady" | None


class Center(BaseModel):
    lat: float
    lng: float


class VenueListResponse(BaseModel):
    items: List[VenueWithLive]
    count: int
    center: Center
    radius_m: int
