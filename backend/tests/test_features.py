from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from app.ml.features import (
    FEATURE_NAMES,
    VENUE_TZ,
    TrendSeries,
    VenueContext,
    VenueSeries,
    build_feature_matrix,
    build_inference_row,
    build_training_frame,
    temporal_features,
    trend_features,
)


def ny(year, month, day, hour, minute=0):
    """Timezone-aware datetime on the venue-local (NYC) clock."""

    return datetime(year, month, day, hour, minute, tzinfo=VENUE_TZ)


def test_temporal_features_cyclical_bounds():
    feats = temporal_features(ny(2026, 4, 16, 23, 30))
    for k in ("hour_sin", "hour_cos", "dow_sin", "dow_cos", "month_sin", "month_cos"):
        assert -1.0001 <= feats[k] <= 1.0001
    assert feats["is_late_night"] == 1


def test_temporal_features_use_venue_local_clock():
    # 03:00 UTC == 23:00 in New York (EDT) — late night locally, not in UTC.
    utc_3am = datetime(2026, 4, 17, 3, 0, tzinfo=timezone.utc)
    assert utc_3am.astimezone(VENUE_TZ).hour == 23
    assert temporal_features(utc_3am)["is_late_night"] == 1
    # 23:30 UTC == 19:30 in New York — evening, not late night.
    assert temporal_features(datetime(2026, 4, 16, 23, 30, tzinfo=timezone.utc))[
        "is_late_night"
    ] == 0


def test_friday_night_flag_only_for_fri_sat_evenings():
    fri_late = ny(2026, 4, 17, 23)  # Friday 11 PM NYC
    mon_late = ny(2026, 4, 13, 23)  # Monday 11 PM NYC
    assert temporal_features(fri_late)["is_friday_or_saturday_night"] == 1
    assert temporal_features(mon_late)["is_friday_or_saturday_night"] == 0


def test_trend_features_ignore_future_reports():
    ts = datetime(2026, 4, 16, 22, 0, tzinfo=timezone.utc)
    reports = [
        (ts - timedelta(minutes=10), 30),
        (ts - timedelta(minutes=45), 20),
        (ts + timedelta(minutes=5), 999),  # future, must be ignored
    ]
    feats = trend_features(ts, recent_reports=reports)
    assert feats["recent_avg_wait_30m"] == 30.0
    assert 24.0 < feats["recent_avg_wait_2h"] < 26.0
    assert feats["report_count_2h"] == 2.0


def test_trend_features_last_report_at_override():
    ts = datetime(2026, 4, 16, 22, 0, tzinfo=timezone.utc)
    # No reports inside any window, but the venue's last report was 5h ago.
    feats = trend_features(
        ts, recent_reports=[], last_report_at=ts - timedelta(hours=5)
    )
    assert feats["recent_avg_wait_2h"] == -1.0
    assert feats["minutes_since_last_report"] == 300.0
    # A report inside the window is newer and wins over the override.
    feats = trend_features(
        ts,
        recent_reports=[(ts - timedelta(minutes=20), 12)],
        last_report_at=ts - timedelta(hours=5),
    )
    assert feats["minutes_since_last_report"] == 20.0


def test_trend_series_strictly_before_excludes_same_timestamp():
    ts = datetime(2026, 4, 16, 22, 0, tzinfo=timezone.utc)
    series = TrendSeries([(ts, 40), (ts - timedelta(minutes=10), 20)])
    inclusive = series.features_at(ts)
    strict = series.features_at(ts, strictly_before=True)
    assert inclusive[0] == 30.0  # avg_30m over both reports
    assert strict[0] == 20.0  # same-second report excluded
    assert strict[3] == 10.0  # minutes_since_last_report


def test_trend_series_fallback_last_report_only_when_window_empty():
    ts = datetime(2026, 4, 16, 22, 0, tzinfo=timezone.utc)
    empty = TrendSeries([], last_report_at=ts - timedelta(hours=5))
    assert empty.features_at(ts)[3] == 300.0
    # A future fallback (relative to ts) must not count.
    future = TrendSeries([], last_report_at=ts + timedelta(hours=1))
    assert future.features_at(ts)[3] == -1.0


