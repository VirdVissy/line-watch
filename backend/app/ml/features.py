"""Feature engineering for wait-time prediction.

We expose three related builders on top of one canonical feature definition:

- ``build_training_frame`` is used offline to construct (X, y) for LightGBM
  from raw `wait_reports` joined to `venues`.
- ``inference_features`` / ``build_inference_row`` build a single
  (venue, timestamp) row — the readable reference implementation.
- ``build_feature_matrix`` builds a (venues × timestamps) batch in one
  ndarray for vectorised inference. Its rows are asserted equal to the
  reference implementation by tests.

All paths share a single canonical feature ordering (see ``FEATURE_NAMES``)
so the model can be trained and served without any column drift.

All temporal features are computed in the venue's local timezone
(``VENUE_TZ``): the app is NYC-specific, and "is it late night?" only means
something on a local clock. Trend windows are absolute durations and therefore
timezone-agnostic.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional, Sequence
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

TREND_FEATURE_NAMES: tuple[str, ...] = (
    "recent_avg_wait_30m",
    "recent_avg_wait_2h",
    "report_count_2h",
    "minutes_since_last_report",
)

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
    *TREND_FEATURE_NAMES,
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


@dataclass
class VenueSeries:
    """A venue plus the report history needed to serve predictions for it."""

    venue: VenueContext
    recent_reports: list[tuple[datetime, int]] = field(default_factory=list)
    # Most recent report overall, when the caller knows it and it may predate
    # the loaded window — keeps `minutes_since_last_report` faithful for
    # venues that have gone quiet.
    last_report_at: Optional[datetime] = None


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


class TrendSeries:
    """Windowed trend features over one venue's report history in O(log n).

    Reports are sorted once; every query answers the four trend features via
    bisected windows over prefix sums. This is the single implementation of
    the trend semantics — ``trend_features`` and the batch builders all
    delegate here.
    """

    def __init__(
        self,
        reports: Iterable[tuple[datetime, int]],
        *,
        last_report_at: Optional[datetime] = None,
    ) -> None:
        points = sorted((_ensure_utc(t), int(w)) for t, w in reports)
        self._times: list[datetime] = [t for t, _ in points]
        prefix = [0.0]
        for _, wait in points:
            prefix.append(prefix[-1] + wait)
        self._prefix = prefix
        self._fallback_last = _ensure_utc(last_report_at) if last_report_at else None

    def features_at(
        self, ts: datetime, *, strictly_before: bool = False
    ) -> tuple[float, float, float, float]:
        """(avg_30m, avg_2h, count_2h, minutes_since_last) anchored at ``ts``.

        ``strictly_before`` excludes reports whose timestamp equals ``ts`` —
        used when generating training rows so a report never sees its own
        label through the trend window.
        """

        ts = _ensure_utc(ts)
        times = self._times
        end = bisect_left(times, ts) if strictly_before else bisect_right(times, ts)
        start_2h = bisect_left(times, ts - TREND_WINDOW_LONG, 0, end)
        start_30 = bisect_left(times, ts - TREND_WINDOW_SHORT, 0, end)

        n_2h = end - start_2h
        n_30 = end - start_30
        avg_2h = (self._prefix[end] - self._prefix[start_2h]) / n_2h if n_2h else -1.0
        avg_30 = (self._prefix[end] - self._prefix[start_30]) / n_30 if n_30 else -1.0

        last: Optional[datetime] = None
        if end:
            last = times[end - 1]
        elif self._fallback_last is not None and self._fallback_last <= ts:
            last = self._fallback_last
        minutes_since = (ts - last).total_seconds() / 60.0 if last else -1.0

        return float(avg_30), float(avg_2h), float(n_2h), float(minutes_since)


def trend_features(
    ts: datetime,
    *,
    recent_reports: Iterable[tuple[datetime, int]],
    last_report_at: Optional[datetime] = None,
) -> dict[str, float]:
    """Rolling trend signals from raw (reported_at, wait_minutes) tuples.

    All windows are anchored at ``ts`` (the prediction reference point).
    Reports strictly newer than ``ts`` are ignored to avoid temporal leakage
    when generating training rows from historical data.

    ``last_report_at`` lets a caller that already knows the most recent report
    time (possibly older than the passed window) supply it directly instead of
    passing unbounded history just for the recency feature.
    """

    series = TrendSeries(recent_reports, last_report_at=last_report_at)
    return dict(zip(TREND_FEATURE_NAMES, series.features_at(ts), strict=True))


def inference_features(
    *,
    ts: datetime,
    venue: VenueContext,
    recent_reports: Iterable[tuple[datetime, int]],
    last_report_at: Optional[datetime] = None,
) -> dict[str, float]:
    """Full feature dict in canonical key set for one (venue, timestamp)."""

    feats: dict[str, float] = {}
    feats.update(temporal_features(ts))
    feats.update(venue_static_features(venue))
    feats.update(
        trend_features(ts, recent_reports=recent_reports, last_report_at=last_report_at)
    )
    return {name: feats.get(name, 0.0) for name in FEATURE_NAMES}


def build_inference_row(
    *,
    ts: datetime,
    venue: VenueContext,
    recent_reports: Iterable[tuple[datetime, int]],
    last_report_at: Optional[datetime] = None,
) -> pd.DataFrame:
    """One-row DataFrame in canonical column order for LightGBM."""

    row = inference_features(
        ts=ts,
        venue=venue,
        recent_reports=list(recent_reports),
        last_report_at=last_report_at,
    )
    return pd.DataFrame([row], columns=FEATURE_NAMES)


def build_feature_matrix(
    entries: Sequence[VenueSeries], timestamps: Sequence[datetime]
) -> np.ndarray:
    """(len(entries) * len(timestamps), n_features) matrix, venue-major.

    Row ``i * len(timestamps) + j`` corresponds to ``entries[i]`` at
    ``timestamps[j]``. Temporal features are computed once per timestamp and
    tiled; static features once per venue and repeated; only the four trend
    features are computed per pair (each in O(log n) via ``TrendSeries``).
    Tests assert exact equality with ``build_inference_row``.
    """

    n_venues, n_ts = len(entries), len(timestamps)
    rows = n_venues * n_ts
    X = np.empty((rows, len(FEATURE_NAMES)), dtype=np.float64)
    if rows == 0:
        return X

    temporal = [temporal_features(ts) for ts in timestamps]
    static = [venue_static_features(e.venue) for e in entries]

    trend = np.empty((n_venues, n_ts, len(TREND_FEATURE_NAMES)), dtype=np.float64)
    for i, entry in enumerate(entries):
        series = TrendSeries(entry.recent_reports, last_report_at=entry.last_report_at)
        for j, ts in enumerate(timestamps):
            trend[i, j, :] = series.features_at(ts)

    temporal_keys = temporal[0].keys()
    for col, name in enumerate(FEATURE_NAMES):
        if name in temporal_keys:
            X[:, col] = np.tile([t[name] for t in temporal], n_venues)
        elif name in TREND_FEATURE_NAMES:
            X[:, col] = trend[:, :, TREND_FEATURE_NAMES.index(name)].reshape(rows)
        else:
            X[:, col] = np.repeat([s[name] for s in static], n_ts)
    return X


def build_training_frame(reports_df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Convert a long table of reports + venue attributes into (X, y).

    Expected columns in ``reports_df``:

      reported_at (datetime, UTC), wait_minutes (int),
      venue_id (str/uuid), category (str), price_tier (int),
      popularity_score (float), capacity (int|None).

    For each report we look back at the *other* reports for the same venue in
    the prior two hours to build trend features without leaking the label
    (``strictly_before`` also excludes same-second reports). The returned
    rows are globally ordered by ``reported_at`` so a positional
    train/validation split is genuinely chronological.
    """

    df = reports_df.copy()
    df["reported_at"] = pd.to_datetime(df["reported_at"], utc=True)
    df = df.sort_values(["venue_id", "reported_at"]).reset_index(drop=True)

    rows: list[dict[str, float]] = []
    targets: list[int] = []
    row_ts: list[datetime] = []

    for venue_id, group in df.groupby("venue_id", sort=False):
        group_ts = [r.reported_at.to_pydatetime() for r in group.itertuples()]
        group_waits = [int(r.wait_minutes) for r in group.itertuples()]
        series = TrendSeries(zip(group_ts, group_waits, strict=True))

        for idx, r in enumerate(group.itertuples()):
            ts = group_ts[idx]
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
            feats.update(
                dict(
                    zip(
                        TREND_FEATURE_NAMES,
                        series.features_at(ts, strictly_before=True),
                        strict=True,
                    )
                )
            )
            rows.append({name: feats.get(name, 0.0) for name in FEATURE_NAMES})
            targets.append(group_waits[idx])
            row_ts.append(ts)

    # Re-order globally by time (stable sort) so `train = first N rows` means
    # "the past" and `val = last rows` means "the future" across all venues.
    order = sorted(range(len(row_ts)), key=row_ts.__getitem__)
    X = pd.DataFrame([rows[i] for i in order], columns=FEATURE_NAMES)
    y = pd.Series([targets[i] for i in order], name="wait_minutes")
    return X, y
