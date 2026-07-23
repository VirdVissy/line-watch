from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel


class HourlyPrediction(BaseModel):
    timestamp: datetime
    hour_offset: int
    predicted_wait_minutes: float
    p10_wait_minutes: Optional[float] = None
    p90_wait_minutes: Optional[float] = None


class HistoricalHourlyActual(BaseModel):
    timestamp: datetime
    hour_offset: int
    avg_wait_minutes: float
    report_count: int


class PredictionResponse(BaseModel):
    venue_id: uuid.UUID
    venue_name: str
    generated_at: datetime
    horizon_hours: int
    model_version: str
    now_predicted_wait_minutes: float
    now_p10: Optional[float] = None
    now_p90: Optional[float] = None
    hourly: List[HourlyPrediction]
    historical_24h: List[HistoricalHourlyActual] = []
    feature_summary: dict
