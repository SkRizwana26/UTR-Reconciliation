"""SQLAlchemy PostgreSQL configuration for Neon Serverless.

Security & privacy invariants:
- `DATABASE_URL` is loaded exclusively from environment / `backend/.env`
  and is NEVER hardcoded, logged, or exposed in API responses.
- Table `mismatched_utrs` permanently stores mismatched/missing UTR records:
    - utr_number (TEXT, PRIMARY KEY)
    - transaction_date (TEXT, NULLABLE)
    - amount_difference (TEXT, NULLABLE)  -- PDF Amount - Excel Amount
- Ephemeral TTL tables (`ephemeral_sessions`, `ephemeral_files`, `ephemeral_reports`)
  enable stateless Vercel Python Serverless Functions to share active workflow
  state within `RETENTION_MINUTES` (default 30 min) and purge expired records
  automatically; uploaded file bytes are deleted immediately on cleanup.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from threading import Lock

from dotenv import load_dotenv
from sqlalchemy import DateTime, Engine, Integer, LargeBinary, Text, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Ensure backend/.env is loaded even if this module is imported standalone
load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)

MIGRATION_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE mismatched_utrs ADD COLUMN IF NOT EXISTS transaction_date TEXT;",
    "ALTER TABLE mismatched_utrs ADD COLUMN IF NOT EXISTS amount_difference TEXT;",
    "ALTER TABLE mismatched_utrs ADD COLUMN IF NOT EXISTS status TEXT;",
)


class Base(DeclarativeBase):
    """SQLAlchemy declarative base for Neon PostgreSQL tables."""


class MismatchedUtr(Base):
    """Permanently stored mismatched UTR records."""

    __tablename__ = "mismatched_utrs"

    utr_number: Mapped[str] = mapped_column(Text, primary_key=True)
    transaction_date: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount_difference: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str | None] = mapped_column(Text, nullable=True)


class EphemeralSessionRow(Base):
    """TTL-expiring reconciliation session state for serverless function instances."""

    __tablename__ = "ephemeral_sessions"

    session_id: Mapped[str] = mapped_column(Text, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="created")
    job_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    excel_filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_filename: Mapped[str | None] = mapped_column(Text, nullable=True)
    mapping_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class EphemeralFileRow(Base):
    """TTL-expiring uploaded source file bytes (deleted immediately on cleanup)."""

    __tablename__ = "ephemeral_files"

    file_id: Mapped[str] = mapped_column(Text, primary_key=True)
    session_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    sanitized_filename: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    extension: Mapped[str] = mapped_column(Text, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    warnings_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class EphemeralReportRow(Base):
    """TTL-expiring generated report bytes for cross-instance downloads."""

    __tablename__ = "ephemeral_reports"

    report_id: Mapped[str] = mapped_column(Text, primary_key=True)
    job_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    format: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


_engine_lock = Lock()
_cached_url: str | None = None
_cached_engine: Engine | None = None
_migrated_urls: set[str] = set()
_ephemeral_migrated_urls: set[str] = set()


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
    cache_key = str(engine.url)
    with _engine_lock:
        if cache_key in _migrated_urls:
            return
    Base.metadata.create_all(bind=engine, tables=[MismatchedUtr.__table__])
    with engine.begin() as conn:
        for stmt in MIGRATION_STATEMENTS:
            conn.execute(text(stmt))
    with _engine_lock:
        _migrated_urls.add(cache_key)


def ensure_ephemeral_schema(engine: Engine) -> None:
    """Create ephemeral serverless TTL tables if missing (idempotent, cached per process)."""
    cache_key = str(engine.url)
    with _engine_lock:
        if cache_key in _ephemeral_migrated_urls:
            return
    Base.metadata.create_all(
        bind=engine,
        tables=[
            EphemeralSessionRow.__table__,
            EphemeralFileRow.__table__,
            EphemeralReportRow.__table__,
        ],
    )
    with _engine_lock:
        _ephemeral_migrated_urls.add(cache_key)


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
            # prepare_threshold=None disables server-side prepared statements for
            # Neon PgBouncer (-pooler) transaction pooling compatibility.
            connect_args={"connect_timeout": 10, "prepare_threshold": None},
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
            _migrated_urls.clear()
            _ephemeral_migrated_urls.clear()
