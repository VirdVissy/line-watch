"""Unit tests for Predictor's batching and quantile-band handling.

Real boosters are replaced by stubs so these run without a trained model.
"""

from datetime import datetime, timedelta, timezone

import numpy as np

from app.ml.features import VenueContext
from app.ml.predictor import Predictor


class _StubBooster:
    """Returns a fixed value per row regardless of features."""

    def __init__(self, value: float) -> None:
        self._value = value

    def predict(self, frame) -> np.ndarray:
        return np.full(len(frame), self._value, dtype=float)


def _ctx() -> VenueContext:
    return VenueContext("v", "Test", "bar", price_tier=2, popularity_score=0.5, capacity=100)


def _predictor(median: float, p10: float | None = None, p90: float | None = None) -> Predictor:
    p = Predictor()
    p._booster = _StubBooster(median)
    if p10 is not None:
        p._booster_p10 = _StubBooster(p10)
    if p90 is not None:
        p._booster_p90 = _StubBooster(p90)
    return p


def test_predict_curve_clamps_quantile_bands_to_median():
    # Deliberately inverted quantiles: p10 above the median, p90 below.
    p = _predictor(median=20.0, p10=25.0, p90=15.0)
    curve = p.predict_curve_from(
        venue=_ctx(),
        recent_reports=[],
        horizon_hours=2,
        step_minutes=60,
        anchor=datetime(2026, 4, 17, 22, 0, tzinfo=timezone.utc),
    )
    assert len(curve) == 3
    for _, median, p10, p90 in curve:
        assert p10 <= median <= p90


def test_predict_curve_extra_timestamps_come_first():
    p = _predictor(median=10.0)
    anchor = datetime(2026, 4, 17, 22, 0, tzinfo=timezone.utc)
    now = anchor + timedelta(minutes=25)
    curve = p.predict_curve_from(
        venue=_ctx(),
        recent_reports=[],
        horizon_hours=2,
        step_minutes=60,
        anchor=anchor,
        extra_timestamps=[now],
    )
    assert curve[0][0] == now
    assert [ts for ts, *_ in curve[1:]] == [anchor + timedelta(hours=i) for i in range(3)]


def test_negative_predictions_clip_to_zero():
    p = _predictor(median=-4.0)
    preds = p.predict_many_current(entries=[(_ctx(), [])])
    assert preds == [0.0]


def test_predict_many_current_handles_empty_batch():
    assert _predictor(median=5.0).predict_many_current(entries=[]) == []


def test_predict_many_current_falls_back_without_model(monkeypatch):
    p = Predictor()
    # Keep the missing-model path from touching the filesystem/settings.
    monkeypatch.setattr(p, "load", lambda: None)
    preds = p.predict_many_current(
        entries=[(_ctx(), [(datetime.now(timezone.utc), 18)])]
    )
    assert preds == [18.0]
