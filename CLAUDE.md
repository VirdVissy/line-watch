# Line Watch

Full-stack NYC wait-time app: FastAPI + PostGIS + Redis + LightGBM backend, Next.js (App Router) frontend. See README.md for architecture.

## Commands

```bash
# Full stack (backend on :8001, frontend on :3001, PostGIS :5433, Redis :6380)
docker compose up --build

# Backend (local dev, from backend/ — venv at backend/.venv)
.venv/bin/python -m pytest -q          # integration tests skip without Postgres
.venv/bin/ruff check app tests
.venv/bin/uvicorn app.main:app --reload   # serves on :8000

# Frontend (from frontend/)
npm run dev          # :3000
npm run lint && npm run typecheck && npm run build
```

## Conventions that matter

- **Feature schema discipline**: `app/ml/features.py` owns the canonical
  `FEATURE_NAMES` ordering used by both training and inference. If you change
  feature *semantics* without renaming columns, bump `FEATURE_VERSION` —
  `Predictor.load` refuses models whose manifest doesn't match, and the Docker
  entrypoint uses `python -m app.ml.check_model` to decide whether to retrain.
- **Timezone**: all temporal ML features and the synthetic-data curves run on
  the venue-local clock (`VENUE_TZ`, America/New_York). Timestamps in the DB
  and API stay UTC.
- **No label leakage**: `build_training_frame` only uses strictly-prior
  reports for trend features and returns rows globally time-ordered so the
  chronological train/val split in `app/ml/train.py` holds.
- **Robust aggregation**: live waits are medians over non-outlier,
  per-reporter-deduped reports. The outlier heuristic and its constants live
  in `app/services/reports.py` (`assess_outlier`); flagged reports stay
  stored but are excluded from aggregates, trend signals, and training.
- **Caching**: Redis keys mirror endpoint shape (`venues:nearby:*`,
  `predict:{venue_id}:*`); report submission invalidates via
  `delete_pattern`. TTLs live in `app/core/config.py`.
- Ports differ by environment on purpose: Docker publishes 8001/3001 to avoid
  clashing with local dev on 8000/3000.
