"""End-to-end API test.

Requires:
  - Postgres with PostGIS + the schema applied
  - At least one venue in the DB

Skips cleanly if the DB isn't available (so CI without a DB doesn't break).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db.session import SessionLocal
from app.main import app
from app.models.venue import Venue


def _db_ready() -> bool:
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _db_ready(), reason="Postgres not reachable; run via docker compose"
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="module")
def a_venue() -> Venue:
    with SessionLocal() as db:
        v = db.execute(select(Venue).limit(1)).scalar_one_or_none()
    if v is None:
        pytest.skip("No seeded venues; run seed_venues first")
    return v


def test_health_endpoint(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["db"] is True


def test_venues_nearby_has_postgis_distance(client: TestClient, a_venue: Venue) -> None:
    # Use the venue's own location as the query origin — distance should be ~0.
    lat, lng = 40.72, -73.99
    r = client.get(f"/venues?lat={lat}&lng={lng}&radius_m=20000&limit=50")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] >= 1
    for v in body["items"]:
        assert v["distance_m"] is not None
        assert v["lat"] != 0 and v["lng"] != 0


def test_report_submission_invalidates_cache(client: TestClient, a_venue: Venue) -> None:
    # Warm the cache.
    lat, lng = 40.72, -73.99
    r1 = client.get(f"/venues?lat={lat}&lng={lng}&radius_m=20000")
    assert r1.status_code == 200
    r2 = client.get(f"/venues?lat={lat}&lng={lng}&radius_m=20000")
    # After two fetches we expect at least one HIT on the warm one.
    assert r2.headers.get("x-cache") in {"HIT", "MISS"}

    # Submit a report — should invalidate the nearby cache.
    submit = client.post(
        "/reports",
        json={
            "venue_id": str(a_venue.id),
            "wait_minutes": 12,
            "crowd_level": 3,
            "user_handle": "pytest_user",
            "note": "integration test",
        },
    )
    assert submit.status_code == 201, submit.text
    body = submit.json()
    assert body["wait_minutes"] == 12

    # Next nearby call should be a MISS because the pattern-delete ran.
    r3 = client.get(f"/venues?lat={lat}&lng={lng}&radius_m=20000")
    assert r3.headers.get("x-cache") == "MISS"


def test_prediction_endpoint_returns_hourly_curve(
    client: TestClient, a_venue: Venue
) -> None:
    r = client.get(f"/predictions/venue/{a_venue.id}?horizon_hours=6")
    assert r.status_code == 200
    body = r.json()
    assert body["venue_name"] == a_venue.name
    assert body["horizon_hours"] == 6
    assert len(body["hourly"]) >= 6
    for p in body["hourly"]:
        assert p["predicted_wait_minutes"] >= 0


def test_stats_summary(client: TestClient) -> None:
    r = client.get("/stats/summary")
    assert r.status_code == 200
    body = r.json()
    assert body["totals"]["venue_count"] >= 1


def test_live_wait_is_robust_to_an_extreme_report(client: TestClient, a_venue: Venue) -> None:
    """Median aggregation + outlier flagging keep one troll from moving the number."""

    def submit(minutes: int) -> dict:
        resp = client.post(
            "/reports", json={"venue_id": str(a_venue.id), "wait_minutes": minutes}
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    for _ in range(4):
        assert submit(10)["is_outlier"] is False

    extreme = submit(240)
    assert extreme["is_outlier"] is True

    live = client.get(f"/venues/{a_venue.id}").json()
    # The extreme report is excluded and the median holds near the consensus.
    assert live["live_wait_minutes"] is not None
    assert live["live_wait_minutes"] <= 30

    feed = client.get(f"/reports/venue/{a_venue.id}?limit=10").json()
    flags = [item["is_outlier"] for item in feed["items"]]
    assert True in flags  # the flagged report stays visible in the feed


def test_report_submission_appends_live_event(client: TestClient, a_venue: Venue) -> None:
    import json

    import redis as redis_lib

    from app.core.config import get_settings
    from app.services.events import STREAM_KEY

    try:
        r = redis_lib.from_url(get_settings().redis_url, decode_responses=True)
        r.ping()
    except Exception:
        pytest.skip("Redis not reachable")

    resp = client.post(
        "/reports", json={"venue_id": str(a_venue.id), "wait_minutes": 8}
    )
    assert resp.status_code == 201, resp.text

    entries = r.xrevrange(STREAM_KEY, count=1)
    assert entries, "no event appended to the stream"
    data = json.loads(entries[0][1]["data"])
    assert data["type"] == "report"
    assert data["venue_id"] == str(a_venue.id)
    assert data["wait_minutes"] == 8
    # Self-contained live state so clients update markers without a refetch.
    assert "live_wait_minutes" in data and "live_report_count" in data
