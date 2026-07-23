"""Populate the `venues` table from the Google Places API (New) v1.

Usage:

    export GOOGLE_PLACES_API_KEY=AIza...
    python -m app.scripts.ingest_google_places              # NYC defaults
    python -m app.scripts.ingest_google_places --limit 40   # cap per type

The script iterates over a small set of NYC neighborhood pivot points and for
each one issues Google ``places:searchNearby`` queries across the categories
we care about. Results are mapped to our ``VenueCategory`` enum and upserted
by ``google_place_id`` so re-runs are idempotent.

Google's type list lacks ``speakeasy`` / ``rooftop`` / ``music_venue`` as
first-class options, so we infer those from the place name when it plausibly
applies — imperfect but usually better than force-casting everything to
``bar`` or ``restaurant``.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from dataclasses import dataclass
from typing import Iterable, Optional

import httpx
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import SessionLocal
from app.models.venue import Venue, VenueCategory

log = get_logger(__name__)

PLACES_ENDPOINT = "https://places.googleapis.com/v1/places:searchNearby"

# Field mask: Google charges by SKU tier based on the fields requested, so we
# only ask for what we actually persist. Keep this tight.
FIELD_MASK = ",".join(
    [
        "places.id",
        "places.displayName",
        "places.formattedAddress",
        "places.addressComponents",
        "places.location",
        "places.types",
        "places.primaryType",
        "places.priceLevel",
        "places.userRatingCount",
        "places.editorialSummary",
    ]
)


# NYC pivot points — cluster centers spaced so a 1.5 km radius covers the
# neighborhood without wildly overlapping its neighbors.
NYC_PIVOTS: list[tuple[str, float, float]] = [
    ("West Village", 40.7336, -74.0027),
    ("East Village", 40.7278, -73.9856),
    ("Lower East Side", 40.7185, -73.9875),
    ("Soho", 40.7234, -73.9982),
    ("Flatiron", 40.7410, -73.9896),
    ("Midtown", 40.7549, -73.9840),
    ("Upper East Side", 40.7736, -73.9566),
    ("Upper West Side", 40.7870, -73.9754),
    ("Harlem", 40.8116, -73.9465),
    ("Financial District", 40.7074, -74.0113),
    ("Williamsburg", 40.7154, -73.9573),
    ("Bushwick", 40.6943, -73.9213),
    ("Dumbo", 40.7033, -73.9870),
    ("Park Slope", 40.6721, -73.9780),
    ("Astoria", 40.7644, -73.9235),
]


@dataclass(frozen=True)
class CategorySearch:
    category: VenueCategory
    included_types: tuple[str, ...]


# We run one search per (pivot, category). Google's "included_types" lets us
# intersect with the venue kinds that matter.
CATEGORY_SEARCHES: list[CategorySearch] = [
    CategorySearch(VenueCategory.bar, ("bar", "wine_bar")),
    CategorySearch(VenueCategory.club, ("night_club",)),
    CategorySearch(VenueCategory.restaurant, ("restaurant",)),
    CategorySearch(VenueCategory.cafe, ("cafe", "coffee_shop")),
    CategorySearch(VenueCategory.bakery, ("bakery",)),
]


# Keyword heuristics — a place Google classifies as "bar" named
# "Someone's Rooftop" is almost certainly a rooftop bar in our taxonomy.
NAME_KEYWORDS: list[tuple[VenueCategory, tuple[str, ...]]] = [
    (VenueCategory.rooftop, ("rooftop", "terrace", "penthouse", "sky bar")),
    (VenueCategory.speakeasy, ("speakeasy", "no sign", "hidden", "password")),
    (
        VenueCategory.music_venue,
        (
            "live music",
            "jazz",
            "concert",
            "music hall",
            "club house",
            "comedy",
            "lounge & music",
            "theater",
        ),
    ),
]


def _refine_category(
    base: VenueCategory, name: str, google_types: Iterable[str]
) -> VenueCategory:
    """Upgrade bar/restaurant to a more specific bucket when strongly hinted."""

    lowered = name.lower()
    type_set = {t.lower() for t in google_types}
    for cat, kws in NAME_KEYWORDS:
        if any(kw in lowered for kw in kws):
            # Only override for non-food categories — don't relabel a "Jazz Deli".
            if base in (VenueCategory.bar, VenueCategory.club, VenueCategory.restaurant):
                return cat
    if "night_club" in type_set and base != VenueCategory.club:
        return VenueCategory.club
    return base


_PRICE_MAP = {
    "PRICE_LEVEL_FREE": 1,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}


def _price_tier(raw: Optional[str]) -> int:
    return _PRICE_MAP.get(raw or "", 2)


def _neighborhood(components: list[dict]) -> Optional[str]:
    """Pick the best-matching human-readable neighborhood from addressComponents."""

    preferences = ["neighborhood", "sublocality_level_1", "sublocality", "locality"]
    by_type: dict[str, str] = {}
    for comp in components or []:
        for t in comp.get("types", []):
            by_type.setdefault(t, comp.get("longText") or comp.get("shortText") or "")
    for pref in preferences:
        if by_type.get(pref):
            return by_type[pref]
    return None


def _popularity(rating_count: Optional[int]) -> float:
    """Map userRatingCount → [0, 1] with a log curve so a few mega-popular
    spots don't dominate everything else."""

    if not rating_count or rating_count <= 0:
        return 0.5
    # log10(2) ≈ 0.3 .. log10(10000) = 4 → clamp to 0.15 .. 0.95.
    raw = math.log10(rating_count + 1) / 4.0
    return max(0.15, min(0.95, float(raw)))


