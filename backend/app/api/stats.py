# Keep runtime annotations in API routers (no `from __future__ import
# annotations`): see app/api/reports.py for the slowapi failure mode.
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.logging import get_logger
from app.ml.backtest import default_report_path
from app.services.cache import get_cache

router = APIRouter(prefix="/stats", tags=["stats"])
log = get_logger(__name__)


@router.get("/model")
def model_report():
    """Latest walk-forward backtest report (see ``python -m app.ml.backtest``).

    Evaluates the training *pipeline* via rolling-origin retraining — not the
    currently deployed booster; compare `/health` for the live model version.
    """

    path = default_report_path()
    if not path.exists():
        return {"available": False, "report": None}
    try:
        return {"available": True, "report": json.loads(path.read_text())}
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("backtest_report_unreadable", path=str(path), error=str(exc))
        return {"available": False, "report": None}


@router.get("/summary")
def summary(response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    cache = get_cache()
    cached = cache.get("stats:summary")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached

    now = datetime.now(timezone.utc)
    day_ago = now - timedelta(hours=24)
    window = now - timedelta(minutes=settings.report_recency_window_minutes)

    totals = db.execute(
        text(
            """
            SELECT
              (SELECT COUNT(*) FROM venues)::int AS venue_count,
              (SELECT COUNT(*) FROM wait_reports)::int AS report_count_all,
              (SELECT COUNT(*) FROM wait_reports WHERE reported_at >= :day_ago)::int AS reports_24h,
              (SELECT COUNT(*) FROM wait_reports WHERE reported_at >= :window)::int AS reports_live
            """
        ),
        {"day_ago": day_ago, "window": window},
    ).mappings().one()

    # Medians over non-outlier reports, matching the live-wait aggregation —
    # one wild report must not crown a venue "busiest".
    busiest = db.execute(
        text(
            """
            SELECT v.id::text AS id, v.name,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY r.wait_minutes)::float
                       AS median_wait,
                   COUNT(*)::int AS report_count
            FROM wait_reports r
            JOIN venues v ON v.id = r.venue_id
            WHERE r.reported_at >= :window AND NOT r.is_outlier
            GROUP BY v.id, v.name
            ORDER BY median_wait DESC
            LIMIT 3
            """
        ),
        {"window": window},
    ).mappings().all()

    fastest = db.execute(
        text(
            """
            SELECT v.id::text AS id, v.name,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY r.wait_minutes)::float
                       AS median_wait,
                   COUNT(*)::int AS report_count
            FROM wait_reports r
            JOIN venues v ON v.id = r.venue_id
            WHERE r.reported_at >= :window AND NOT r.is_outlier
            GROUP BY v.id, v.name
            ORDER BY median_wait ASC
            LIMIT 3
            """
        ),
        {"window": window},
    ).mappings().all()

    payload = {
        "generated_at": now.isoformat(),
        "totals": dict(totals),
        "busiest": [dict(r) for r in busiest],
        "fastest": [dict(r) for r in fastest],
        "window_minutes": settings.report_recency_window_minutes,
    }
    cache.set("stats:summary", payload, ttl=settings.cache_ttl_stats)
    response.headers["X-Cache"] = "MISS"
    return payload
