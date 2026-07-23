"""Generate synthetic crowdsourced wait reports.

Used for two purposes:

1. **Training data** for the LightGBM model — without enough rows we can't
   train anything meaningful in the demo.
2. **Live demo seed** — populates "recent reports" so the frontend has
   something to show on first load.

The generator uses category-aware daily curves (e.g. clubs peak at midnight,
bakeries at 9 AM) modulated by day-of-week effects, so the trained model
learns interpretable temporal structure rather than noise. Curves are indexed
by the venue's local (NYC) clock — matching how the temporal features are
computed in :mod:`app.ml.features`.
"""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta, timezone
from typing import Optional

import numpy as np
from sqlalchemy import delete, select

from app.core.logging import configure_logging, get_logger
from app.db.session import SessionLocal
from app.ml.features import VENUE_TZ
from app.models.report import WaitReport
from app.models.venue import Venue, VenueCategory

log = get_logger(__name__)


# ---- Category-specific daily intensity curves -----------------------------
# Values in [0, 1]. Multiplied by venue popularity to derive expected wait.
DAILY_CURVES: dict[VenueCategory, list[float]] = {
    VenueCategory.bar: [
        0.05, 0.02, 0.01, 0.01, 0.0, 0.0, 0.0, 0.0,  # 0-7
        0.0, 0.0, 0.0, 0.05, 0.10, 0.10, 0.12, 0.15,  # 8-15
        0.20, 0.30, 0.45, 0.60, 0.78, 0.92, 1.00, 0.85,  # 16-23
    ],
    VenueCategory.club: [
        0.50, 0.85, 0.95, 0.65, 0.20, 0.05, 0.0, 0.0,  # 0-7
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,  # 8-15
        0.0, 0.05, 0.10, 0.20, 0.40, 0.65, 0.85, 1.00,  # 16-23
    ],
    VenueCategory.restaurant: [
        0.05, 0.02, 0.01, 0.0, 0.0, 0.0, 0.05, 0.10,  # 0-7
        0.20, 0.30, 0.25, 0.40, 0.85, 0.95, 0.55, 0.30,  # 8-15
        0.30, 0.55, 0.85, 1.00, 0.95, 0.75, 0.45, 0.20,  # 16-23
    ],
    VenueCategory.cafe: [
        0.0, 0.0, 0.0, 0.0, 0.0, 0.05, 0.20, 0.55,  # 0-7
        0.85, 1.00, 0.90, 0.75, 0.70, 0.55, 0.45, 0.40,  # 8-15
        0.35, 0.30, 0.20, 0.10, 0.05, 0.02, 0.0, 0.0,  # 16-23
    ],
    VenueCategory.bakery: [
        0.0, 0.0, 0.0, 0.0, 0.0, 0.10, 0.40, 0.80,  # 0-7
        1.00, 0.95, 0.85, 0.75, 0.70, 0.65, 0.60, 0.55,  # 8-15
        0.50, 0.45, 0.35, 0.20, 0.10, 0.05, 0.02, 0.0,  # 16-23
    ],
    VenueCategory.music_venue: [
        0.30, 0.55, 0.40, 0.10, 0.0, 0.0, 0.0, 0.0,  # 0-7
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.05,  # 8-15
        0.10, 0.15, 0.25, 0.45, 0.70, 0.95, 1.00, 0.85,  # 16-23
    ],
    VenueCategory.speakeasy: [
        0.30, 0.55, 0.65, 0.30, 0.05, 0.0, 0.0, 0.0,  # 0-7
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.05,  # 8-15
        0.10, 0.20, 0.35, 0.55, 0.75, 0.95, 1.00, 0.80,  # 16-23
    ],
    VenueCategory.rooftop: [
        0.20, 0.30, 0.20, 0.05, 0.0, 0.0, 0.0, 0.0,  # 0-7
        0.0, 0.0, 0.0, 0.10, 0.20, 0.30, 0.30, 0.35,  # 8-15
        0.45, 0.65, 0.85, 1.00, 0.95, 0.85, 0.70, 0.45,  # 16-23
    ],
}

