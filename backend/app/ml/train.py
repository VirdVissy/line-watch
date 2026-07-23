"""Train a LightGBM regressor for wait-time prediction.

Run as a module:

    python -m app.ml.train --tune

Behaviour:

* Pulls all `wait_reports` joined to their `venues` from Postgres.
* Builds the canonical feature matrix via :mod:`app.ml.features`.
* Splits chronologically (last 15% as validation) so we measure how the model
  generalises forward in time, not just to held-out points.
* Optionally runs an Optuna search over a small but useful LightGBM space.
* Saves the booster (text format) and a feature-list manifest next to it.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import lightgbm as lgb
import numpy as np
import optuna
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import SessionLocal
from app.ml.features import FEATURE_NAMES, FEATURE_VERSION, build_training_frame

log = get_logger(__name__)

# Sensible untuned defaults — also what the walk-forward backtest
# (app.ml.backtest) retrains with per fold, so its numbers reflect the
# pipeline users actually get without an Optuna run.
DEFAULT_PARAMS: dict = {
    "objective": "regression",
    "metric": "mae",
    "verbosity": -1,
    "learning_rate": 0.06,
    "num_leaves": 48,
    "max_depth": -1,
    "min_data_in_leaf": 20,
    "feature_fraction": 0.85,
    "bagging_fraction": 0.85,
    "bagging_freq": 1,
    "lambda_l1": 0.1,
    "lambda_l2": 0.1,
}

# (alpha, artifact suffix) for the quantile companion models.
QUANTILES: tuple[tuple[float, str], ...] = ((0.10, "p10"), (0.90, "p90"))


def load_dataset() -> pd.DataFrame:
    sql = text(
        """
        SELECT
            r.reported_at,
            r.wait_minutes,
            r.venue_id::text AS venue_id,
            v.category::text AS category,
            v.price_tier,
            v.popularity_score,
            v.capacity
        FROM wait_reports r
        JOIN venues v ON v.id = r.venue_id
        WHERE NOT r.is_outlier
        ORDER BY r.reported_at ASC
        """
    )
    with SessionLocal() as db:
        rows = db.execute(sql).mappings().all()
    return pd.DataFrame([dict(r) for r in rows])


def chronological_split(
    X: pd.DataFrame, y: pd.Series, val_fraction: float = 0.15
) -> tuple[pd.DataFrame, pd.Series, pd.DataFrame, pd.Series]:
    n = len(X)
    cutoff = int(n * (1.0 - val_fraction))
    return X.iloc[:cutoff], y.iloc[:cutoff], X.iloc[cutoff:], y.iloc[cutoff:]


def evaluate(
    booster: lgb.Booster, X_val: pd.DataFrame, y_val: pd.Series
) -> dict[str, float]:
    preds = np.clip(booster.predict(X_val), 0, None)
    mae = float(mean_absolute_error(y_val, preds))
    rmse = float(np.sqrt(mean_squared_error(y_val, preds)))
    bias = float(np.mean(preds - y_val))
    return {"mae": mae, "rmse": rmse, "bias": bias}


def fit(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    params: dict,
    num_boost_round: int = 600,
) -> lgb.Booster:
    train_set = lgb.Dataset(X_train, label=y_train)
    # Early stopping needs a validation set; with a tiny dataset (empty val
    # split) fall back to a plain fixed-round fit instead of crashing.
    eval_kwargs: dict = {}
    if len(X_val):
        val_set = lgb.Dataset(X_val, label=y_val, reference=train_set)
        eval_kwargs = {
            "valid_sets": [val_set],
            "valid_names": ["val"],
            "callbacks": [lgb.early_stopping(40), lgb.log_evaluation(0)],
        }
    booster = lgb.train(params, train_set, num_boost_round=num_boost_round, **eval_kwargs)
    return booster


def tune(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    n_trials: int = 30,
) -> dict:
    def objective(trial: optuna.Trial) -> float:
        params = {
            "objective": "regression",
            "metric": "mae",
            "verbosity": -1,
            "boosting_type": "gbdt",
            "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.2, log=True),
            "num_leaves": trial.suggest_int("num_leaves", 16, 128),
            "max_depth": trial.suggest_int("max_depth", -1, 12),
            "min_data_in_leaf": trial.suggest_int("min_data_in_leaf", 5, 60),
            "feature_fraction": trial.suggest_float("feature_fraction", 0.6, 1.0),
            "bagging_fraction": trial.suggest_float("bagging_fraction", 0.6, 1.0),
            "bagging_freq": trial.suggest_int("bagging_freq", 0, 7),
            "lambda_l1": trial.suggest_float("lambda_l1", 1e-8, 5.0, log=True),
            "lambda_l2": trial.suggest_float("lambda_l2", 1e-8, 5.0, log=True),
        }
        booster = fit(X_train, y_train, X_val, y_val, params, num_boost_round=400)
        return evaluate(booster, X_val, y_val)["mae"]

    sampler = optuna.samplers.TPESampler(seed=7)
    study = optuna.create_study(direction="minimize", sampler=sampler)
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
    log.info("optuna_best", value=study.best_value, params=study.best_params)

    best = {
        "objective": "regression",
        "metric": "mae",
        "verbosity": -1,
        "boosting_type": "gbdt",
        **study.best_params,
    }
    return best


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser()
    parser.add_argument("--tune", action="store_true", help="Run Optuna tuning")
    parser.add_argument("--trials", type=int, default=25)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    settings = get_settings()
    output_path = Path(args.output or settings.model_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    log.info("loading_dataset")
    raw = load_dataset()
    if raw.empty:
        log.error("no_training_data")
        return
    log.info("dataset_loaded", rows=len(raw), venues=int(raw["venue_id"].nunique()))

    X, y = build_training_frame(raw)
    X_tr, y_tr, X_val, y_val = chronological_split(X, y, val_fraction=0.15)
    log.info("split", train=len(X_tr), val=len(X_val), features=len(FEATURE_NAMES))

    if args.tune and len(X_val) > 50:
        params = tune(X_tr, y_tr, X_val, y_val, n_trials=args.trials)
    else:
        params = dict(DEFAULT_PARAMS)

    booster = fit(X_tr, y_tr, X_val, y_val, params, num_boost_round=800)
    metrics = evaluate(booster, X_val, y_val) if len(X_val) else {}
    log.info("trained", **metrics)

    booster.save_model(str(output_path))

    # Quantile companions — same tuned tree params, different objective.
    # P10 gives us a lower bound and P90 an upper bound, so the UI can show
    # a confidence band around the median forecast.
    quantile_paths: dict[str, str] = {}
    for alpha, suffix in QUANTILES:
        q_params = {**params, "objective": "quantile", "alpha": alpha, "metric": "quantile"}
        q_booster = fit(X_tr, y_tr, X_val, y_val, q_params, num_boost_round=500)
        q_path = output_path.with_name(f"{output_path.stem}_{suffix}.txt")
        q_booster.save_model(str(q_path))
        quantile_paths[suffix] = str(q_path)
        log.info("quantile_model_saved", alpha=alpha, path=str(q_path))

    trained_at = datetime.now(timezone.utc)
    manifest = {
        "trained_at": trained_at.isoformat(),
        "rows": int(len(raw)),
        "feature_names": FEATURE_NAMES,
        "feature_version": FEATURE_VERSION,
        "params": params,
        "metrics": metrics,
        # Timestamped so /health and prediction payloads distinguish retrains.
        "model_version": f"{output_path.stem}@{trained_at:%Y%m%d-%H%M}",
        "quantile_paths": quantile_paths,
    }
    with open(output_path.with_suffix(".manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    log.info("model_saved", path=str(output_path))


if __name__ == "__main__":
    main()
