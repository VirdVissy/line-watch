"""Geospatial venue queries with PostGIS, augmented with live wait state.

Live aggregation is deliberately robust rather than a plain mean:

* the estimator is the **median** (``percentile_cont(0.5)``), so a single
  wild report barely moves the number;
* reports flagged ``is_outlier`` at ingest are excluded entirely;
* signed-in reporters are deduplicated to their **latest** report in the
  window, so one handle spamming ten reports counts once. Anonymous reports
  have no stable identity and each count individually — the per-IP rate
  limit is the backstop there.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings


def fetch_venues_nearby(
    db: Session,
    *,
    lat: float,
    lng: float,
    radius_m: int,
    categories: Optional[Iterable[str]] = None,
    limit: int = 200,
    recency_minutes: Optional[int] = None,
) -> list[dict]:
    """ST_DWithin search with live wait time aggregation in a single query."""

    settings = get_settings()
    recency = recency_minutes or settings.report_recency_window_minutes
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=recency)
    cats = list(categories) if categories else None

    now_utc = datetime.now(timezone.utc)
    cutoff_30 = now_utc - timedelta(minutes=30)
    cutoff_2h = now_utc - timedelta(hours=2)

    category_filter = "AND v.category::text = ANY(:cats)" if cats else ""
    sql = text(
        f"""
        WITH origin AS (
            SELECT ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography AS g
        ),
        deduped AS (
            -- Latest report per signed-in reporter per venue; anonymous
            -- reports (user_id IS NULL) keep their own identity.
            SELECT DISTINCT ON (venue_id, COALESCE(user_id::text, id::text))
                venue_id, wait_minutes, reported_at
            FROM wait_reports
            WHERE reported_at >= :cutoff AND NOT is_outlier
            ORDER BY venue_id, COALESCE(user_id::text, id::text), reported_at DESC
        ),
        recent AS (
            SELECT
                venue_id,
                percentile_cont(0.5) WITHIN GROUP (ORDER BY wait_minutes)::float
                    AS live_wait_minutes,
                COUNT(*)::int AS live_report_count,
                MAX(reported_at) AS last_report_at
            FROM deduped
            GROUP BY venue_id
            HAVING COUNT(*) >= :min_reports
        ),
        trend AS (
            SELECT
                venue_id,
                (percentile_cont(0.5) WITHIN GROUP (ORDER BY wait_minutes)
                    FILTER (WHERE reported_at >= :cutoff_30))::float AS trend_30m,
                percentile_cont(0.5) WITHIN GROUP (ORDER BY wait_minutes)::float
                    AS trend_2h,
                COUNT(*)::int AS reports_2h
            FROM wait_reports
            WHERE reported_at >= :cutoff_2h AND NOT is_outlier
            GROUP BY venue_id
        )
        SELECT
            v.id,
            v.name,
            v.category::text AS category,
            v.address,
            v.neighborhood,
            v.description,
            v.capacity,
            v.price_tier,
            v.popularity_score,
            ST_Y(v.location::geometry) AS lat,
            ST_X(v.location::geometry) AS lng,
            ST_Distance(v.location, origin.g) AS distance_m,
            r.live_wait_minutes,
            COALESCE(r.live_report_count, 0) AS live_report_count,
            r.last_report_at,
            t.trend_30m,
            t.trend_2h,
            COALESCE(t.reports_2h, 0) AS reports_2h
        FROM venues v
        CROSS JOIN origin
        LEFT JOIN recent r ON r.venue_id = v.id
        LEFT JOIN trend t ON t.venue_id = v.id
        WHERE ST_DWithin(v.location, origin.g, :radius_m)
          {category_filter}
        ORDER BY distance_m ASC
        LIMIT :limit
        """
    )

    params: dict[str, object] = {
        "lat": lat,
        "lng": lng,
        "radius_m": radius_m,
        "cutoff": cutoff,
        "cutoff_30": cutoff_30,
        "cutoff_2h": cutoff_2h,
        "min_reports": settings.min_reports_for_live,
        "limit": limit,
    }
    if cats:
        params["cats"] = cats

    rows = db.execute(sql, params).mappings().all()
    return [dict(r) for r in rows]


def fetch_venue_with_live(db: Session, venue_id: uuid.UUID) -> Optional[dict]:
    settings = get_settings()
    cutoff = datetime.now(timezone.utc) - timedelta(
        minutes=settings.report_recency_window_minutes
    )
    sql = text(
        """
        WITH deduped AS (
            SELECT DISTINCT ON (COALESCE(w.user_id::text, w.id::text))
                w.wait_minutes, w.reported_at
            FROM wait_reports w
            WHERE w.venue_id = :venue_id
              AND w.reported_at >= :cutoff
              AND NOT w.is_outlier
            ORDER BY COALESCE(w.user_id::text, w.id::text), w.reported_at DESC
        )
        SELECT
            v.id,
            v.name,
            v.category::text AS category,
            v.address,
            v.neighborhood,
            v.description,
            v.capacity,
            v.price_tier,
            v.popularity_score,
            ST_Y(v.location::geometry) AS lat,
            ST_X(v.location::geometry) AS lng,
            (
                SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY wait_minutes)::float
                FROM deduped
                HAVING COUNT(*) >= :min_reports
            ) AS live_wait_minutes,
            (SELECT COUNT(*)::int FROM deduped) AS live_report_count,
            (
                SELECT MAX(reported_at)
                FROM wait_reports w
                WHERE w.venue_id = v.id
            ) AS last_report_at
        FROM venues v
        WHERE v.id = :venue_id
        """
    )
    row = (
        db.execute(
            sql,
            {
                "venue_id": venue_id,
                "cutoff": cutoff,
                "min_reports": settings.min_reports_for_live,
            },
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None
