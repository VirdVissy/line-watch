from app.api.venues import _trend_label
from app.core.config import Settings


def _settings(**env) -> Settings:
    # _env_file=None keeps the developer's real backend/.env out of the test.
    return Settings(_env_file=None, **env)


def test_cors_origins_accepts_json_array():
    s = _settings(cors_origins='["http://a.com", "http://b.com"]')
    assert s.cors_origins == ["http://a.com", "http://b.com"]


def test_cors_origins_accepts_comma_separated(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://a.com, http://b.com,")
    s = Settings(_env_file=None)
    assert s.cors_origins == ["http://a.com", "http://b.com"]


def test_cors_origins_default():
    assert _settings().cors_origins == ["http://localhost:3000"]


def test_trend_label_thresholds():
    assert _trend_label(None, 10.0) is None
    assert _trend_label(10.0, None) is None
    assert _trend_label(20.0, 10.0) == "rising"
    assert _trend_label(10.0, 20.0) == "falling"
    assert _trend_label(12.0, 10.0) == "steady"  # +2 min is within the deadband
