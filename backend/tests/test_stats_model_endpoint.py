"""GET /stats/model serves the backtest report file (no DB required)."""

import json

from fastapi.testclient import TestClient

import app.api.stats as stats_module
from app.main import app


def test_model_report_unavailable_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(
        stats_module, "default_report_path", lambda: tmp_path / "missing.json"
    )
    client = TestClient(app)
    body = client.get("/stats/model").json()
    assert body == {"available": False, "report": None}


def test_model_report_served_when_present(tmp_path, monkeypatch):
    path = tmp_path / "backtest_report.json"
    path.write_text(json.dumps({"schema_version": 1, "overall": {"n_eval": 42}}))
    monkeypatch.setattr(stats_module, "default_report_path", lambda: path)
    client = TestClient(app)
    body = client.get("/stats/model").json()
    assert body["available"] is True
    assert body["report"]["overall"]["n_eval"] == 42


def test_model_report_handles_corrupt_file(tmp_path, monkeypatch):
    path = tmp_path / "backtest_report.json"
    path.write_text("{not json")
    monkeypatch.setattr(stats_module, "default_report_path", lambda: path)
    client = TestClient(app)
    assert client.get("/stats/model").json()["available"] is False