# Day-of-week multiplier (Mon=0..Sun=6).
DOW_MULTIPLIERS: dict[VenueCategory, list[float]] = {
    VenueCategory.bar: [0.55, 0.55, 0.65, 0.85, 1.10, 1.20, 0.85],
    VenueCategory.club: [0.30, 0.25, 0.30, 0.55, 1.20, 1.40, 0.50],
    VenueCategory.restaurant: [0.65, 0.65, 0.70, 0.85, 1.10, 1.20, 1.05],
    VenueCategory.cafe: [1.00, 1.00, 1.00, 1.00, 1.00, 1.10, 1.10],
    VenueCategory.bakery: [0.95, 0.95, 0.95, 0.95, 1.00, 1.20, 1.25],
    VenueCategory.music_venue: [0.45, 0.50, 0.65, 0.85, 1.10, 1.20, 0.85],
    VenueCategory.speakeasy: [0.55, 0.55, 0.70, 0.85, 1.15, 1.25, 0.85],
    VenueCategory.rooftop: [0.55, 0.55, 0.70, 0.90, 1.20, 1.30, 1.00],
}


def expected_wait(venue: Venue, ts: datetime) -> float:
    """Deterministic mean for the wait-time distribution at ``ts`` (UTC)."""

    local = ts.astimezone(VENUE_TZ)
    curve = DAILY_CURVES[venue.category]
    dow_mult = DOW_MULTIPLIERS[venue.category][local.weekday()]
    intensity = curve[local.hour] * dow_mult

    # Capacity-adjusted base — small venues feel a line faster.
    capacity_factor = 1.0
    if venue.capacity:
        capacity_factor = float(np.clip(120.0 / max(venue.capacity, 20), 0.5, 2.5))

    base = (
        2.0  # ambient
        + 50.0 * intensity * (0.4 + 0.6 * venue.popularity_score)
        + 4.0 * (venue.price_tier - 1) * intensity
    )
    return float(base * capacity_factor)


def generate_for_venue(
    venue: Venue,
    *,
    days: int,
    reports_per_day: float,
    end: datetime,
    rng: random.Random,
) -> list[WaitReport]:
    """Generate a synthetic stream of reports for one venue.

    Reports are *more likely* to be filed when the line is long, mimicking
    user behaviour, so the trend features actually carry signal.
    """

    out: list[WaitReport] = []
    start = end - timedelta(days=days)

    avg_gap_minutes = max(int(1440 / max(reports_per_day, 0.1)), 5)
    t = start + timedelta(minutes=rng.randint(0, avg_gap_minutes))

    while t < end:
        mean = expected_wait(venue, t)

        # Probability of a report being filed scales with intensity.
        intensity = mean / 50.0
        if rng.random() < min(0.85, 0.20 + 0.65 * intensity):
            noise = rng.gauss(0, max(3.0, mean * 0.30))
            wait = max(0, int(round(mean + noise)))
            crowd_level = int(np.clip(round(1 + (wait / 18.0)), 1, 5))
            cover = None
            if venue.category in (VenueCategory.club, VenueCategory.music_venue) and wait > 10:
                cover = float(rng.choice([0, 0, 10, 15, 20, 25, 30]))
            out.append(
                WaitReport(
                    venue_id=venue.id,
                    wait_minutes=wait,
                    crowd_level=crowd_level,
                    cover_charge=cover,
                    note=None,
                    reported_at=t,
                )
            )

        # Sample inter-arrival time. Shorter gaps when intensity is high.
        mean_gap = max(avg_gap_minutes / max(1.0, intensity * 2.5), 5)
        gap = max(3, int(rng.expovariate(1.0 / mean_gap)))
        t += timedelta(minutes=gap)

    return out


def main(days: int = 45, reports_per_day: float = 18.0, seed: Optional[int] = 11) -> None:
    configure_logging()
    rng = random.Random(seed)

    end = datetime.now(timezone.utc)
    inserted_total = 0

    with SessionLocal() as db:
        venues = db.execute(select(Venue)).scalars().all()
        if not venues:
            log.error("no_venues_seed_first")
            return

        # Wipe any prior synthetic data so re-runs are deterministic.
        db.execute(delete(WaitReport))
        db.commit()

        for venue in venues:
            reports = generate_for_venue(
                venue, days=days, reports_per_day=reports_per_day, end=end, rng=rng
            )
            db.add_all(reports)
            inserted_total += len(reports)
            db.commit()

    log.info(
        "synthetic_reports_generated",
        venues=len(venues),
        days=days,
        total=inserted_total,
        avg_per_venue=round(inserted_total / max(1, len(venues)), 1),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=45, help="History window to generate.")
    parser.add_argument(
        "--reports-per-day",
        type=float,
        default=18.0,
        help="Average report cadence per venue.",
    )
    parser.add_argument("--seed", type=int, default=11, help="RNG seed for reproducibility.")
    args = parser.parse_args()
    main(days=args.days, reports_per_day=args.reports_per_day, seed=args.seed)