def search_nearby(
    client: httpx.Client,
    *,
    api_key: str,
    lat: float,
    lng: float,
    radius_m: int,
    included_types: tuple[str, ...],
    max_count: int,
) -> list[dict]:
    payload = {
        "includedTypes": list(included_types),
        "maxResultCount": min(max_count, 20),  # Google hard cap per call
        "locationRestriction": {
            "circle": {
                "center": {"latitude": lat, "longitude": lng},
                "radius": float(radius_m),
            }
        },
    }
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": FIELD_MASK,
    }
    resp = client.post(PLACES_ENDPOINT, json=payload, headers=headers, timeout=15.0)
    if resp.status_code != 200:
        log.warning(
            "places_request_failed",
            status=resp.status_code,
            body=resp.text[:300],
            types=included_types,
            lat=lat,
            lng=lng,
        )
        return []
    return resp.json().get("places", [])


@dataclass
class IngestCounts:
    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    api_calls: int = 0
    api_places: int = 0


def _upsert(
    db: Session, place: dict, category: VenueCategory, *, dedupe_radius_m: int
) -> str:
    """Insert or update a venue. Returns 'inserted' | 'updated' | 'skipped'."""

    place_id = place.get("id")
    name = (place.get("displayName") or {}).get("text", "").strip()
    location = place.get("location") or {}
    lat = location.get("latitude")
    lng = location.get("longitude")
    if not name or lat is None or lng is None:
        return "skipped"

    address = place.get("formattedAddress")
    neighborhood = _neighborhood(place.get("addressComponents") or [])
    description = (place.get("editorialSummary") or {}).get("text")
    price_tier = _price_tier(place.get("priceLevel"))
    popularity = _popularity(place.get("userRatingCount"))
    refined = _refine_category(category, name, place.get("types") or [])
    point_wkt = f"SRID=4326;POINT({lng} {lat})"

    # 1) Exact match on Google place_id is authoritative.
    existing = None
    if place_id:
        existing = db.execute(
            select(Venue).where(Venue.google_place_id == place_id)
        ).scalar_one_or_none()

    # 2) Fall back to proximity + name match so previously seeded venues don't
    # become duplicates when their Google listing is ingested for the first time.
    if existing is None:
        # Explicit geography cast so ST_DWithin compares in meters rather
        # than relying on an implicit geometry→geography coercion.
        candidate_point = cast(
            func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326),
            Geography(geometry_type="POINT", srid=4326),
        )
        existing = db.execute(
            select(Venue)
            .where(func.lower(Venue.name) == name.lower())
            .where(func.ST_DWithin(Venue.location, candidate_point, dedupe_radius_m))
            .limit(1)
        ).scalar_one_or_none()

    if existing:
        existing.name = name
        existing.category = refined
        existing.address = address
        existing.neighborhood = neighborhood or existing.neighborhood
        existing.description = description or existing.description
        existing.price_tier = price_tier
        existing.popularity_score = popularity
        existing.location = point_wkt
        if place_id and not existing.google_place_id:
            existing.google_place_id = place_id
        return "updated"

    db.add(
        Venue(
            name=name,
            category=refined,
            address=address,
            neighborhood=neighborhood,
            description=description,
            price_tier=price_tier,
            popularity_score=popularity,
            location=point_wkt,
            google_place_id=place_id,
        )
    )
    return "inserted"


