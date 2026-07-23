from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class WaitReportCreate(BaseModel):
    venue_id: uuid.UUID
    wait_minutes: int = Field(ge=0, le=240)
    crowd_level: Optional[int] = Field(default=None, ge=1, le=5)
    cover_charge: Optional[float] = Field(default=None, ge=0)
    note: Optional[str] = Field(default=None, max_length=280)
    user_handle: Optional[str] = Field(default=None, max_length=50)


class WaitReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    venue_id: uuid.UUID
    wait_minutes: int
    crowd_level: Optional[int]
    cover_charge: Optional[float]
    note: Optional[str]
    reported_at: datetime
    user_handle: Optional[str] = None
    # True when the report was flagged as inconsistent with recent consensus;
    # stored and shown, but excluded from live aggregates and training.
    is_outlier: bool = False


class ReportListResponse(BaseModel):
    items: List[WaitReportOut]
    count: int
