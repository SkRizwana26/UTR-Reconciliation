"""Reconciliation execution, preview, results, duplicates, and session cleanup endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query

from app.core.config import Settings, get_settings
from app.core.exceptions import DatabaseUnavailableError, NotFoundError
from app.reporting.exporter import report_store
from app.schemas.common import ApiResponse
from app.schemas.mismatched_utrs import MismatchedUtrPersistenceStatus
from app.schemas.reconciliation import (
    MatchCategory,
    ReconciliationDuplicatesPage,
    ReconciliationHistoryItem,
    ReconciliationHistoryPage,
    ReconciliationPreviewResponse,
    ReconciliationRunRequest,
    ReconciliationSessionDetail,
    ReconciliationSessionFile,
    ReconciliationStatus,
    ReconciliationSummary,
    ReconciliationTransactionsPage,
)
from app.services.mismatched_utr_store import MismatchedUtrRecord, save_mismatched_utrs
from app.services.reconciliation_service import (
    execute_reconciliation_from_files,
    serialize_duplicate_group,
    serialize_summary,
    serialize_transaction_group,
)
from app.services.session_store import session_store

router = APIRouter(prefix="/reconciliation", tags=["Reconciliation"])


@router.get(
    "/history",
    response_model=ApiResponse[ReconciliationHistoryPage],
    summary="List active reconciliation sessions currently held ephemerally",
)
async def list_reconciliation_history(
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReconciliationHistoryPage]:
    """Return active ephemeral sessions ordered by most recently updated."""
    sessions = session_store.list_sessions(settings)
    items: list[ReconciliationHistoryItem] = []
    for sess in sessions:
        total_records = 0
        matched = 0
        mismatched = 0
        missing = 0
        duplicates = 0
        discrepancies = 0
        mismatch_disc_amt = "0.00"
        missing_disc_amt = "0.00"
        abs_discrepancy = "0.00"
        if sess.result is not None:
            from decimal import Decimal
            s = sess.result.summary
            total_records = s.total_reconciled_groups
            matched = s.matched_count
            mismatched = s.amount_mismatch_count
            missing = s.missing_in_excel_count + s.missing_in_pdf_count
            duplicates = len(sess.result.duplicates)
            discrepancies = mismatched + missing
            mismatch_sum = Decimal("0")
            missing_sum = Decimal("0")
            for g in sess.result.transactions:
                if g.status == MatchCategory.AMOUNT_MISMATCH.value and g.absolute_difference is not None:
                    mismatch_sum += g.absolute_difference
                elif g.status == MatchCategory.MISSING_IN_EXCEL.value and g.pdf_amount is not None:
                    missing_sum += abs(g.pdf_amount)
                elif g.status == MatchCategory.MISSING_IN_PDF.value and g.excel_amount is not None:
                    missing_sum += abs(g.excel_amount)
            mismatch_disc_amt = f"{mismatch_sum:.2f}"
            missing_disc_amt = f"{missing_sum:.2f}"
            abs_discrepancy = f"{(mismatch_sum + missing_sum):.2f}"
        items.append(
            ReconciliationHistoryItem(
                job_id=sess.session_id,
                job_name=sess.job_name or f"Session {sess.session_id[:8]}",
                excel_filename=sess.excel_filename,
                pdf_filename=sess.pdf_filename,
                status=ReconciliationStatus(sess.status),
                created_at=sess.created_at,
                total_records=total_records,
                matched_count=matched,
                mismatched_count=mismatched,
                missing_count=missing,
                duplicate_count=duplicates,
                discrepancy_count=discrepancies,
                mismatch_discrepancy_amount=mismatch_disc_amt,
                missing_discrepancy_amount=missing_disc_amt,
                total_absolute_discrepancy=abs_discrepancy,
            )
        )

    return ApiResponse(
        success=True,
        message=(
            f"Returned {len(items)} active ephemeral session(s)."
            if items
            else "No reconciliation jobs recorded in the current ephemeral session store."
        ),
        data=ReconciliationHistoryPage(
            items=items,
            total=len(items),
            persistence_enabled=settings.enable_persistent_storage,
        ),
    )


@router.post(
    "/preview",
    response_model=ApiResponse[ReconciliationPreviewResponse],
    summary="Preview reconciliation summary and sample results without persisting a session",
)
async def preview_reconciliation(
    request: ReconciliationRunRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReconciliationPreviewResponse]:
    """Run a dry-run reconciliation against all uploaded Ledger and Bank Statement files."""
    excel_entries = [session_store.get_file(fid, settings) for fid in request.resolved_excel_file_ids]
    pdf_entries = [session_store.get_file(fid, settings) for fid in request.resolved_pdf_file_ids]

    engine_result, mapping_used, warnings = execute_reconciliation_from_files(
        excel_entries=excel_entries,
        pdf_entries=pdf_entries,
        request=request,
        settings=settings,
    )

    preview_id = request.session_id or excel_entries[0].session_id
    sample = [
        serialize_transaction_group(g)
        for g in engine_result.transactions[: request.preview_limit]
    ]

    return ApiResponse(
        success=True,
        message="Reconciliation preview computed.",
        data=ReconciliationPreviewResponse(
            summary=serialize_summary(preview_id, engine_result),
            sample_transactions=sample,
            duplicates_count=len(engine_result.duplicates),
            mapping_used=mapping_used,
            warnings=warnings,
        ),
    )


def _format_filenames_label(entries: list) -> str:
    if len(entries) == 1:
        return entries[0].sanitized_filename
    return f"{entries[0].sanitized_filename} (+{len(entries) - 1} more)"


@router.post(
    "/run",
    response_model=ApiResponse[ReconciliationSessionDetail],
    summary="Execute full UTR reconciliation and store results ephemerally under a session",
)
async def run_reconciliation(
    request: ReconciliationRunRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReconciliationSessionDetail]:
    """Parse all uploaded files in both categories, reconcile with exact Decimal math, and optionally purge source temp files."""
    excel_entries = [session_store.get_file(fid, settings) for fid in request.resolved_excel_file_ids]
    pdf_entries = [session_store.get_file(fid, settings) for fid in request.resolved_pdf_file_ids]

    target_session_id = request.session_id or excel_entries[0].session_id
    sess = session_store.get_or_create_session(settings, session_id=target_session_id)

    engine_result, mapping_used, _warnings = execute_reconciliation_from_files(
        excel_entries=excel_entries,
        pdf_entries=pdf_entries,
        request=request,
        settings=settings,
    )

    sess.result = engine_result
    sess.mapping_summary = mapping_used
    sess.job_name = request.job_name or f"Reconciliation {sess.session_id[:8]}"
    sess.excel_filename = _format_filenames_label(excel_entries)
    sess.pdf_filename = _format_filenames_label(pdf_entries)
    sess.status = ReconciliationStatus.COMPLETED.value
    sess.updated_at = datetime.now(timezone.utc)
    session_store.save_session_result(sess, settings)

    # Persist AMOUNT_MISMATCH and MISSING_* UTR records (utr_number, transaction_date, amount_difference).
    # MATCHED UTRs are never saved.
    from app.utils.normalization import format_decimal

    persistable_statuses = {
        MatchCategory.AMOUNT_MISMATCH.value,
        MatchCategory.MISSING_IN_EXCEL.value,
        MatchCategory.MISSING_IN_PDF.value,
    }
    mismatch_records: list[MismatchedUtrRecord] = []
    for g in engine_result.transactions:
        if g.status not in persistable_statuses:
            continue
        tx_date = next(
            (r.date for r in (g.excel_transactions + g.pdf_transactions) if r.date),
            None,
        )
        amt_diff = format_decimal(g.difference) if g.difference is not None else None
        mismatch_records.append(
            MismatchedUtrRecord(
                utr_number=g.utr_number,
                transaction_date=tx_date,
                amount_difference=amt_diff,
            )
        )
    if mismatch_records:
        try:
            save_res = save_mismatched_utrs(mismatch_records, settings)
            persistence_status = MismatchedUtrPersistenceStatus(
                attempted=save_res.attempted,
                inserted=save_res.inserted,
                skipped_duplicates=save_res.skipped_duplicates,
                saved=True,
                error=None,
            )
        except DatabaseUnavailableError as exc:
            persistence_status = MismatchedUtrPersistenceStatus(
                attempted=len({r.utr_number for r in mismatch_records}),
                inserted=0,
                skipped_duplicates=0,
                saved=False,
                error=exc.message,
            )
    else:
        persistence_status = MismatchedUtrPersistenceStatus(
            attempted=0,
            inserted=0,
            skipped_duplicates=0,
            saved=True,
            error=None,
        )

    # Optionally wipe uploaded source files immediately after processing
    if request.cleanup_source_files:
        session_store.cleanup_session_files(sess.session_id, settings)
        for entry in excel_entries + pdf_entries:
            if entry.session_id != sess.session_id:
                session_store.delete_file(entry.file_id, settings)

    files_meta = [
        ReconciliationSessionFile(
            file_id=f.file_id,
            sanitized_filename=f.sanitized_filename,
            category=f.category,
            extension=f.extension,
            size_bytes=f.size_bytes,
            uploaded_at=f.uploaded_at,
        )
        for f in sess.files.values()
    ]

    return ApiResponse(
        success=True,
        message=(
            f"Reconciliation completed in {engine_result.summary.execution_time_ms:.2f} ms "
            f"({engine_result.summary.matched_count}/{engine_result.summary.total_reconciled_groups} matched)."
        ),
        data=ReconciliationSessionDetail(
            session_id=sess.session_id,
            job_name=sess.job_name,
            status=ReconciliationStatus(sess.status),
            created_at=sess.created_at,
            updated_at=sess.updated_at,
            files=files_meta,
            mapping_used=sess.mapping_summary,
            summary=serialize_summary(sess.session_id, engine_result),
            mismatched_utrs_persistence=persistence_status,
        ),
    )


@router.get(
    "/{session_id}",
    response_model=ApiResponse[ReconciliationSessionDetail],
    summary="Retrieve metadata and summary for a reconciliation session",
)
async def get_reconciliation_session(
    session_id: str,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReconciliationSessionDetail]:
    """Return session status, sanitized file list, mapping used, and summary if completed."""
    sess = session_store.get_session(session_id, settings)
    files_meta = [
        ReconciliationSessionFile(
            file_id=f.file_id,
            sanitized_filename=f.sanitized_filename,
            category=f.category,
            extension=f.extension,
            size_bytes=f.size_bytes,
            uploaded_at=f.uploaded_at,
        )
        for f in sess.files.values()
    ]
    return ApiResponse(
        success=True,
        message="Session retrieved.",
        data=ReconciliationSessionDetail(
            session_id=sess.session_id,
            job_name=sess.job_name,
            status=ReconciliationStatus(sess.status),
            created_at=sess.created_at,
            updated_at=sess.updated_at,
            files=files_meta,
            mapping_used=sess.mapping_summary,
            summary=serialize_summary(sess.session_id, sess.result) if sess.result else None,
        ),
    )


@router.get(
    "/{session_id}/summary",
    response_model=ApiResponse[ReconciliationSummary],
    summary="Retrieve exact Decimal reconciliation summary metrics",
)
async def get_reconciliation_summary(
    session_id: str,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReconciliationSummary]:
    """Return non-double-counted financial summary metrics for a completed session."""
    sess = session_store.get_session(session_id, settings)
    if sess.result is None:
        raise NotFoundError("Reconciliation has not been executed for this session yet.")
    return ApiResponse(
        success=True,
        message="Reconciliation summary retrieved.",
        data=serialize_summary(sess.session_id, sess.result),
    )


@router.get(
    "/{session_id}/transactions",
    response_model=ApiResponse[ReconciliationTransactionsPage],
    summary="Query paginated, searchable, and filtered reconciliation results",
)
async def get_reconciliation_transactions(
    session_id: str,
    status: MatchCategory | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120, description="Search by UTR or narration"),
    needs_manual_review: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReconciliationTransactionsPage]:
    """Filter and paginate row-level reconciliation groups with full original transaction audits."""
    sess = session_store.get_session(session_id, settings)
    if sess.result is None:
        raise NotFoundError("Reconciliation has not been executed for this session yet.")

    groups = sess.result.transactions

    if status is not None:
        groups = [g for g in groups if g.status == status.value]

    if needs_manual_review is not None:
        groups = [g for g in groups if g.needs_manual_review is needs_manual_review]

    if q and q.strip():
        needle = q.strip().upper()
        filtered = []
        for g in groups:
            if needle in g.utr_number.upper():
                filtered.append(g)
                continue
            row_hit = any(
                needle in (r.raw_utr or "").upper()
                or needle in (r.description or "").upper()
                for r in (g.excel_transactions + g.pdf_transactions)
            )
            if row_hit:
                filtered.append(g)
        groups = filtered

    total = len(groups)
    page_items = [serialize_transaction_group(g) for g in groups[offset : offset + limit]]

    return ApiResponse(
        success=True,
        message=f"Returned {len(page_items)} of {total} transaction group(s).",
        data=ReconciliationTransactionsPage(
            session_id=sess.session_id,
            items=page_items,
            total=total,
            limit=limit,
            offset=offset,
            status_filter=status.value if status else None,
            search_query=q,
            needs_manual_review=needs_manual_review,
        ),
    )


@router.get(
    "/{session_id}/duplicates",
    response_model=ApiResponse[ReconciliationDuplicatesPage],
    summary="List duplicate UTR groups detected in Excel and/or Bank PDF",
)
async def get_reconciliation_duplicates(
    session_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ReconciliationDuplicatesPage]:
    """Return every duplicate UTR group preserving all original occurrences."""
    sess = session_store.get_session(session_id, settings)
    if sess.result is None:
        raise NotFoundError("Reconciliation has not been executed for this session yet.")

    dups = sess.result.duplicates
    total = len(dups)
    page_items = [serialize_duplicate_group(d) for d in dups[offset : offset + limit]]

    return ApiResponse(
        success=True,
        message=f"Returned {len(page_items)} of {total} duplicate UTR group(s).",
        data=ReconciliationDuplicatesPage(
            session_id=sess.session_id,
            items=page_items,
            total=total,
            limit=limit,
            offset=offset,
        ),
    )


@router.delete(
    "/{session_id}",
    response_model=ApiResponse[dict],
    summary="Delete a reconciliation session and purge all associated temporary files",
)
async def delete_reconciliation_session(
    session_id: str,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict]:
    """Immediately delete session data and remove its isolated temporary directory."""
    deleted = session_store.delete_session(session_id, settings)
    report_store.delete_for_job(session_id, settings=settings)
    if not deleted:
        raise NotFoundError("Reconciliation session not found or already deleted.")
    return ApiResponse(
        success=True,
        message="Session and associated temporary files have been deleted.",
        data={"session_id": session_id, "deleted": True},
    )
