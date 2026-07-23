from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_settings = get_settings()

# Postgres-side statement timeout (ms). Even our slowest CTE should finish in
# well under a second; anything longer is a runaway query and should fail fast
# rather than hold a connection from the pool.
_STATEMENT_TIMEOUT_MS = 5000

engine = create_engine(
    _settings.database_url,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    pool_recycle=1800,
    future=True,
    connect_args={"options": f"-c statement_timeout={_STATEMENT_TIMEOUT_MS}"},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
