# Line Watch

A full-stack app that maps NYC nightlife and food venues, surfaces **crowdsourced wait times** in real time, and serves **ML-powered forecasts** of how long a line will be over the next 12 hours.

- **Backend** — FastAPI + PostGIS (geospatial venue search) + Redis (sub-100 ms cache) + LightGBM (forecasting).
- **ML** — LightGBM regression on venue-local cyclical time features, venue static attributes, and rolling crowd-sourced trend signals. Optuna for hyperparameter tuning, quantile companion models for P10–P90 bands.
- **Frontend** — Next.js (App Router) + TypeScript + Tailwind + Mapbox GL + Recharts.

---

## Architecture

```
┌─────────────────┐       ┌────────────────────┐       ┌──────────────────┐
│  Next.js        │──────▶│  FastAPI           │──────▶│  PostGIS         │
│  Mapbox GL UI   │◀──────│  pydantic schemas  │       │  venues, reports │
│  SWR + recharts │       │  PostGIS / GeoAlc. │       └──────────────────┘
└─────────────────┘       │  LightGBM predictor│       ┌──────────────────┐
                          │  Redis cache       │──────▶│  Redis           │
                          └────────────────────┘       └──────────────────┘
                                   │
                                   ▼
                        models/wait_time_lgbm.txt
                        (+ _p10/_p90 quantiles + .manifest.json)
```

Ports differ by environment so Docker and local dev can run side by side:

|            | Docker (compose)        | Local dev |
|------------|-------------------------|-----------|
| Frontend   | <http://localhost:3001> | <http://localhost:3000> |
| Backend    | <http://localhost:8001> | <http://localhost:8000> |
| PostGIS    | localhost:5433          | localhost:5433 (same container) |
| Redis      | localhost:6380          | localhost:6380 (same container) |

### Data model (PostGIS)

| Table          | Notable columns |
|----------------|-----------------|
| `venues`       | `location GEOGRAPHY(POINT, 4326)` with **GiST** index, `category` enum, `popularity_score`, `price_tier`, `capacity`, optional `google_place_id` |
| `wait_reports` | `venue_id`, `wait_minutes`, `crowd_level`, `cover_charge`, `reported_at` (composite index on `(venue_id, reported_at)`), `is_outlier` |
| `users`        | optional `handle` for attribution + `report_count` for future reputation weighting |

The `venues` GiST index lets `GET /venues?lat=..&lng=..&radius_m=..` resolve `ST_DWithin` against thousands of points in single-digit milliseconds. Live wait state is computed in the same query via a `recent` CTE — no N+1, no app-side join.

### Robust live aggregation

Crowdsourced numbers need to survive bad actors, so the "live wait" is not a mean:

- **Median, not average** — `percentile_cont(0.5)` everywhere a live wait is shown (nearby search, venue detail, trend deltas, busiest/fastest stats), so one wild report barely moves the number.
- **Outlier flagging at ingest** — a report deviating from the venue's recent consensus by more than 3.5 robust (MAD-based) standard deviations is stored with `is_outlier = true`: still visible in the feed (marked), but excluded from live medians, trend signals, *and model training*. Guardrails: at least 4 recent reports required to judge, a floored MAD scale, and small absolute deviations (< 15 min) are never flagged — a 2 → 12 minute jump is plausible line growth even if it's "many MADs" away. The submitter is told when their report was flagged.
- **Per-reporter dedup** — signed-in reporters count once (their latest report) in the live window, so one handle can't stack the median. Anonymous reports have no stable identity and count individually; the per-IP rate limit (10/min) is the backstop there.

### Caching

Redis keys mirror endpoint shape:

- `venues:nearby:{lat4}:{lng4}:{radius}:{categories}:{limit}` — 30 s TTL
- `predict:{venue_id}:{horizon}:{step}` — 60 s TTL
- `stats:summary` — 30 s TTL

Submitting a report calls `delete_pattern` on the affected keys so the UI never serves stale predictions for a venue that just got new data. Redis being down degrades gracefully (cache misses + a reconnect with backoff), it never takes requests down with it.

### Live updates (SSE over Redis Streams)

Accepted reports are appended to a capped Redis Stream and pushed to browsers over **server-sent events** (`GET /events/stream`), so markers recolor and the detail feed refreshes the moment someone reports — no waiting for the 30 s poll:

