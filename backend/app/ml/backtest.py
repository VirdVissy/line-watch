"""Walk-forward backtest with quantile calibration for the wait-time model.

Run as a module:

    python -m app.ml.backtest                 # 6 folds over the last 7 days
    python -m app.ml.backtest --folds 2 --eval-hours 6

For each fold origin ``T`` the pipeline is retrained on all reports strictly
before ``T`` and then asked to predict every (non-outlier) report that
actually arrived in ``(T, T + eval_hours]`` — using **only the information a
live server would have had at T**: each venue's reports from the 6 hours
before ``T``, exactly like ``/predictions``. That makes the numbers an honest
estimate of deployed performance, including how trend features go stale with
horizon — something row-wise cross-validation cannot see.

Reported per horizon bucket and per category, against three baselines:

* **persistence** — the venue's live median at ``T`` (or the training-set
  global median when the venue was quiet), i.e. "assume nothing changes";
* **heuristic** — the model-less fallback the API serves before first
  training (``app.ml.predictor._heuristic_fallback``);
* **climatology** — median wait by (category, venue-local hour) from the
  training slice, i.e. "a typical <category> at this time of day".

Calibration: empirical coverage of the P10–P90 band (nominal 80%), the
one-sided miss rates, and mean band width (sharpness) — coverage alone is
gameable by arbitrarily wide bands.

The report is written to ``models/backtest_report.json`` (next to the model)
and served by ``GET /stats/model``. Ground truth is individual crowdsourced
reports, which are noisy by nature — MAE therefore has an irreducible floor
and is best read *relative to the baselines*.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.ml.features import (
    VENUE_TZ,
    VenueContext,
    VenueSeries,
    build_feature_matrix,
    build_training_frame,
)
from app.ml.predictor import _heuristic_fallback
from app.ml.train import DEFAULT_PARAMS, QUANTILES, fit, load_dataset

log = get_logger(__name__)

# Buckets are (lo, hi] in minutes so a point at exactly the eval-window edge
# (e.g. horizon 720.0 on a 12h window) lands in the bucket it belongs to.
# Buckets with no points are omitted from the report.
HORIZON_BUCKETS: tuple[tuple[int, int, str], ...] = (
    (0, 60, "0-1h"),
    (60, 180, "1-3h"),
    (180, 360, "3-6h"),
    (360, 720, "6-12h"),
    (720, 1440, "12-24h"),
)

NOMINAL_COVERAGE = 0.80


@dataclass
class BacktestConfig:
    folds: int = 6
    eval_hours: int = 12
    span_days: float = 7.0
    num_boost_round: int = 500
    # Mirrors what serving actually loads: /predictions passes 6h of reports,
    # live medians use a 90-minute window.
    recent_window_hours: int = 6
    persistence_window_minutes: int = 90
    min_train_rows: int = 500


def fold_origins(
    min_ts: datetime, max_ts: datetime, cfg: BacktestConfig
) -> list[datetime]:
    """Evenly spaced fold origins over the trailing ``span_days``.

    The last origin leaves a full evaluation window before ``max_ts``; every
    origin leaves at least a day of history to train on.
    """

    end = max_ts - timedelta(hours=cfg.eval_hours)
    start = max(max_ts - timedelta(days=cfg.span_days), min_ts + timedelta(days=1))
    if end <= start:
        return [end] if end > min_ts else []
    if cfg.folds == 1:
        return [end]
    step = (end - start) / (cfg.folds - 1)
    return [start + i * step for i in range(cfg.folds)]


def climatology(train_df: pd.DataFrame) -> tuple[dict[tuple[str, int], float], float]:
    """Median wait by (category, venue-local hour) + global fallback."""

    local_hour = (
        train_df["reported_at"].dt.tz_convert(VENUE_TZ.key).dt.hour.astype(int)
    )
    grouped = train_df.groupby([train_df["category"], local_hour])["wait_minutes"].median()
    table = {(str(cat), int(hour)): float(v) for (cat, hour), v in grouped.items()}
    return table, float(train_df["wait_minutes"].median())


def persistence_estimate(
    venue_train: pd.DataFrame,
    origin: datetime,
    window_minutes: int,
    global_median: float,
) -> float:
    """The venue's live median at the fold origin — the "no news" baseline."""

    windowed = venue_train[
        venue_train["reported_at"] >= origin - timedelta(minutes=window_minutes)
    ]
    if len(windowed):
        return float(windowed["wait_minutes"].median())
    return global_median


def _metrics(y: np.ndarray, yhat: np.ndarray) -> dict[str, float]:
    err = yhat - y
    return {
        "mae": round(float(np.mean(np.abs(err))), 3),
        "rmse": round(float(np.sqrt(np.mean(err**2))), 3),
        "bias": round(float(np.mean(err)), 3),
    }


