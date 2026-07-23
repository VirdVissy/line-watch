# Keep runtime annotations in API routers (no `from __future__ import
# annotations`): see app/api/reports.py for the slowapi failure mode.
import time
import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.logging import get_logger
from app.ml.features import VenueContext
from app.ml.predictor import get_predictor
from app.models.venue import VenueCategory
from app.schemas.venue import VenueListResponse, VenueWithLive
from app.services import geo
from app.services.cache import get_cache

router = APIRouter(prefix="/venues", tags=["venues"])
log = get_logger(__name__)


def _trend_label(trend_30m: Optional[float], trend_2h: Optional[float]) -> Optional[str]:
    """Rising / falling / steady based on the 30m-vs-2h median delta.

    Thresholds are absolute minutes so a venue with very short waits doesn't
    trip 'rising' on a 2 → 4 minute jump.
    """

    if trend_30m is None or trend_2h is None:
        return None
    delta = trend_30m - trend_2h
    if delta > 4:
        return "rising"
    if delta < -4:
        return "falling"
    return "steady"


def _batch_load_recent(
    db, venue_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[datetime, int]]]:
    """Pull 2h of reports for every venue in one round-trip."""

    if not venue_ids:
        return {}
    rows = db.execute(
        text(
            """
            SELECT venue_id, reported_at, wait_minutes
            FROM wait_reports
            WHERE venue_id = ANY(:ids)
              AND reported_at >= NOW() - INTERVAL '2 hours'
              AND NOT is_outlier
            ORDER BY venue_id, reported_at ASC
            """
        ),
        {"ids": venue_ids},
    ).all()
    out: dict[uuid.UUID, list[tuple[datetime, int]]] = {vid: [] for vid in venue_ids}
    for venue_id, reported_at, wait_minutes in rows:
        out[venue_id].append((reported_at, int(wait_minutes)))
    return out


@router.get("", response_model=VenueListResponse)
def list_nearby(
    response: Response,
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    radius_m: int = Query(default=2000, ge=50),
    # Typed against the enum so an unknown category is a 422, not a silent
    # empty result.
    category: Optional[List[VenueCategory]] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    radius_m = min(radius_m, settings.nearby_max_radius_m)
    categories = [c.value for c in category] if category else None

    cache = get_cache()
    cat_key = ",".join(sorted(categories)) if categories else "*"
    key = f"venues:nearby:{round(lat, 4)}:{round(lng, 4)}:{radius_m}:{cat_key}:{limit}"

    cached = cache.get(key)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached

    started = time.perf_counter()
    rows = geo.fetch_venues_nearby(
        db,
        lat=lat,
        lng=lng,
        radius_m=radius_m,
        categories=categories,
        limit=limit,
    )

    # Batch-predict current wait for every venue so markers are colored even
    # when nobody has reported recently. One DataFrame, one LightGBM call.
    predictor = get_predictor()
    venue_ids = [r["id"] for r in rows]
    recent_by_venue = _batch_load_recent(db, venue_ids)
    entries = [
        (
            VenueContext(
                venue_id=str(r["id"]),
                name=r["name"],
                category=r["category"],
                price_tier=int(r["price_tier"]),
                popularity_score=float(r["popularity_score"]),
                capacity=r.get("capacity"),
            ),
            recent_by_venue.get(r["id"], []),
        )
        for r in rows
    ]
    predicted = predictor.predict_many_current(entries=entries)

    items: list[dict] = []
    for row, pred in zip(rows, predicted, strict=True):
        row["predicted_wait_minutes"] = round(float(pred), 2)
        row["trend"] = _trend_label(row.get("trend_30m"), row.get("trend_2h"))
        # strip internal trend fields before serialization
        row.pop("trend_30m", None)
        row.pop("trend_2h", None)
        row.pop("reports_2h", None)
        items.append(VenueWithLive(**row).model_dump(mode="json"))

    elapsed_ms = (time.perf_counter() - started) * 1000

    payload = {
        "items": items,
        "count": len(items),
        "center": {"lat": lat, "lng": lng},
        "radius_m": radius_m,
    }
    cache.set(key, payload, ttl=settings.cache_ttl_venues_nearby)
    response.headers["X-Cache"] = "MISS"
    response.headers["X-Query-Ms"] = f"{elapsed_ms:.1f}"
    return payload


@router.get("/{venue_id}", response_model=VenueWithLive)
def get_venue(venue_id: uuid.UUID, db: Session = Depends(get_db)):
    row = geo.fetch_venue_with_live(db, venue_id)
    if row is None:
        raise HTTPException(status_code=404, detail="venue_not_found")
    return VenueWithLive(**row)
