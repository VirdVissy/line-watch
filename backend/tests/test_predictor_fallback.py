from datetime import datetime, timezone

from app.ml.features import VENUE_TZ, VenueContext
from app.ml.predictor import _heuristic_fallback


def test_fallback_uses_recent_reports_when_present():
    ctx = VenueContext("v", "Test", "bar", price_tier=3, popularity_score=0.8, capacity=100)
    pred = _heuristic_fallback(
        datetime(2026, 4, 17, 23, 0, tzinfo=timezone.utc),
        ctx,
        [(datetime(2026, 4, 17, 22, 50, tzinfo=timezone.utc), 25)],
    )
    assert pred == 25.0


def test_fallback_late_night_friday_is_higher_than_weekday_morning():
    ctx = VenueContext("v", "Test", "club", price_tier=3, popularity_score=0.8, capacity=300)
    fri_night = _heuristic_fallback(
        datetime(2026, 4, 17, 23, 0, tzinfo=VENUE_TZ), ctx, []
    )
    tue_morning = _heuristic_fallback(
        datetime(2026, 4, 14, 9, 0, tzinfo=VENUE_TZ), ctx, []
    )
    # Friday night gets both the late-night and weekend multipliers.
    assert fri_night > tue_morning * 1.5
