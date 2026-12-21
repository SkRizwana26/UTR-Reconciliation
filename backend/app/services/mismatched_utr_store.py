"""Neon Serverless PostgreSQL store backed by SQLAlchemy (mismatched_utrs only).

Strict Privacy & Storage Policy:
- Table `mismatched_utrs` contains ONLY a single column: `utr_number TEXT PRIMARY KEY`.
- Saves ONLY UTR numbers with status AMOUNT_MISMATCH, MISSING_IN_EXCEL, or MISSING_IN_PDF.
- MATCHED UTRs are never saved.
- No amounts, differences, file names, customer info, descriptions, or session data
  are ever stored in this database.
- All SQL statements are strictly parameterized via SQLAlchemy Core.
- Connection credentials are read exclusively from `backend/.env` via `python-dotenv`
  and are never logged or exposed in API responses.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import DatabaseUnavailableError, FileValidationError
from app.core.logging import get_logger
from app.db.neon import Base, MismatchedUtr, get_engine
from app.utils.normalization import normalize_utr

logger = get_logger(__name__)


@dataclass(frozen=True)
class SaveMismatchedUtrsResult:
    """Outcome summary returned after attempting to persist mismatched UTR numbers."""

    attempted: int
    inserted: int
    skipped_duplicates: int


def _require_database_url(settings: Settings) -> str:
    url = (settings.database_url or "").strip()
    if not url:
        raise DatabaseUnavailableError(
            "Neon PostgreSQL is not configured. Set DATABASE_URL in backend/.env."
        )
    return url


def _get_connected_engine(settings: Settings):
    url = _require_database_url(settings)
    try:
        return get_engine(url)
    except SQLAlchemyError as exc:
        logger.error("Failed to initialize SQLAlchemy engine: %s", exc.__class__.__name__)
        raise DatabaseUnavailableError(
            "Unable to initialize Neon PostgreSQL connection."
        ) from exc


def validate_and_normalize_utr(raw_utr: str) -> str:
    """Validate and normalize a UTR string without stripping leading zeros."""
    result = normalize_utr(
        raw_utr,
        case_sensitive=False,
        strip_separators=False,
    )
    if not result.valid or not result.normalized:
        raise FileValidationError(
            "Invalid UTR number.",
            code="INVALID_UTR",
            details={"reason": result.error or "UTR must be a non-empty identifier."},
        )
    utr = result.normalized.strip()
    if len(utr) > 128:
        raise FileValidationError(
            "UTR number exceeds maximum allowed length (128 characters).",
            code="INVALID_UTR",
        )
    return utr


def ensure_schema(settings: Settings) -> bool:
    """Create `mismatched_utrs` table via SQLAlchemy if DATABASE_URL is configured.

    Returns True when the schema check succeeds, False when DATABASE_URL is unset
    or unreachable during startup. Never raises on startup so the rest of the
    API remains honest and operational.
    """
    if not (settings.database_url or "").strip():
        logger.warning(
            "DATABASE_URL is not configured; permanent mismatched UTR storage is inactive."
        )
        return False

    try:
        engine = _get_connected_engine(settings)
        Base.metadata.create_all(bind=engine, tables=[MismatchedUtr.__table__])
        logger.info(
            "Verified Neon PostgreSQL table `mismatched_utrs` (utr_number TEXT PRIMARY KEY)."
        )
        return True
    except DatabaseUnavailableError:
        logger.warning("Could not initialize `mismatched_utrs` table during startup.")
        return False
    except SQLAlchemyError as exc:
        logger.error("Schema initialization failed: %s", exc.__class__.__name__)
        return False


def save_mismatched_utrs(
    utr_numbers: Iterable[str],
    settings: Settings,
) -> SaveMismatchedUtrsResult:
    """Persist ONLY unique normalized mismatched/missing UTR numbers to Neon PostgreSQL.

    Uses PostgreSQL `INSERT ... ON CONFLICT (utr_number) DO NOTHING` via SQLAlchemy
    to guarantee idempotency and prevent duplicates.
    """
    unique_normalized: list[str] = []
    seen: set[str] = set()
    for raw in utr_numbers:
        if not raw or not str(raw).strip():
            continue
        norm = validate_and_normalize_utr(str(raw))
        if norm not in seen:
            seen.add(norm)
            unique_normalized.append(norm)

    if not unique_normalized:
        return SaveMismatchedUtrsResult(attempted=0, inserted=0, skipped_duplicates=0)

    try:
        engine = _get_connected_engine(settings)
        Base.metadata.create_all(bind=engine, tables=[MismatchedUtr.__table__])
        inserted = 0
        with Session(engine) as session:
            for utr in unique_normalized:
                stmt = (
                    pg_insert(MismatchedUtr)
                    .values(utr_number=utr)
                    .on_conflict_do_nothing(index_elements=["utr_number"])
                    .returning(MismatchedUtr.utr_number)
                )
                row = session.execute(stmt).scalar_one_or_none()
                if row is not None:
                    inserted += 1
            session.commit()
        return SaveMismatchedUtrsResult(
            attempted=len(unique_normalized),
            inserted=inserted,
            skipped_duplicates=len(unique_normalized) - inserted,
        )
    except DatabaseUnavailableError:
        raise
    except SQLAlchemyError as exc:
        logger.error("Failed to insert mismatched UTRs: %s", exc.__class__.__name__)
        raise DatabaseUnavailableError(
            "Failed to save mismatched UTR numbers to Neon PostgreSQL."
        ) from exc


def list_mismatched_utrs(
    settings: Settings,
    *,
    q: str | None = None,
) -> list[str]:
    """Return sorted list of stored mismatched UTR numbers (optionally filtered by substring)."""
    try:
        engine = _get_connected_engine(settings)
        Base.metadata.create_all(bind=engine, tables=[MismatchedUtr.__table__])
        with Session(engine) as session:
            stmt = select(MismatchedUtr.utr_number).order_by(MismatchedUtr.utr_number.asc())
            if q and q.strip():
                pattern = f"%{q.strip().upper()}%"
                stmt = stmt.where(func.upper(MismatchedUtr.utr_number).like(pattern))
            rows = session.execute(stmt).scalars().all()
        return [str(u) for u in rows]
    except DatabaseUnavailableError:
        raise
    except SQLAlchemyError as exc:
        logger.error("Failed to list mismatched UTRs: %s", exc.__class__.__name__)
        raise DatabaseUnavailableError(
            "Failed to retrieve mismatched UTR numbers from Neon PostgreSQL."
        ) from exc


def count_mismatched_utrs(settings: Settings) -> int:
    """Return the exact count of unique mismatched UTR numbers stored in Neon."""
    try:
        engine = _get_connected_engine(settings)
        Base.metadata.create_all(bind=engine, tables=[MismatchedUtr.__table__])
        with Session(engine) as session:
            total = session.execute(
                select(func.count()).select_from(MismatchedUtr)
            ).scalar_one()
        return int(total)
    except DatabaseUnavailableError:
        raise
    except SQLAlchemyError as exc:
        logger.error("Failed to count mismatched UTRs: %s", exc.__class__.__name__)
        raise DatabaseUnavailableError(
            "Failed to count mismatched UTR numbers in Neon PostgreSQL."
        ) from exc


def delete_mismatched_utr(utr_number: str, settings: Settings) -> str | None:
    """Delete a specific stored UTR number and return it, or None if not found."""
    norm = validate_and_normalize_utr(utr_number)
    try:
        engine = _get_connected_engine(settings)
        Base.metadata.create_all(bind=engine, tables=[MismatchedUtr.__table__])
        with Session(engine) as session:
            stmt = (
                delete(MismatchedUtr)
                .where(MismatchedUtr.utr_number == norm)
                .returning(MismatchedUtr.utr_number)
            )
            deleted = session.execute(stmt).scalar_one_or_none()
            session.commit()
        return str(deleted) if deleted is not None else None
    except DatabaseUnavailableError:
        raise
    except SQLAlchemyError as exc:
        logger.error("Failed to delete mismatched UTR: %s", exc.__class__.__name__)
        raise DatabaseUnavailableError(
            "Failed to delete mismatched UTR number from Neon PostgreSQL."
        ) from exc
