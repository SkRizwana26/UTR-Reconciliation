"""SQLAlchemy PostgreSQL configuration for Neon Serverless (mismatched_utrs only).

Security & privacy invariants:
- `DATABASE_URL` is loaded exclusively from `backend/.env` via `python-dotenv`
  and is NEVER hardcoded, logged, or exposed in API responses.
- Table `mismatched_utrs` stores:
    - utr_number (TEXT, PRIMARY KEY)
    - transaction_date (TEXT, NULLABLE)
    - amount_difference (TEXT, NULLABLE)  -- PDF Amount - Excel Amount
- Safe non-destructive migration preserves all existing rows.
"""

from __future__ import annotations

from pathlib import Path
from threading import Lock

from dotenv import load_dotenv
from sqlalchemy import Engine, Text, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Ensure backend/.env is loaded even if this module is imported standalone
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)

MIGRATION_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE mismatched_utrs ADD COLUMN IF NOT EXISTS transaction_date TEXT;",
    "ALTER TABLE mismatched_utrs ADD COLUMN IF NOT EXISTS amount_difference TEXT;",
)


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for Neon PostgreSQL tables."""


class MismatchedUtr(Base):
    """Permanently stored mismatched UTR records."""

    __tablename__ = "mismatched_utrs"

    utr_number: Mapped[str] = mapped_column(Text, primary_key=True)
    transaction_date: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount_difference: Mapped[str | None] = mapped_column(Text, nullable=True)


_engine_lock = Lock()
_cached_url: str | None = None
_cached_engine: Engine | None = None


def normalize_sqlalchemy_url(raw_url: str) -> str:
    """Ensure Neon PostgreSQL URLs use SQLAlchemy's psycopg v3 dialect."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def run_mismatched_utrs_migration(engine: Engine) -> None:
    """Create `mismatched_utrs` and safely add new nullable columns without data loss."""
    Base.metadata.create_all(bind=engine, tables=[MismatchedUtr.__table__])
    with engine.begin() as conn:
        for stmt in MIGRATION_STATEMENTS:
            conn.execute(text(stmt))


def get_engine(database_url: str) -> Engine:
    """Return a cached SQLAlchemy Engine for the given PostgreSQL URL."""
    global _cached_url, _cached_engine
    normalized = normalize_sqlalchemy_url(database_url)
    with _engine_lock:
        if _cached_engine is not None and _cached_url == normalized:
            return _cached_engine
        if _cached_engine is not None:
            _cached_engine.dispose()
        _cached_engine = create_engine(
            normalized,
            pool_pre_ping=True,
            pool_size=2,
            max_overflow=3,
            pool_recycle=300,
            connect_args={"connect_timeout": 10},
        )
        _cached_url = normalized
        return _cached_engine


def dispose_engine() -> None:
    """Dispose the cached SQLAlchemy Engine during shutdown."""
    global _cached_url, _cached_engine
    with _engine_lock:
        if _cached_engine is not None:
            _cached_engine.dispose()
            _cached_engine = None
            _cached_url = None
