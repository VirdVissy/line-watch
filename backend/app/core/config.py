import json
from functools import lru_cache
from typing import Annotated, List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
        protected_namespaces=(),
    )

    database_url: str = Field(
        default="postgresql+psycopg://linewatch:linewatch@localhost:5433/linewatch"
    )
    redis_url: str = Field(default="redis://localhost:6380/0")
    model_path: str = Field(default="./models/wait_time_lgbm.txt")
    environment: str = Field(default="local")
    # NoDecode: keep the raw env string away from pydantic-settings' JSON
    # decoder so the validator below can accept either a JSON array or a
    # plain comma-separated list.
    cors_origins: Annotated[List[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )
    log_level: str = Field(default="INFO")
    google_places_api_key: str | None = Field(default=None)

    # Cache TTLs (seconds). Tuned to balance freshness with backend load.
    # Predictions are most expensive to compute (60s); venue lists shorter
    # because user reports change them; recent reports shortest since the
    # whole point is freshness.
    cache_ttl_predictions: int = 60
    cache_ttl_venues_nearby: int = 30
    cache_ttl_recent_reports: int = 15
    cache_ttl_stats: int = 30

    # Geospatial search bounds. Default 2km covers a typical urban
    # neighborhood; max 10km keeps PostGIS index scans cheap.
    nearby_default_radius_m: int = 2000
    nearby_max_radius_m: int = 10000

    # Reports older than this are excluded from live-wait aggregation.
    # Lines change fast: 90 minutes balances staleness against having
    # enough samples to compute a meaningful average.
    report_recency_window_minutes: int = 90
    # Suppress the live average until a venue has at least this many reports
    # inside the window (1 = show on the first report).
    min_reports_for_live: int = 1

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, v):
        if isinstance(v, str):
            s = v.strip()
            if s.startswith("["):
                return json.loads(s)
            return [part.strip() for part in s.split(",") if part.strip()]
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
