from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.logging import get_logger
from app.ml.predictor import get_predictor
from app.services.cache import get_cache

router = APIRouter(tags=["health"])
log = get_logger(__name__)


@router.get("/health")
def health(db: Session = Depends(get_db)):
    cache = get_cache()
    predictor = get_predictor()

    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except SQLAlchemyError as exc:
        log.warning("health_db_check_failed", error=str(exc))
        db_ok = False

    return {
        "status": "ok" if db_ok else "degraded",
        "db": db_ok,
        "redis": cache.ping(),
        "model_loaded": predictor.loaded,
        "model_version": predictor.model_version,
    }
