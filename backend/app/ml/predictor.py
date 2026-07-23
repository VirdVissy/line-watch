"""Inference-time wrapper around the trained LightGBM booster."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

import lightgbm as lgb
import numpy as np
import pandas as pd

from app.core.config import get_settings
from app.core.logging import get_logger
from app.ml.features import (
    FEATURE_NAMES,
    FEATURE_VERSION,
    VenueContext,
    inference_features,
    to_venue_local,
)

log = get_logger(__name__)


class Predictor:
    """Lazy-loaded singleton that hides booster state behind a small API."""

    def __init__(self) -> None:
        self._booster: Optional[lgb.Booster] = None
        self._booster_p10: Optional[lgb.Booster] = None
        self._booster_p90: Optional[lgb.Booster] = None
        self._manifest: dict = {}
        self._lock = threading.Lock()
        self._warned_missing = False

    @property
    def loaded(self) -> bool:
        return self._booster is not None

    @property
    def has_quantiles(self) -> bool:
        return self._booster_p10 is not None and self._booster_p90 is not None

    @property
    def model_version(self) -> str:
        return self._manifest.get("model_version", "untrained")

    def load(self) -> None:
        path = Path(get_settings().model_path)
        if not path.exists():
            # Re-checked on every call so a model trained after boot is picked
            # up automatically, but only logged once to avoid per-request spam.
            if not self._warned_missing:
                log.warning("model_missing", path=str(path))
                self._warned_missing = True
            return
        with self._lock:
            self._booster = lgb.Booster(model_file=str(path))
            manifest_path = path.with_suffix(".manifest.json")
            if manifest_path.exists():
                self._manifest = json.loads(manifest_path.read_text())
            else:
                # Bare model file with no manifest: trust it as current.
                self._manifest = {
                    "model_version": path.stem,
                    "feature_names": FEATURE_NAMES,
                    "feature_version": FEATURE_VERSION,
                }

            # Refuse to serve a model whose features don't match what we'd build at
            # inference time — silent column drift produces silently-wrong predictions.
            manifest_features = self._manifest.get("feature_names")
            if manifest_features and list(manifest_features) != list(FEATURE_NAMES):
                self._booster = None
                self._manifest = {}
                log.error(
                    "model_feature_mismatch",
                    path=str(path),
                    manifest=list(manifest_features),
                    expected=list(FEATURE_NAMES),
                )
                return

            # Same guard for semantic drift: identical column names whose
            # meaning changed (e.g. UTC → venue-local hours) are just as wrong.
            manifest_version = self._manifest.get("feature_version")
            if manifest_version != FEATURE_VERSION:
                self._booster = None
                self._manifest = {}
                log.error(
                    "model_feature_version_mismatch",
                    path=str(path),
                    manifest_version=manifest_version,
                    expected=FEATURE_VERSION,
                    hint="retrain with `python -m app.ml.train`",
                )
                return

            # Optional quantile companions.
            for attr, suffix in (("_booster_p10", "p10"), ("_booster_p90", "p90")):
                q_path = path.with_name(f"{path.stem}_{suffix}.txt")
                if q_path.exists():
                    setattr(self, attr, lgb.Booster(model_file=str(q_path)))
        self._warned_missing = False
        log.info(
            "model_loaded",
            path=str(path),
            version=self.model_version,
            quantiles=self.has_quantiles,
        )

    def reload(self) -> None:
        self._booster = None
        self._booster_p10 = None
        self._booster_p90 = None
        self.load()

    def _ensure(self) -> None:
        if self._booster is None:
            self.load()

    def predict_many_current(
        self,
        *,
        entries: list[tuple[VenueContext, list[tuple[datetime, int]]]],
        ts: Optional[datetime] = None,
    ) -> list[float]:
        """Vectorised 'right now' prediction for a batch of venues.

        Builds one 2-D frame and issues a single booster.predict call.
        """

        self._ensure()
        ref_ts = ts or datetime.now(timezone.utc)
        if self._booster is None or not entries:
            return [_heuristic_fallback(ref_ts, ctx, recent) for ctx, recent in entries]
        batch = pd.DataFrame(
            [
                inference_features(ts=ref_ts, venue=ctx, recent_reports=recent)
                for ctx, recent in entries
            ],
            columns=FEATURE_NAMES,
        )
        preds = self._booster.predict(batch)
        return [float(max(0.0, p)) for p in preds]

    def predict_curve_from(
        self,
        *,
        venue: VenueContext,
        recent_reports: list[tuple[datetime, int]],
        horizon_hours: int,
        step_minutes: int,
        anchor: datetime,
        extra_timestamps: Optional[list[datetime]] = None,
    ) -> list[tuple[datetime, float, Optional[float], Optional[float]]]:
        """Curve + arbitrary extra points, all in a single batched inference."""

        steps = max(1, int(horizon_hours * 60 / step_minutes))
        curve_ts = [anchor + timedelta(minutes=i * step_minutes) for i in range(steps + 1)]
        timestamps = [*(extra_timestamps or []), *curve_ts]
        return self._predict_timestamps(
            timestamps=timestamps, venue=venue, recent_reports=recent_reports
        )

    def _predict_timestamps(
        self,
        *,
        timestamps: list[datetime],
        venue: VenueContext,
        recent_reports: list[tuple[datetime, int]],
    ) -> list[tuple[datetime, float, Optional[float], Optional[float]]]:
        """Return a full forecast curve using batched booster calls.

        For a 12h/60-minute curve this is 13 rows × (1-3) boosters in 1-3
        predict calls instead of 13 individual inferences.
        """

        self._ensure()
        if not timestamps:
            return []
        if self._booster is None:
            return [
                (ts, _heuristic_fallback(ts, venue, recent_reports), None, None)
                for ts in timestamps
            ]

        batch = pd.DataFrame(
            [
                inference_features(ts=ts, venue=venue, recent_reports=recent_reports)
                for ts in timestamps
            ],
            columns=FEATURE_NAMES,
        )
        medians = np.clip(self._booster.predict(batch), 0, None)
        p10s = (
            np.clip(self._booster_p10.predict(batch), 0, None)
            if self._booster_p10 is not None
            else None
        )
        p90s = (
            np.clip(self._booster_p90.predict(batch), 0, None)
            if self._booster_p90 is not None
            else None
        )
        out: list[tuple[datetime, float, Optional[float], Optional[float]]] = []
        for i, ts in enumerate(timestamps):
            med = float(medians[i])
            p10 = float(p10s[i]) if p10s is not None else None
            p90 = float(p90s[i]) if p90s is not None else None
            # Enforce monotonic ordering of the quantile bands.
            if p10 is not None and p10 > med:
                p10 = med
            if p90 is not None and p90 < med:
                p90 = med
            out.append((ts, med, p10, p90))
        return out


def _heuristic_fallback(
    ts: datetime,
    venue: VenueContext,
    recent_reports: Iterable[tuple[datetime, int]],
) -> float:
    """Used only when the model file is missing — keeps the API responsive."""

    waits = [w for _, w in recent_reports]
    if waits:
        return float(np.mean(waits))
    local = to_venue_local(ts)
    base = 5 + (venue.popularity_score * 25.0) + (venue.price_tier * 2.0)
    if local.hour >= 22 or local.hour <= 2:
        base *= 1.6
    if local.weekday() >= 4:
        base *= 1.3
    return float(base)


_predictor: Optional[Predictor] = None


def get_predictor() -> Predictor:
    global _predictor
    if _predictor is None:
        _predictor = Predictor()
        _predictor.load()
    return _predictor