- Events are **self-contained** (they carry the venue's fresh live median and report count), so clients update in place without a refetch.
- **Reconnects replay missed events**: EventSource resends `Last-Event-ID` and the server resumes the stream from that entry — the reason for Streams over pub/sub. The tradeoff (one Redis connection per subscriber vs. shared fan-out) is documented in `app/services/events.py`.
- SSE is an accelerant, not the source of truth: polling continues underneath, and everything works with Redis down (the stream just idles with heartbeats).

### ML pipeline

`app/ml/features.py` defines a **single canonical feature ordering** used by both training and inference, eliminating column drift:

- **Cyclical temporal** — `hour_sin/cos`, `dow_sin/cos`, `month_sin/cos`, all computed on the **venue-local clock** (America/New_York) so "Friday night" means Friday night in NYC, not UTC
- **Discrete temporal** — `is_weekend`, `is_friday_or_saturday_night`, `is_late_night`
- **Venue static** — `price_tier`, `popularity_score`, `log(capacity)`, one-hot category
- **Rolling trend** — `recent_avg_wait_30m`, `recent_avg_wait_2h`, `report_count_2h`, `minutes_since_last_report`

Training (`app/ml/train.py`) orders rows **globally by time** and holds out the last 15 % so validation MAE reflects forward generalisation, not interpolation. `--tune` runs an Optuna TPE search across the standard LightGBM space (`learning_rate`, `num_leaves`, `min_data_in_leaf`, `feature_fraction`, `bagging_*`, `lambda_l1/l2`) with early stopping on validation MAE. Two quantile-objective companions (α = 0.10 / 0.90) provide the P10–P90 band the UI draws around the median forecast.

Inference (`app/ml/predictor.py`) is a thread-safe singleton with a heuristic fallback if the model file is missing — the API stays responsive even before the first training run. The manifest carries `feature_names` **and** a `FEATURE_VERSION`; a model that doesn't match either is refused at load rather than silently mispredicting, and the Docker entrypoint (`python -m app.ml.check_model`) retrains automatically when that happens.

The training-frame builder explicitly **excludes the current row's label** from its trend features, so we never leak `y` into `X`.

### Walk-forward backtesting & calibration

`python -m app.ml.backtest` answers "how good is this actually?" the way a deployed system should be judged:

- **Rolling-origin retraining** — for each fold origin `T`, retrain on everything strictly before `T`, then predict every real report that arrived in `(T, T+12h]` using **only the information a live server had at `T`** (the venue's prior 6 h of reports — the same window `/predictions` loads). That surfaces how trend features go stale with horizon, which row-wise cross-validation structurally cannot see.
- **Three baselines + skill scores** — persistence (the live median at `T`), the model-less heuristic fallback, and a (category × local-hour) climatology. A model is only as good as its margin over "assume nothing changes."
- **Quantile calibration** — empirical P10–P90 coverage vs the nominal 80%, one-sided miss rates, and mean band width (sharpness), because coverage alone is gameable with arbitrarily wide bands.
- Results (MAE/RMSE/bias overall, by horizon bucket, by category, per fold) land in `models/backtest_report.json`, are served at `GET /stats/model`, and render as a "forecast model" card in the UI menu. Ground truth is individual crowdsourced reports — inherently noisy — so MAE is best read relative to the baselines.

CI runs a miniature backtest (2 folds over 3 days of synthetic data) on every push, so the evaluation pipeline itself can't rot.

---

## Quickstart (Docker)

```bash
git clone <this repo> line-watch && cd line-watch
cp frontend/.env.example frontend/.env.local   # add your Mapbox token
docker compose up --build
```

The backend container will:

1. Run Alembic migrations (creates the PostGIS extension + tables).
2. Seed 53 real NYC venues (`app/scripts/seed_venues.py`).
3. Generate ~45 days of synthetic wait reports with realistic per-category daily curves (`app/scripts/generate_synthetic_reports.py`).
4. Train the LightGBM model — skipped on later boots if the persisted model matches the current feature schema (`FORCE_RETRAIN=1` overrides).
5. Start uvicorn.

Then open <http://localhost:3001>.

> Without a Mapbox token the map renders a friendly placeholder — the rest of the UI (menu list, predictions, report submission) still works.

## Quickstart (local, no Docker)

```bash
# DB + Redis
docker compose up -d postgres redis

# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env

alembic upgrade head
python -m app.scripts.seed_venues
python -m app.scripts.generate_synthetic_reports
python -m app.ml.train --tune --trials 25
uvicorn app.main:app --reload

# Frontend (new terminal)
cd ../frontend
npm install
cp .env.example .env.local   # add Mapbox token
npm run dev
```

### Real venue data (optional)

`app/scripts/ingest_google_places.py` populates venues from the Google Places API (New) across 15 NYC neighborhood pivots, mapping Google types onto the app's category taxonomy and upserting by `google_place_id`:

```bash
export GOOGLE_PLACES_API_KEY=...   # restrict the key to the Places API (New)
python -m app.scripts.ingest_google_places --limit 15
```

## Development

```bash
# Backend (from backend/)
pytest -q                 # unit tests; integration tests skip without Postgres
ruff check app tests

# Frontend (from frontend/)
npm run lint && npm run typecheck && npm run build
```

CI (`.github/workflows/ci.yml`) runs ruff + the full pytest suite against real PostGIS/Redis services — including migrate → seed → generate → train — plus frontend lint, typecheck, and build.

---

## API

Interactive docs at `http://localhost:8001/docs` (Docker) or `:8000` (local). Key endpoints:

| Method | Path                                             | Description                                                  |
|--------|--------------------------------------------------|--------------------------------------------------------------|
| GET    | `/venues?lat=..&lng=..&radius_m=..&category=..`  | PostGIS nearby search with live wait aggregation             |
| GET    | `/venues/{id}`                                   | Single venue with live wait state                            |
| POST   | `/reports`                                       | Submit a wait report (rate-limited 10/min/IP; response includes `is_outlier`) |
| GET    | `/reports/venue/{id}`                            | Recent (24 h) reports for a venue                            |
| GET    | `/predictions/venue/{id}?horizon_hours=12`       | LightGBM forecast curve + P10–P90 band + "now" prediction    |
| GET    | `/stats/summary`                                 | Totals, busiest and fastest venues right now                 |
| GET    | `/stats/model`                                   | Latest walk-forward backtest report (accuracy + calibration) |
| GET    | `/events/stream`                                 | SSE stream of accepted reports with fresh live state         |
| GET    | `/health`                                        | DB / Redis / model status                                    |

Every cached endpoint returns `X-Cache: HIT|MISS` and `X-Query-Ms` so you can verify latency from a curl.

---

## Repo layout

```
line-watch/
├── backend/
│   ├── app/
│   │   ├── api/          # FastAPI routers (venues, reports, predictions, stats, health)
│   │   ├── core/         # config, logging, rate limits
│   │   ├── db/           # SQLAlchemy base + session
│   │   ├── models/       # ORM models (Venue, WaitReport, User)
│   │   ├── schemas/      # Pydantic request/response schemas
│   │   ├── services/     # geo (PostGIS), reports, cache (Redis)
│   │   ├── ml/           # features, train, predictor, check_model
│   │   └── scripts/      # seed_venues, generate_synthetic_reports, ingest_google_places
│   ├── alembic/          # migrations (PostGIS + uuid-ossp)
│   ├── tests/            # pytest (unit + DB-backed integration)
│   ├── Dockerfile
│   └── requirements.txt / requirements-dev.txt
├── frontend/
│   ├── src/
│   │   ├── app/          # Next.js App Router (page, layout, globals)
│   │   ├── components/   # Map/, Overlay/, Venue/, Report/, Stats/, ui/
│   │   ├── hooks/        # useSettings (persisted UI settings)
│   │   ├── lib/          # api client, format helpers
│   │   └── types/        # shared TS types
│   ├── Dockerfile
│   └── package.json
├── .github/workflows/ci.yml
└── docker-compose.yml
```

## Deploying to the cloud

The architecture is intentionally portable: PostGIS maps to RDS, Redis to ElastiCache, the FastAPI container to ECS Fargate behind an ALB, and the Next.js app to Vercel or Amplify. The p95 read path stays under 100 ms because of (a) a single-query PostGIS search with live aggregation done in a CTE, (b) Redis caching of the hot read paths, and (c) LightGBM's microsecond-scale inference.

## License

MIT — see [LICENSE](LICENSE).
