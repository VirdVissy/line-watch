import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api import events, health, predictions, reports, stats, venues
from app.core.config import get_settings
from app.core.limits import limiter
from app.core.logging import configure_logging, get_logger
from app.ml.predictor import get_predictor

configure_logging()
log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    log.info("starting", environment=settings.environment)
    # Warm singletons so the first request doesn't pay the load cost.
    get_predictor()
    yield
    log.info("stopping")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Line Watch API",
        description=(
            "Crowdsourced wait times for NYC venues with ML-powered predictions. "
            "Backed by PostGIS for geospatial queries, Redis for caching, and "
            "LightGBM for forecasting."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        # The API is anonymous — no cookies or auth headers — so don't opt
        # into credentialed CORS.
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Cache", "X-Query-Ms", "X-Request-Ms"],
    )
    # Payloads like /venues easily top 10KB once markers carry predictions.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.middleware("http")
    async def _timing_header(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
        return response

    app.include_router(health.router)
    app.include_router(venues.router)
    app.include_router(reports.router)
    app.include_router(predictions.router)
    app.include_router(stats.router)
    app.include_router(events.router)

    @app.get("/", tags=["meta"])
    def root():
        return {
            "service": "line-watch-api",
            "docs": "/docs",
            "endpoints": [
                "/venues",
                "/reports",
                "/predictions/venue/{id}",
                "/stats/summary",
                "/stats/model",
                "/events/stream",
                "/health",
            ],
        }

    return app


app = create_app()
