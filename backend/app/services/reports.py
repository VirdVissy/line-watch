"""Report ingestion + recent reports lookup + outlier assessment."""

from __future__ import annotations

import statistics
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.report import WaitReport
from app.models.user import User
from app.models.venue import Venue

log = get_logger(__name__)

# --- Outlier flagging heuristics -------------------------------------------
# A report is flagged when it deviates from the recent consensus by more than
# OUTLIER_ROBUST_Z robust standard deviations (MAD-based). Guardrails:
#   * need at least OUTLIER_MIN_PRIOR_REPORTS recent reports to judge at all;
#   * the MAD scale is floored so a unanimous window (MAD = 0) doesn't flag
#     every deviation;
#   * small absolute deviations are never flagged — going from a 2-minute to
#     a 12-minute line is plausible even if it's "many MADs" away.
# Flagged reports are stored (auditable, shown in the feed with a marker) but
# excluded from live medians, trend signals, and model training.
OUTLIER_WINDOW_MINUTES = 90
OUTLIER_MIN_PRIOR_REPORTS = 4
OUTLIER_ROBUST_Z = 3.5
OUTLIER_MAD_FLOOR_MINUTES = 5.0
OUTLIER_MIN_ABS_DEVIATION_MINUTES = 15.0

# MAD → standard-deviation-equivalent scale for normal data.
_MAD_TO_SIGMA = 1.4826


def assess_outlier(prior_waits: Sequence[int], wait_minutes: int) -> bool:
    """True when ``wait_minutes`` is wildly inconsistent with recent reports."""

    if len(prior_waits) < OUTLIER_MIN_PRIOR_REPORTS:
        return False
    median = statistics.median(prior_waits)
    deviation = abs(wait_minutes - median)
    if deviation < OUTLIER_MIN_ABS_DEVIATION_MINUTES:
        return False
    mad = statistics.median([abs(w - median) for w in prior_waits])
    scale = max(_MAD_TO_SIGMA * mad, OUTLIER_MAD_FLOOR_MINUTES)
    return deviation / scale > OUTLIER_ROBUST_Z


def _prior_window_waits(db: Session, venue_id: uuid.UUID) -> list[int]:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=OUTLIER_WINDOW_MINUTES)
    rows = db.execute(
        select(WaitReport.wait_minutes).where(
            WaitReport.venue_id == venue_id,
            WaitReport.reported_at >= cutoff,
            WaitReport.is_outlier.is_(False),
        )
    ).scalars()
    return [int(w) for w in rows]


def get_or_create_user(db: Session, handle: Optional[str]) -> Optional[User]:
    if not handle:
        return None
    user = db.execute(select(User).where(User.handle == handle)).scalar_one_or_none()
    if user:
        return user
    # Insert inside a savepoint: two concurrent first-time reports with the
    # same handle race on the unique index, and the loser must not poison the
    # surrounding transaction.
    try:
        with db.begin_nested():
            user = User(handle=handle)
            db.add(user)
        return user
    except IntegrityError:
        return db.execute(select(User).where(User.handle == handle)).scalar_one_or_none()


def submit_report(
    db: Session,
    *,
    venue_id: uuid.UUID,
    wait_minutes: int,
    crowd_level: Optional[int] = None,
    cover_charge: Optional[float] = None,
    note: Optional[str] = None,
    user_handle: Optional[str] = None,
) -> WaitReport:
    venue = db.get(Venue, venue_id)
    if venue is None:
        raise ValueError("venue_not_found")

    user = get_or_create_user(db, user_handle)

    is_outlier = assess_outlier(_prior_window_waits(db, venue_id), wait_minutes)
    if is_outlier:
        log.info(
            "report_flagged_outlier",
            venue_id=str(venue_id),
            wait_minutes=wait_minutes,
        )

    report = WaitReport(
        venue_id=venue_id,
        wait_minutes=wait_minutes,
        crowd_level=crowd_level,
        cover_charge=cover_charge,
        note=note,
        user_id=user.id if user else None,
        is_outlier=is_outlier,
    )
    db.add(report)
    if user:
        user.report_count += 1
    db.commit()
    db.refresh(report)
    return report


def list_recent_reports(
    db: Session, venue_id: uuid.UUID, limit: int = 25
) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    rows = db.execute(
        select(WaitReport, User.handle)
        .outerjoin(User, User.id == WaitReport.user_id)
        .where(WaitReport.venue_id == venue_id, WaitReport.reported_at >= cutoff)
        .order_by(WaitReport.reported_at.desc())
        .limit(limit)
    ).all()

    out: list[dict] = []
    for report, handle in rows:
        out.append(
            {
                "id": report.id,
                "venue_id": report.venue_id,
                "wait_minutes": report.wait_minutes,
                "crowd_level": report.crowd_level,
                "cover_charge": report.cover_charge,
                "note": report.note,
                "reported_at": report.reported_at,
                "user_handle": handle,
                "is_outlier": report.is_outlier,
            }
        )
    return out