def test_feature_matrix_matches_reference_rows():
    """The vectorised batch builder must agree exactly with the per-row path."""

    now = datetime(2026, 4, 17, 1, 30, tzinfo=timezone.utc)
    entries = [
        VenueSeries(
            VenueContext("a", "A", "club", price_tier=3, popularity_score=0.8, capacity=300),
            [
                (now - timedelta(minutes=20), 25),
                (now - timedelta(minutes=90), 10),
                (now + timedelta(minutes=5), 999),  # future report, ignored
            ],
        ),
        VenueSeries(
            VenueContext("b", "B", "bakery", price_tier=1, popularity_score=0.4, capacity=None),
            [],
            last_report_at=now - timedelta(hours=7),
        ),
    ]
    timestamps = [now, now + timedelta(hours=2), now + timedelta(hours=11, minutes=30)]

    matrix = build_feature_matrix(entries, timestamps)
    assert matrix.shape == (len(entries) * len(timestamps), len(FEATURE_NAMES))
    for i, entry in enumerate(entries):
        for j, ts in enumerate(timestamps):
            reference = build_inference_row(
                ts=ts,
                venue=entry.venue,
                recent_reports=entry.recent_reports,
                last_report_at=entry.last_report_at,
            ).to_numpy()[0]
            np.testing.assert_allclose(matrix[i * len(timestamps) + j], reference)


def test_inference_row_has_all_features_in_order():
    ctx = VenueContext("v", "Test", "bar", price_tier=2, popularity_score=0.5, capacity=120)
    df = build_inference_row(
        ts=datetime(2026, 4, 16, 21, 0, tzinfo=timezone.utc),
        venue=ctx,
        recent_reports=[],
    )
    assert list(df.columns) == FEATURE_NAMES
    assert len(df) == 1


def _report_row(ts, wait, venue_id="v1"):
    return {
        "reported_at": ts,
        "wait_minutes": wait,
        "venue_id": venue_id,
        "category": "bar",
        "price_tier": 2,
        "popularity_score": 0.5,
        "capacity": 100,
    }


def test_training_frame_blocks_label_leakage():
    ts0 = datetime(2026, 4, 16, 20, 0, tzinfo=timezone.utc)
    rows = [
        _report_row(ts0, 10),
        _report_row(ts0 + timedelta(minutes=15), 30),
    ]
    X, y = build_training_frame(pd.DataFrame(rows))
    # First row has no prior, so trend signals are sentinel -1.
    assert X.iloc[0]["recent_avg_wait_30m"] == -1.0
    # Second row only sees the first (10-min wait), not its own label (30).
    assert X.iloc[1]["recent_avg_wait_30m"] == 10.0
    assert y.tolist() == [10, 30]


def test_training_frame_sees_prior_reports_beyond_trend_window():
    ts0 = datetime(2026, 4, 16, 12, 0, tzinfo=timezone.utc)
    rows = [
        _report_row(ts0, 10),
        _report_row(ts0 + timedelta(hours=5), 30),  # 5h later: outside 2h window
    ]
    X, _ = build_training_frame(pd.DataFrame(rows))
    assert X.iloc[1]["recent_avg_wait_2h"] == -1.0
    assert X.iloc[1]["report_count_2h"] == 0.0
    # ...but the recency feature still knows about the old report.
    assert X.iloc[1]["minutes_since_last_report"] == 300.0


def test_training_frame_is_globally_chronological():
    """Rows must interleave venues by time so a positional split is temporal."""

    t = datetime(2026, 4, 16, 12, 0, tzinfo=timezone.utc)
    rows = [
        _report_row(t + timedelta(hours=0), 1, venue_id="vB"),
        _report_row(t + timedelta(hours=2), 3, venue_id="vB"),
        _report_row(t + timedelta(hours=1), 2, venue_id="vA"),
        _report_row(t + timedelta(hours=3), 4, venue_id="vA"),
    ]
    _, y = build_training_frame(pd.DataFrame(rows))
    assert y.tolist() == [1, 2, 3, 4]