def _skill(model_mae: float, baseline_mae: float) -> Optional[float]:
    if baseline_mae <= 0:
        return None
    return round(1.0 - model_mae / baseline_mae, 3)


def _venue_context(venue_id: str, first_row) -> VenueContext:
    return VenueContext(
        venue_id=venue_id,
        name="",
        category=str(first_row.category),
        price_tier=int(first_row.price_tier),
        popularity_score=float(first_row.popularity_score),
        capacity=int(first_row.capacity) if pd.notna(first_row.capacity) else None,
    )


def _evaluate_fold(
    df: pd.DataFrame, origin: datetime, cfg: BacktestConfig
) -> Optional[pd.DataFrame]:
    """Retrain at ``origin`` and score the following window, serving-style."""

    train_df = df[df["reported_at"] < origin]
    eval_df = df[
        (df["reported_at"] > origin)
        & (df["reported_at"] <= origin + timedelta(hours=cfg.eval_hours))
    ]
    if len(train_df) < cfg.min_train_rows or eval_df.empty:
        log.warning(
            "fold_skipped",
            origin=origin.isoformat(),
            n_train=len(train_df),
            n_eval=len(eval_df),
        )
        return None

    X_tr, y_tr = build_training_frame(train_df)
    no_val = X_tr.iloc[0:0]
    boosters = {
        "median": fit(X_tr, y_tr, no_val, y_tr.iloc[0:0], dict(DEFAULT_PARAMS),
                      num_boost_round=cfg.num_boost_round)
    }
    for alpha, name in QUANTILES:
        q_params = {**DEFAULT_PARAMS, "objective": "quantile", "alpha": alpha,
                    "metric": "quantile"}
        boosters[name] = fit(X_tr, y_tr, no_val, y_tr.iloc[0:0], q_params,
                             num_boost_round=cfg.num_boost_round)

    clim_table, global_median = climatology(train_df)
    recent_cutoff = origin - timedelta(hours=cfg.recent_window_hours)

    matrices: list[np.ndarray] = []
    records: list[dict] = []
    for venue_id, group in eval_df.groupby("venue_id", sort=False):
        group = group.sort_values("reported_at")
        venue_train = train_df[train_df["venue_id"] == venue_id]
        recent = [
            (row.reported_at.to_pydatetime(), int(row.wait_minutes))
            for row in venue_train[venue_train["reported_at"] >= recent_cutoff].itertuples()
        ]
        ctx = _venue_context(str(venue_id), group.iloc[0])
        persistence = persistence_estimate(
            venue_train, origin, cfg.persistence_window_minutes, global_median
        )

        timestamps = [row.reported_at.to_pydatetime() for row in group.itertuples()]
        matrices.append(
            build_feature_matrix([VenueSeries(ctx, recent)], timestamps)
        )
        for row, ts in zip(group.itertuples(), timestamps, strict=True):
            local_hour = ts.astimezone(VENUE_TZ).hour
            records.append(
                {
                    "category": ctx.category,
                    "horizon_min": (ts - origin).total_seconds() / 60.0,
                    "y": float(row.wait_minutes),
                    "b_persistence": persistence,
                    "b_heuristic": _heuristic_fallback(ts, ctx, recent),
                    "b_climatology": clim_table.get(
                        (ctx.category, local_hour), global_median
                    ),
                }
            )

    X_eval = pd.DataFrame(np.vstack(matrices), columns=X_tr.columns)
    out = pd.DataFrame.from_records(records)
    out["yhat"] = np.clip(boosters["median"].predict(X_eval), 0, None)
    p10 = np.clip(boosters["p10"].predict(X_eval), 0, None)
    p90 = np.clip(boosters["p90"].predict(X_eval), 0, None)
    # Same monotonic enforcement the serving path applies.
    out["p10"] = np.minimum(p10, out["yhat"])
    out["p90"] = np.maximum(p90, out["yhat"])
    out["origin"] = origin
    out["n_train"] = len(train_df)
    return out


def _calibration(points: pd.DataFrame) -> dict:
    inside = ((points["y"] >= points["p10"]) & (points["y"] <= points["p90"])).mean()
    return {
        "nominal": NOMINAL_COVERAGE,
        "coverage": round(float(inside), 3),
        "below_p10_rate": round(float((points["y"] < points["p10"]).mean()), 3),
        "above_p90_rate": round(float((points["y"] > points["p90"]).mean()), 3),
        "mean_band_width": round(float((points["p90"] - points["p10"]).mean()), 2),
    }


