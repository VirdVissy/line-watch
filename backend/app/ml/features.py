"""Feature engineering for wait-time prediction.

We expose two related feature sets:

- ``build_training_frame`` is used offline to construct (X, y) for LightGBM
  from raw `wait_reports` joined to `venues`.
- ``inference_features`` / ``build_inference_row`` are used online for a
  (venue, timestamp) pair with optional recent-trend signals from the DB.

The two paths share a single canonical feature ordering (see ``FEATURE_NAMES``)
so the model can be trained and served without any column drift.

All temporal features are computed in the venue's local timezone
(``VENUE_TZ``): the app is NYC-specific, and "is it late night?" only means
something on a local clock. Trend windows are absolute durations and therefore
timezone-agnostic.
"""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from app.models.venue import VenueCategory

# Every seeded venue is in New York. If the app ever goes multi-city this
# becomes a per-venue attribute; until then a constant keeps train/serve in
# lockstep with zero plumbing.
VENUE_TZ = ZoneInfo("America/New_York")

# Bump when feature *semantics* change without renaming columns, so stale
# models are refused at load instead of silently mispredicting.
# v2: temporal features computed on the venue-local (NYC) clock, not UTC.
FEATURE_VERSION = 2

TREND_WINDOW_SHORT = timedelta(minutes=30)
TREND_WINDOW_LONG = timedelta(hours=2)

CATEGORY_ORDER: list[str] = [c.value for c in VenueCategory]

FEATURE_NAMES: list[str] = [
    # cyclical temporal
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "month_sin",
    "month_cos",
    # discrete temporal
    "is_weekend",
    "is_friday_or_saturday_night",
    "is_late_night",
    # venue static
    "price_tier",
    "popularity_score",
    "capacity_log",
    # recent crowdsourced trend
    "recent_avg_wait_30m",
    "recent_avg_wait_2h",
    "report_count_2h",
    "minutes_since_last_report",
    # category one-hot (kept stable in CATEGORY_ORDER)
    *[f"cat_{c}" for c in CATEGORY_ORDER],
]


@dataclass
class VenueContext:
    venue_id: str
    name: str
    category: str
    price_tier: int
    popularity_score: float
    capacity: Optional[int]


def _ensure_utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts


def to_venue_local(ts: datetime) -> datetime:
    """Naive timestamps are assumed UTC, then converted to the venue clock."""

    return _ensure_utc(ts).astimezone(VENUE_TZ)


def _cyclical(value: float, period: float) -> tuple[float, float]:
    angle = 2.0 * np.pi * value / period
    return float(np.sin(angle)), float(np.cos(angle))


def _category_one_hot(category: str) -> dict[str, int]:
    return {f"cat_{c}": int(category == c) for c in CATEGORY_ORDER}


def _capacity_log(capacity: Optional[int]) -> float:
    return float(np.log1p(capacity)) if capacity else 0.0


def temporal_features(ts: datetime) -> dict[str, float]:
    local = to_venue_local(ts)

    hour_sin, hour_cos = _cyclical(local.hour + local.minute / 60.0, 24.0)
    dow_sin, dow_cos = _cyclical(local.weekday(), 7.0)
    month_sin, month_cos = _cyclical(local.month - 1, 12.0)

    weekday = local.weekday()  # Mon=0
    hour = local.hour
    is_weekend = int(weekday >= 5)
    # Fri/Sat 8 PM through 2 AM the following morning.
    is_fri_sat_night = int((weekday in (4, 5)) and (hour >= 20 or hour <= 2))
    is_late_night = int(hour >= 22 or hour <= 3)

    return {
        "hour_sin": hour_sin,
        "hour_cos": hour_cos,
        "dow_sin": dow_sin,
        "dow_cos": dow_cos,
        "month_sin": month_sin,
        "month_cos": month_cos,
        "is_weekend": is_weekend,
        "is_friday_or_saturday_night": is_fri_sat_night,
        "is_late_night": is_late_night,
    }


def venue_static_features(ctx: VenueContext) -> dict[str, float]:
    feats: dict[str, float] = {
        "price_tier": float(ctx.price_tier),
        "popularity_score": float(ctx.popularity_score),
        "capacity_log": _capacity_log(ctx.capacity),
    }
    feats.update(_category_one_hot(ctx.category))
    return feats


