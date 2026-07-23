# NOTE: no `from __future__ import annotations` here. It would turn the
# endpoint annotations into strings, and because slowapi's @limiter.limit
# wrapper carries slowapi's own __globals__, FastAPI would resolve those
# strings in the wrong namespace — silently binding the Pydantic body model
# as a query parameter and 422-ing every request.
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.limits import limiter
from app.schemas.report import ReportListResponse, WaitReportCreate, WaitReportOut
from app.services import reports as report_svc
from app.services.cache import get_cache
from app.services.events import publish_report_event
from app.services.geo import fetch_venue_with_live

router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("", response_model=WaitReportOut, status_code=201)
@limiter.limit("10/minute")
def create_report(
    request: Request, payload: WaitReportCreate, db: Session = Depends(get_db)
):
    try:
        report = report_svc.submit_report(
            db,
            venue_id=payload.venue_id,
            wait_minutes=payload.wait_minutes,
            crowd_level=payload.crowd_level,
            cover_charge=payload.cover_charge,
            note=payload.note,
            user_handle=payload.user_handle,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    cache = get_cache()
    cache.delete_pattern("venues:nearby:*")
    cache.delete_pattern(f"predict:{payload.venue_id}:*")
    cache.delete_pattern(f"reports:recent:{payload.venue_id}:*")

    # Push the accepted report to live subscribers, carrying the venue's
    # fresh (post-insert) live state so clients can update markers without a
    # refetch. Best-effort: SSE is an accelerant, polling remains truth.
    live = fetch_venue_with_live(db, payload.venue_id)
    publish_report_event(
        {
            "type": "report",
            "venue_id": str(payload.venue_id),
            "wait_minutes": report.wait_minutes,
            "crowd_level": report.crowd_level,
            "is_outlier": report.is_outlier,
            "user_handle": payload.user_handle,
            "reported_at": report.reported_at.isoformat(),
            "live_wait_minutes": live.get("live_wait_minutes") if live else None,
            "live_report_count": live.get("live_report_count", 0) if live else 0,
        }
    )

    # The ORM row only carries user_id; echo the handle back so the response
    # matches what GET /reports/venue/{id} will show.
    out = WaitReportOut.model_validate(report)
    return out.model_copy(update={"user_handle": payload.user_handle})


@router.get("/venue/{venue_id}", response_model=ReportListResponse)
def recent_reports(
    venue_id: uuid.UUID,
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
):
    rows = report_svc.list_recent_reports(db, venue_id, limit=limit)
    items = [WaitReportOut(**row) for row in rows]
    return {"items": items, "count": len(items)}