def summarize(points: pd.DataFrame, cfg: BacktestConfig) -> dict:
    y = points["y"].to_numpy()
    overall_model = _metrics(y, points["yhat"].to_numpy())
    baselines = {
        name: _metrics(y, points[f"b_{name}"].to_numpy())
        for name in ("persistence", "heuristic", "climatology")
    }

    by_horizon = []
    for lo, hi, label in HORIZON_BUCKETS:
        bucket = points[(points["horizon_min"] > lo) & (points["horizon_min"] <= hi)]
        if bucket.empty:
            continue
        by_horizon.append(
            {
                "bucket": label,
                "n": int(len(bucket)),
                "model_mae": _metrics(bucket["y"].to_numpy(), bucket["yhat"].to_numpy())["mae"],
                "persistence_mae": _metrics(
                    bucket["y"].to_numpy(), bucket["b_persistence"].to_numpy()
                )["mae"],
                "coverage": _calibration(bucket)["coverage"],
            }
        )

    by_category = []
    for category, group in points.groupby("category"):
        by_category.append(
            {
                "category": str(category),
                "n": int(len(group)),
                "model_mae": _metrics(group["y"].to_numpy(), group["yhat"].to_numpy())["mae"],
                "coverage": _calibration(group)["coverage"],
            }
        )
    by_category.sort(key=lambda r: -r["n"])

    folds = []
    for origin, group in points.groupby("origin"):
        folds.append(
            {
                "origin": origin.isoformat(),
                "n_train": int(group["n_train"].iloc[0]),
                "n_eval": int(len(group)),
                "mae": _metrics(group["y"].to_numpy(), group["yhat"].to_numpy())["mae"],
            }
        )
    folds.sort(key=lambda f: f["origin"])

    return {
        "schema_version": 1,
        "generated_at": datetime.now(tz=points["origin"].iloc[0].tzinfo).isoformat(),
        "config": asdict(cfg),
        "overall": {
            "n_eval": int(len(points)),
            "model": overall_model,
            "baselines": baselines,
            "skill_vs": {
                name: _skill(overall_model["mae"], m["mae"])
                for name, m in baselines.items()
            },
        },
        "by_horizon": by_horizon,
        "by_category": by_category,
        "calibration": _calibration(points),
        "folds": folds,
        "notes": (
            "Ground truth is individual crowdsourced reports (noisy); read MAE "
            "relative to baselines. Each fold retrains on data strictly before "
            "its origin and predicts the following window using only "
            "information available at the origin."
        ),
    }


def run_backtest(df: pd.DataFrame, cfg: BacktestConfig) -> Optional[dict]:
    if df.empty:
        log.error("backtest_no_data")
        return None
    df = df.copy()
    df["reported_at"] = pd.to_datetime(df["reported_at"], utc=True)
    df = df.sort_values("reported_at").reset_index(drop=True)

    origins = fold_origins(
        df["reported_at"].iloc[0].to_pydatetime(),
        df["reported_at"].iloc[-1].to_pydatetime(),
        cfg,
    )
    fold_frames = []
    for i, origin in enumerate(origins):
        result = _evaluate_fold(df, origin, cfg)
        if result is not None:
            fold_frames.append(result)
            log.info(
                "fold_done",
                fold=i + 1,
                of=len(origins),
                origin=origin.isoformat(),
                n_eval=len(result),
            )
    if not fold_frames:
        log.error("backtest_no_valid_folds", origins=len(origins))
        return None

    report = summarize(pd.concat(fold_frames, ignore_index=True), cfg)
    log.info(
        "backtest_done",
        n_eval=report["overall"]["n_eval"],
        model_mae=report["overall"]["model"]["mae"],
        persistence_mae=report["overall"]["baselines"]["persistence"]["mae"],
        skill_vs_persistence=report["overall"]["skill_vs"]["persistence"],
        coverage=report["calibration"]["coverage"],
    )
    return report


def default_report_path() -> Path:
    return Path(get_settings().model_path).parent / "backtest_report.json"


def main() -> int:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folds", type=int, default=6)
    parser.add_argument("--eval-hours", type=int, default=12)
    parser.add_argument("--span-days", type=float, default=7.0)
    parser.add_argument("--rounds", type=int, default=500, help="Boost rounds per fold")
    parser.add_argument("--output", default=None, help="Report path (default: models/)")
    args = parser.parse_args()

    cfg = BacktestConfig(
        folds=args.folds,
        eval_hours=args.eval_hours,
        span_days=args.span_days,
        num_boost_round=args.rounds,
    )
    report = run_backtest(load_dataset(), cfg)
    if report is None:
        return 1

    output = Path(args.output) if args.output else default_report_path()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, default=str))
    log.info("backtest_report_written", path=str(output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
