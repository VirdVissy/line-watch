"""Tests for the walk-forward backtest (no DB required).

A small synthetic report stream with a clear daily pattern exercises the full
retrain-and-evaluate loop with tiny boosters.
"""

import random
from datetime import datetime, timedelta, timezone

import pandas as pd

from app.ml.backtest import (
    BacktestConfig,
    climatology,
    fold_origins,
    persistence_estimate,
    run_backtest,
)


def _synthetic_reports(days: int = 8) -> pd.DataFrame:
    rng = random.Random(3)
    end = datetime(2026, 4, 20, 0, 0, tzinfo=timezone.utc)
    rows = []
    venues = [
        ("v_bar", "bar", 2, 0.8, 100, 20),
        ("v_cafe", "cafe", 1, 0.6, 40, 10),
    ]
    ts = end - timedelta(days=days)
    while ts < end:
        for venue_id, category, price, pop, cap, base in venues:
            # Strong hour-of-day signal + noise, so the model has structure.
            wave = 1.0 + 0.8 * ((ts.hour % 24) / 24.0)
            wait = max(0, int(base * wave + rng.gauss(0, 3)))
            rows.append(
                {
                    "reported_at": ts,
                    "wait_minutes": wait,
                    "venue_id": venue_id,
                    "category": category,
                    "price_tier": price,
                    "popularity_score": pop,
                    "capacity": cap,
                }
            )
        ts += timedelta(minutes=37)
    return pd.DataFrame(rows)


def test_fold_origins_spacing_and_bounds():
    cfg = BacktestConfig(folds=3, eval_hours=12, span_days=4)
    min_ts = datetime(2026, 4, 1, tzinfo=timezone.utc)
    max_ts = datetime(2026, 4, 20, tzinfo=timezone.utc)
    origins = fold_origins(min_ts, max_ts, cfg)
    assert len(origins) == 3
    assert origins == sorted(origins)
    assert origins[-1] == max_ts - timedelta(hours=12)  # room for the eval window
    assert origins[0] >= min_ts + timedelta(days=1)  # room to train


def test_climatology_lookup_and_fallback():
    df = _synthetic_reports(days=3)
    table, global_median = climatology(df)
    assert global_median > 0
    assert all(v >= 0 for v in table.values())
    # Bars are busier than cafes in the synthetic stream at every hour.
    some_hour = next(hour for cat, hour in table if cat == "bar")
    assert table[("bar", some_hour)] > table.get(("cafe", some_hour), 0)


def test_persistence_prefers_window_median_over_global():
    origin = datetime(2026, 4, 19, 22, 0, tzinfo=timezone.utc)
    venue_train = pd.DataFrame(
        {
            "reported_at": [origin - timedelta(minutes=m) for m in (10, 30, 200)],
            "wait_minutes": [20, 30, 999],
        }
    )
    est = persistence_estimate(venue_train, origin, window_minutes=90, global_median=7.0)
    assert est == 25.0  # median of the two in-window reports; the old 999 ignored
    quiet = venue_train[venue_train["wait_minutes"] > 500]
    assert (
        persistence_estimate(quiet, origin, window_minutes=90, global_median=7.0) == 7.0
    )


def test_run_backtest_end_to_end_structure():
    df = _synthetic_reports(days=8)
    cfg = BacktestConfig(
        folds=2, eval_hours=12, span_days=3, num_boost_round=15, min_train_rows=50
    )
    report = run_backtest(df, cfg)
    assert report is not None

    overall = report["overall"]
    assert overall["n_eval"] > 0
    assert overall["model"]["mae"] > 0
    for name in ("persistence", "heuristic", "climatology"):
        assert overall["baselines"][name]["mae"] > 0
        assert name in overall["skill_vs"]

    assert len(report["folds"]) == 2
    for fold in report["folds"]:
        assert fold["n_eval"] > 0 and fold["n_train"] >= 50

    cal = report["calibration"]
    assert 0.0 <= cal["coverage"] <= 1.0
    assert cal["mean_band_width"] >= 0.0
    # below + inside + above must partition the eval points (each rate is
    # independently rounded to 3 decimals, so allow that much slack).
    total = cal["below_p10_rate"] + cal["coverage"] + cal["above_p90_rate"]
    assert abs(total - 1.0) <= 2e-3

    buckets = {row["bucket"] for row in report["by_horizon"]}
    assert buckets  # at least one populated horizon bucket
    assert all(row["n"] > 0 for row in report["by_horizon"])
    assert {row["category"] for row in report["by_category"]} == {"bar", "cafe"}


def test_run_backtest_refuses_insufficient_data():
    df = _synthetic_reports(days=1)
    cfg = BacktestConfig(folds=2, eval_hours=12, span_days=3, min_train_rows=10_000)
    assert run_backtest(df, cfg) is None