def trend_features(
    ts: datetime,
    *,
    recent_reports: Iterable[tuple[datetime, int]],
    last_report_at: Optional[datetime] = None,
) -> dict[str, float]:
    """Compute rolling trend signals from raw (reported_at, wait_minutes) tuples.

    All windows are anchored at ``ts`` (the prediction reference point).
    Reports strictly newer than ``ts`` are ignored to avoid temporal leakage
    when generating training rows from historical data.

    ``last_report_at`` lets a caller that already knows the most recent report
    time (possibly older than the passed window) supply it directly instead of
    passing unbounded history just for the recency feature.
    """

    ts = _ensure_utc(ts)
    cutoff_30 = ts - TREND_WINDOW_SHORT
    cutoff_2h = ts - TREND_WINDOW_LONG

    waits_30: list[int] = []
    waits_2h: list[int] = []
    last_report_ts: Optional[datetime] = (
        _ensure_utc(last_report_at) if last_report_at else None
    )

    for reported_at, wait_minutes in recent_reports:
        reported_at = _ensure_utc(reported_at)
        if reported_at > ts:
            continue
        if last_report_ts is None or reported_at > last_report_ts:
            last_report_ts = reported_at
        if reported_at >= cutoff_2h:
            waits_2h.append(wait_minutes)
        if reported_at >= cutoff_30:
            waits_30.append(wait_minutes)

    return {
        "recent_avg_wait_30m": float(np.mean(waits_30)) if waits_30 else -1.0,
        "recent_avg_wait_2h": float(np.mean(waits_2h)) if waits_2h else -1.0,
        "report_count_2h": float(len(waits_2h)),
        "minutes_since_last_report": (
            (ts - last_report_ts).total_seconds() / 60.0 if last_report_ts else -1.0
        ),
    }


def inference_features(
    *,
    ts: datetime,
    venue: VenueContext,
    recent_reports: Iterable[tuple[datetime, int]],
) -> dict[str, float]:
    """Full feature dict in canonical key set for one (venue, timestamp)."""

    feats: dict[str, float] = {}
    feats.update(temporal_features(ts))
    feats.update(venue_static_features(venue))
    feats.update(trend_features(ts, recent_reports=recent_reports))
    return {name: feats.get(name, 0.0) for name in FEATURE_NAMES}


def build_inference_row(
    *,
    ts: datetime,
    venue: VenueContext,
    recent_reports: Iterable[tuple[datetime, int]],
) -> pd.DataFrame:
    """One-row DataFrame in canonical column order for LightGBM."""

    row = inference_features(ts=ts, venue=venue, recent_reports=list(recent_reports))
    return pd.DataFrame([row], columns=FEATURE_NAMES)


def build_training_frame(reports_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Convert a long table of reports + venue attributes into (X, y).

    Expected columns in ``reports_df``:

      reported_at (datetime, UTC), wait_minutes (int),
      venue_id (str/uuid), category (str), price_tier (int),
      popularity_score (float), capacity (int|None).

    For each report we look back at the *other* reports for the same venue in
    the prior two hours to build trend features without leaking the label.
    The returned rows are globally ordered by ``reported_at`` so a positional
    train/validation split is genuinely chronological.
    """

    df = reports_df.copy()
    df["reported_at"] = pd.to_datetime(df["reported_at"], utc=True)
    df = df.sort_values(["venue_id", "reported_at"]).reset_index(drop=True)

    rows: list[dict[str, float]] = []
    targets: list[int] = []
    row_ts: list[datetime] = []

    for venue_id, group in df.groupby("venue_id", sort=False):
        # Parallel, time-sorted arrays for this venue let us bisect the
        # strictly-prior 2h window instead of rescanning full history per row.
        times: list[datetime] = []
        waits: list[int] = []
        for r in group.itertuples():
            ts: datetime = r.reported_at.to_pydatetime()
            wait = int(r.wait_minutes)

            ctx = VenueContext(
                venue_id=str(venue_id),
                name="",
                category=str(r.category),
                price_tier=int(r.price_tier),
                popularity_score=float(r.popularity_score),
                capacity=int(r.capacity) if pd.notna(r.capacity) else None,
            )

            feats: dict[str, float] = {}
            feats.update(temporal_features(ts))
            feats.update(venue_static_features(ctx))
            # Use only strictly-prior reports for trend features. bisect_left
            # excludes entries equal to ``ts``, so the current label never
            # feeds its own features.
            end = bisect_left(times, ts)
            start = bisect_left(times, ts - TREND_WINDOW_LONG, 0, end)
            window = list(zip(times[start:end], waits[start:end], strict=True))
            last_at = times[end - 1] if end else None
            feats.update(
                trend_features(ts, recent_reports=window, last_report_at=last_at)
            )
            rows.append({name: feats.get(name, 0.0) for name in FEATURE_NAMES})
            targets.append(wait)
            row_ts.append(ts)
            times.append(ts)
            waits.append(wait)

    # Re-order globally by time (stable sort) so `train = first N rows` means
    # "the past" and `val = last rows` means "the future" across all venues.
    order = sorted(range(len(row_ts)), key=row_ts.__getitem__)
    X = pd.DataFrame([rows[i] for i in order], columns=FEATURE_NAMES)
    y = pd.Series([targets[i] for i in order], name="wait_minutes")
    return X, y
