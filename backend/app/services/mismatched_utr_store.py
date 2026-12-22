"""Neon Serverless PostgreSQL store backed by SQLAlchemy (mismatched_utrs).

Stores:
- utr_number (TEXT, PRIMARY KEY)
- transaction_date (TEXT, NULLABLE)
- amount_difference (TEXT, NULLABLE) -- PDF Amount - Excel Amount

All existing rows are preserved via non-destructive migration.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import InterfaceError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import DatabaseUnavailableError, FileValidationError
from app.core.logging import get_logger
from app.db.neon import MismatchedUtr, dispose_engine, get_engine, run_mismatched_utrs_migration
from app.utils.normalization import normalize_utr

logger = get_logger(__name__)


@dataclass(frozen=True)
class MismatchedUtrRecord:
    """Normalized mismatched UTR row stored in Neon PostgreSQL."""

    utr_number: str
    transaction_date: str | None = None
    amount_difference: str | None = None
    status: str | None = "AMOUNT_MISMATCH"


@dataclass(frozen=True)
class SaveMismatchedUtrsResult:
    """Outcome summary returned after attempting to persist mismatched UTR records."""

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


def _run_with_neon_retry(settings: Settings, op_name: str, fn):
    """Execute a Neon DB operation with one automatic reconnect retry on transient drops."""
    last_exc: SQLAlchemyError | None = None
    for attempt in (1, 2):
        engine = _get_connected_engine(settings)
        try:
            run_mismatched_utrs_migration(engine)
            return fn(engine)
        except (OperationalError, InterfaceError) as exc:
            last_exc = exc
            logger.warning(
                "Transient Neon PostgreSQL error during %s (attempt %d/2): %s",
                op_name,
                attempt,
                exc.__class__.__name__,
            )
            dispose_engine()
        except SQLAlchemyError as exc:
            logger.error("Neon PostgreSQL error during %s: %s", op_name, exc.__class__.__name__)
            raise DatabaseUnavailableError(
                f"Neon PostgreSQL query failed during {op_name}. Please retry."
            ) from exc

    logger.error("Neon PostgreSQL unreachable during %s after retry: %s", op_name, type(last_exc).__name__)
    raise DatabaseUnavailableError(
        f"Temporary Neon PostgreSQL connection failure during {op_name}. Please click Refresh."
    ) from last_exc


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


def _clean_optional_text(val: str | None, max_len: int = 64) -> str | None:
    if val is None:
        return None
    cleaned = str(val).strip()
    if not cleaned:
        return None
    return cleaned[:max_len]


def ensure_schema(settings: Settings) -> bool:
    """Create/migrate `mismatched_utrs` table via SQLAlchemy if DATABASE_URL is configured."""
    if not (settings.database_url or "").strip():
        logger.warning(
            "DATABASE_URL is not configured; permanent mismatched UTR storage is inactive."
        )
        return False

    try:
        engine = _get_connected_engine(settings)
        run_mismatched_utrs_migration(engine)
        logger.info(
            "Verified Neon PostgreSQL table `mismatched_utrs` (utr_number, transaction_date, amount_difference)."
        )
        return True
    except DatabaseUnavailableError:
        logger.warning("Could not initialize `mismatched_utrs` table during startup.")
        return False
    except SQLAlchemyError as exc:
        logger.error("Schema initialization failed: %s", exc.__class__.__name__)
        return False


def save_mismatched_utrs(
    records: Iterable[str | MismatchedUtrRecord],
    settings: Settings,
) -> SaveMismatchedUtrsResult:
    """Persist unique mismatched UTR records to Neon PostgreSQL safely.

    - New UTRs are inserted with `utr_number`, `transaction_date`, and `amount_difference`.
    - Duplicate UTRs do not create duplicate rows; existing NULL date/difference fields
      are backfilled when new real data is available.
    """
    deduped: dict[str, MismatchedUtrRecord] = {}
    for item in records:
        if isinstance(item, MismatchedUtrRecord):
            if item.status and item.status != "AMOUNT_MISMATCH":
                continue
            raw_utr = item.utr_number
            tx_date = _clean_optional_text(item.transaction_date)
            amt_diff = _clean_optional_text(item.amount_difference)
        else:
            raw_utr = item
            tx_date = None
            amt_diff = None

        if not raw_utr or not str(raw_utr).strip():
            continue
        norm = validate_and_normalize_utr(str(raw_utr))
        existing = deduped.get(norm)
        if existing is None:
            deduped[norm] = MismatchedUtrRecord(
                utr_number=norm,
                transaction_date=tx_date,
                amount_difference=amt_diff,
                status="AMOUNT_MISMATCH",
            )
        else:
            deduped[norm] = MismatchedUtrRecord(
                utr_number=norm,
                transaction_date=existing.transaction_date or tx_date,
                amount_difference=existing.amount_difference or amt_diff,
                status="AMOUNT_MISMATCH",
            )

    if not deduped:
        return SaveMismatchedUtrsResult(attempted=0, inserted=0, skipped_duplicates=0)

    def _op(engine) -> SaveMismatchedUtrsResult:
        inserted = 0
        with Session(engine) as session:
            for rec in deduped.values():
                existing_row = session.get(MismatchedUtr, rec.utr_number)
                if existing_row is None:
                    stmt = (
                        pg_insert(MismatchedUtr)
                        .values(
                            utr_number=rec.utr_number,
                            transaction_date=rec.transaction_date,
                            amount_difference=rec.amount_difference,
                            status="AMOUNT_MISMATCH",
                        )
                        .on_conflict_do_nothing(index_elements=["utr_number"])
                        .returning(MismatchedUtr.utr_number)
                    )
                    if session.execute(stmt).scalar_one_or_none() is not None:
                        inserted += 1
                else:
                    # Backfill NULL values only; never overwrite existing real data.
                    if existing_row.transaction_date is None and rec.transaction_date is not None:
                        existing_row.transaction_date = rec.transaction_date
                    if existing_row.amount_difference is None and rec.amount_difference is not None:
                        existing_row.amount_difference = rec.amount_difference
                    if existing_row.status is None:
                        existing_row.status = "AMOUNT_MISMATCH"
            session.commit()
        return SaveMismatchedUtrsResult(
            attempted=len(deduped),
            inserted=inserted,
            skipped_duplicates=len(deduped) - inserted,
        )

    return _run_with_neon_retry(settings, "saving mismatched UTRs", _op)


_AMOUNT_MISMATCH_FILTER = or_(
    MismatchedUtr.status.is_(None),
    MismatchedUtr.status == "AMOUNT_MISMATCH",
)


def list_mismatched_utrs(
    settings: Settings,
    *,
    q: str | None = None,
) -> list[MismatchedUtrRecord]:
    """Return sorted list of stored AMOUNT_MISMATCH UTR records (optional substring search)."""
    def _op(engine) -> list[MismatchedUtrRecord]:
        with Session(engine) as session:
            stmt = (
                select(MismatchedUtr)
                .where(_AMOUNT_MISMATCH_FILTER)
                .order_by(MismatchedUtr.utr_number.asc())
            )
            if q and q.strip():
                pattern = f"%{q.strip().upper()}%"
                stmt = stmt.where(func.upper(MismatchedUtr.utr_number).like(pattern))
            rows = session.execute(stmt).scalars().all()
        return [
            MismatchedUtrRecord(
                utr_number=str(r.utr_number),
                transaction_date=r.transaction_date,
                amount_difference=r.amount_difference,
                status=r.status or "AMOUNT_MISMATCH",
            )
            for r in rows
        ]

    return _run_with_neon_retry(settings, "listing mismatched UTRs", _op)


def count_mismatched_utrs(settings: Settings) -> int:
    """Return the exact count of unique AMOUNT_MISMATCH UTR numbers stored in Neon."""
    def _op(engine) -> int:
        with Session(engine) as session:
            total = session.execute(
                select(func.count())
                .select_from(MismatchedUtr)
                .where(_AMOUNT_MISMATCH_FILTER)
            ).scalar_one()
        return int(total)

    return _run_with_neon_retry(settings, "counting mismatched UTRs", _op)


def delete_mismatched_utr(utr_number: str, settings: Settings) -> str | None:
    """Delete a specific stored UTR number and return it, or None if not found."""
    norm = validate_and_normalize_utr(utr_number)

    def _op(engine) -> str | None:
        with Session(engine) as session:
            stmt = (
                delete(MismatchedUtr)
                .where(MismatchedUtr.utr_number == norm)
                .returning(MismatchedUtr.utr_number)
            )
            deleted = session.execute(stmt).scalar_one_or_none()
            session.commit()
        return str(deleted) if deleted is not None else None

    return _run_with_neon_retry(settings, "deleting mismatched UTR", _op)


def delete_mismatched_utrs_bulk(utr_numbers: Iterable[str], settings: Settings) -> list[str]:
    """Delete multiple stored UTR numbers in a single transaction and return deleted UTRs."""
    normalized_utrs: list[str] = []
    seen: set[str] = set()
    for raw in utr_numbers:
        if not raw or not str(raw).strip():
            continue
        norm = validate_and_normalize_utr(str(raw))
        if norm not in seen:
            seen.add(norm)
            normalized_utrs.append(norm)

    if not normalized_utrs:
        return []

    def _op(engine) -> list[str]:
        with Session(engine) as session:
            stmt = (
                delete(MismatchedUtr)
                .where(MismatchedUtr.utr_number.in_(normalized_utrs))
                .returning(MismatchedUtr.utr_number)
            )
            deleted = [str(row[0]) for row in session.execute(stmt).all()]
            session.commit()
        return deleted

    return _run_with_neon_retry(settings, "bulk deleting mismatched UTRs", _op)
