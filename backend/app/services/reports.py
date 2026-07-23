"""Report ingestion + recent reports lookup."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.report import WaitReport
from app.models.user import User
from app.models.venue import Venue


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

    report = WaitReport(
        venue_id=venue_id,
        wait_minutes=wait_minutes,
        crowd_level=crowd_level,
        cover_charge=cover_charge,
        note=note,
        user_id=user.id if user else None,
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
            }
        )
    return out