def run(
    *,
    api_key: str,
    pivots: list[tuple[str, float, float]],
    radius_m: int,
    per_type_limit: int,
    dedupe_radius_m: int,
    sleep_between: float,
) -> IngestCounts:
    counts = IngestCounts()
    seen_place_ids: set[str] = set()

    with httpx.Client() as client, SessionLocal() as db:
        for pivot_name, lat, lng in pivots:
            for search in CATEGORY_SEARCHES:
                places = search_nearby(
                    client,
                    api_key=api_key,
                    lat=lat,
                    lng=lng,
                    radius_m=radius_m,
                    included_types=search.included_types,
                    max_count=per_type_limit,
                )
                counts.api_calls += 1
                counts.api_places += len(places)
                for place in places:
                    pid = place.get("id")
                    if pid and pid in seen_place_ids:
                        counts.skipped += 1
                        continue
                    if pid:
                        seen_place_ids.add(pid)
                    result = _upsert(
                        db, place, search.category, dedupe_radius_m=dedupe_radius_m
                    )
                    if result == "inserted":
                        counts.inserted += 1
                    elif result == "updated":
                        counts.updated += 1
                    else:
                        counts.skipped += 1
                # Gentle pacing — Google's default QPM is generous but flaky at bursts.
                if sleep_between:
                    time.sleep(sleep_between)
            log.info(
                "pivot_done",
                pivot=pivot_name,
                inserted=counts.inserted,
                updated=counts.updated,
                api_calls=counts.api_calls,
            )
            db.commit()
    return counts


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--radius-m",
        type=int,
        default=1500,
        help="Search radius per pivot point in meters (default 1500).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=15,
        help="Max results per (pivot, category) pair — Google caps at 20.",
    )
    parser.add_argument(
        "--dedupe-radius-m",
        type=int,
        default=80,
        help="Proximity window for name-based dedupe against existing venues.",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=0.15,
        help="Seconds to sleep between Google API calls.",
    )
    args = parser.parse_args()

    settings = get_settings()
    api_key = settings.google_places_api_key
    if not api_key:
        log.error("missing_api_key", hint="Set GOOGLE_PLACES_API_KEY in the environment.")
        sys.exit(2)

    counts = run(
        api_key=api_key,
        pivots=NYC_PIVOTS,
        radius_m=args.radius_m,
        per_type_limit=args.limit,
        dedupe_radius_m=args.dedupe_radius_m,
        sleep_between=args.sleep,
    )
    log.info(
        "ingest_done",
        inserted=counts.inserted,
        updated=counts.updated,
        skipped=counts.skipped,
        api_calls=counts.api_calls,
        api_places=counts.api_places,
    )


if __name__ == "__main__":
    main()
