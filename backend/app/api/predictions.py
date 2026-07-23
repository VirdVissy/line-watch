# Keep runtime annotations in API routers (no `from __future__ import
# annotations`): see app/api/reports.py for the slowapi failure mode.
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.logging import get_logger
from app.ml.features import VenueContext
from app.ml.predictor import get_predictor
from app.schemas.prediction import (
    HistoricalHourlyActual,
    HourlyPrediction,
    PredictionResponse,
)
from app.services.cache import get_cache
from app.services.geo import fetch_venue_with_live

router = APIRouter(prefix="/predictions", tags=["predictions"])
log = get_logger(__name__)


def _load_recent_reports(
    db: Session, venue_id: uuid.UUID, hours: int = 6
) -> list[tuple[datetime, int]]:
    rows = db.execute(
        text(
            """
            SELECT reported_at, wait_minutes
            FROM wait_reports
            WHERE venue_id = :venue_id
              AND reported_at >= NOW() - (:hours || ' hours')::interval
              AND NOT is_outlier
            ORDER BY reported_at ASC
            """
        ),
        {"venue_id": venue_id, "hours": hours},
    ).all()
    return [(r[0], int(r[1])) for r in rows]


def _load_24h_actuals(
    db: Session, venue_id: uuid.UUID, anchor: datetime
) -> list[HistoricalHourlyActual]:
    """Hour-bucketed average actual wait for the last 24 hours."""

    since = anchor - timedelta(hours=24)
    rows = db.execute(
        text(
            """
            SELECT
              date_trunc('hour', reported_at) AS bucket,
              AVG(wait_minutes)::float AS avg_wait,
              COUNT(*)::int AS report_count
            FROM wait_reports
            WHERE venue_id = :venue_id AND reported_at >= :since
            GROUP BY bucket
            ORDER BY bucket ASC
            """
        ),
        {"venue_id": venue_id, "since": since},
    ).mappings().all()
    out: list[HistoricalHourlyActual] = []
    for r in rows:
        ts: datetime = r["bucket"]
        out.append(
            HistoricalHourlyActual(
                timestamp=ts,
                hour_offset=int((ts - anchor).total_seconds() // 3600),
                avg_wait_minutes=round(float(r["avg_wait"]), 2),
                report_count=int(r["report_count"]),
            )
        )
    return out


@router.get("/venue/{venue_id}", response_model=PredictionResponse)
def predict_for_venue(
    response: Response,
    venue_id: uuid.UUID,
    horizon_hours: int = Query(default=12, ge=1, le=24),
    step_minutes: int = Query(default=60, ge=15, le=120),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    cache = get_cache()
    cache_key = f"predict:{venue_id}:{horizon_hours}:{step_minutes}"

    cached = cache.get(cache_key)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached

    started = time.perf_counter()

    venue_row = fetch_venue_with_live(db, venue_id)
    if venue_row is None:
        raise HTTPException(status_code=404, detail="venue_not_found")

    ctx = VenueContext(
        venue_id=str(venue_row["id"]),
        name=venue_row["name"],
        category=venue_row["category"],
        price_tier=int(venue_row["price_tier"]),
        popularity_score=float(venue_row["popularity_score"]),
        capacity=venue_row.get("capacity"),
    )

    recent = _load_recent_reports(db, venue_id, hours=6)

    predictor = get_predictor()
    now = datetime.now(timezone.utc)
    anchor = now.replace(minute=0, second=0, microsecond=0)
    # Include `now` as the first step so the curve doubles as the current
    # prediction — one booster.predict covers both the chart and the header.
    curve = predictor.predict_curve_from(
        venue=ctx,
        recent_reports=recent,
        horizon_hours=horizon_hours,
        step_minutes=step_minutes,
        anchor=anchor,
        extra_timestamps=[now],
    )
    now_entry = curve[0]
    _, now_median, now_p10, now_p90 = now_entry
    curve = curve[1:]
    historical = _load_24h_actuals(db, venue_id, anchor=anchor)

    hourly = [
        HourlyPrediction(
            timestamp=ts,
            hour_offset=int((ts - anchor).total_seconds() // 3600),
            predicted_wait_minutes=round(median, 2),
            p10_wait_minutes=round(p10, 2) if p10 is not None else None,
            p90_wait_minutes=round(p90, 2) if p90 is not None else None,
        )
        for ts, median, p10, p90 in curve
    ]

    payload = PredictionResponse(
        venue_id=venue_id,
        venue_name=venue_row["name"],
        generated_at=datetime.now(timezone.utc),
        horizon_hours=horizon_hours,
        model_version=predictor.model_version,
        now_predicted_wait_minutes=round(now_median, 2),
        now_p10=round(now_p10, 2) if now_p10 is not None else None,
        now_p90=round(now_p90, 2) if now_p90 is not None else None,
        hourly=hourly,
        historical_24h=historical,
        feature_summary={
            "recent_report_count_6h": len(recent),
            "live_wait_minutes": venue_row.get("live_wait_minutes"),
            "category": ctx.category,
            "price_tier": ctx.price_tier,
            "popularity_score": ctx.popularity_score,
            "has_quantile_bands": predictor.has_quantiles,
        },
    ).model_dump(mode="json")

    cache.set(cache_key, payload, ttl=settings.cache_ttl_predictions)
    elapsed_ms = (time.perf_counter() - started) * 1000
    response.headers["X-Cache"] = "MISS"
    response.headers["X-Query-Ms"] = f"{elapsed_ms:.1f}"
    return payload
