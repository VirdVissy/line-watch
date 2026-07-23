"""Regression test for the slowapi + future-annotations body-binding bug.

With `from __future__ import annotations` in the router module, the
rate-limit wrapper made FastAPI resolve the `WaitReportCreate` annotation in
slowapi's namespace, so the JSON body was bound as a *query* parameter and
every submission 422'd. This test needs no database: it only checks where
validation errors say the payload lives.
"""

from fastapi.testclient import TestClient

from app.main import app


def test_report_payload_binds_as_body_not_query():
    client = TestClient(app)
    resp = client.post("/reports", json={})  # invalid on purpose
    assert resp.status_code == 422
    locations = [tuple(err["loc"]) for err in resp.json()["detail"]]
    assert all(loc[0] == "body" for loc in locations), locations
    # The broken binding manifested as a single missing "query.payload" field.
    assert ("query", "payload") not in locations
