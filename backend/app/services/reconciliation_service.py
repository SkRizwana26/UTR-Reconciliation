"""Orchestration and serialization helpers connecting parsers, engine, and session store."""

from typing import Any

from app.core.config import Settings
from app.core.exceptions import FileValidationError
from app.parsers.document_parser import (
    as_excel_result,
    as_pdf_result,
    parse_image_file,
    parse_text_file,
)
from app.parsers.excel_parser import ExcelExtractionResult, ExcelParser
from app.parsers.pdf_parser import BankPDFParser, PDFExtractionResult
from app.reconciliation.engine import (
    DuplicateGroup,
    NormalizedTransactionRow,
    ReconciledTransactionGroup,
    ReconciliationEngineResult,
    ReconciliationOptions,
    normalize_source_rows,
    reconcile_normalized_rows,
)
from app.schemas.files import (
    ColumnMetadata,
    ExcelExtractionResponse,
    PDFExtractionResponse,
    PDFPageDiagnostics,
    SuggestedMapping,
)
from app.schemas.reconciliation import (
    DuplicateGroupItem,
    MatchCategory,
    ReconciledTransactionItem,
    ReconciliationRunRequest,
    ReconciliationSummary,
    SourceTransactionAudit,
)
from app.services.session_store import StoredFileEntry
from app.utils.normalization import format_decimal


def serialize_excel_extraction(
    file_id: str,
    result: ExcelExtractionResult,
    *,
    limit: int,
    offset: int,
) -> ExcelExtractionResponse:
    sliced = [
        {k: v for k, v in row.items()}
        for row in result.rows[offset : offset + limit]
    ]
    return ExcelExtractionResponse(
        file_id=file_id,
        file_type=result.file_type,
        sheet_names=result.sheet_names,
        selected_sheet=result.selected_sheet,
        header_row_index=result.header_row_index,
        headers=result.headers,
        columns=[
            ColumnMetadata(
                name=c.name,
                inferred_type=c.inferred_type,
                sample_values=c.sample_values,
                null_count=c.null_count,
            )
            for c in result.columns
        ],
        suggested_mapping=SuggestedMapping(
            utr_column=result.suggested_utr_column,
            amount_column=result.suggested_amount_column,
            date_column=result.suggested_date_column,
            description_column=result.suggested_description_column,
        ),
        rows=sliced,
        total_rows=result.total_rows,
        limit=limit,
        offset=offset,
        warnings=result.warnings,
    )


def serialize_pdf_extraction(
    file_id: str,
    result: PDFExtractionResult,
    *,
    limit: int,
    offset: int,
) -> PDFExtractionResponse:
    sliced = [
        {k: v for k, v in row.items()}
        for row in result.rows[offset : offset + limit]
    ]
    return PDFExtractionResponse(
        file_id=file_id,
        page_count=result.page_count,
        extraction_method=result.extraction_method,
        ocr_used=result.ocr_used,
        ocr_available=result.ocr_available,
        requires_manual_mapping=result.requires_manual_mapping,
        needs_manual_verification=result.needs_manual_verification,
        mean_ocr_confidence=result.mean_ocr_confidence,
        headers=result.headers,
        columns=[
            ColumnMetadata(
                name=c.name,
                inferred_type=c.inferred_type,
                sample_values=c.sample_values,
                null_count=c.null_count,
            )
            for c in result.columns
        ],
        suggested_mapping=SuggestedMapping(
            utr_column=result.suggested_utr_column,
            amount_column=result.suggested_amount_column,
            date_column=result.suggested_date_column,
            description_column=result.suggested_description_column,
        ),
        rows=sliced,
        total_rows=result.total_rows,
        limit=limit,
        offset=offset,
        removed_headers_footers=result.removed_headers_footers,
        pages=[
            PDFPageDiagnostics(
                page_number=p.page_number,
                method=p.method,
                char_count=p.char_count,
                tables_found=p.tables_found,
                extracted_count=p.extracted_count,
                valid_rrn_count=p.valid_rrn_count,
                missing_rrn_count=p.missing_rrn_count,
                ocr_confidence=p.ocr_confidence,
                needs_manual_verification=p.needs_manual_verification,
                warning=p.warning,
            )
            for p in result.pages
        ],
        extracted_text=result.extracted_text,
        warnings=result.warnings,
    )


def _serialize_source_row(row: NormalizedTransactionRow) -> SourceTransactionAudit:
    return SourceTransactionAudit(
        source=row.source,
        row_number=row.row_number,
        page_number=row.page_number,
        raw_utr=row.raw_utr,
        normalized_utr=row.normalized_utr,
        raw_amount=row.raw_amount,
        amount=format_decimal(row.amount),
        date=row.date,
        description=row.description,
        valid=row.valid,
        source_filename=row.source_filename,
        warnings=row.warnings,
        errors=row.errors,
        original_data=row.original_data,
    )


def serialize_transaction_group(group: ReconciledTransactionGroup) -> ReconciledTransactionItem:
    return ReconciledTransactionItem(
        utr_number=group.utr_number,
        status=MatchCategory(group.status),
        excel_amount=format_decimal(group.excel_amount),
        pdf_amount=format_decimal(group.pdf_amount),
        difference=format_decimal(group.difference),
        absolute_difference=format_decimal(group.absolute_difference),
        excel_count=group.excel_count,
        pdf_count=group.pdf_count,
        is_duplicate_in_excel=group.is_duplicate_in_excel,
        is_duplicate_in_pdf=group.is_duplicate_in_pdf,
        is_aggregated=group.is_aggregated,
        is_partial_payment=group.is_partial_payment,
        needs_manual_review=group.needs_manual_review,
        notes=group.notes,
        excel_transactions=[_serialize_source_row(r) for r in group.excel_transactions],
        pdf_transactions=[_serialize_source_row(r) for r in group.pdf_transactions],
    )


def serialize_duplicate_group(dup: DuplicateGroup) -> DuplicateGroupItem:
    return DuplicateGroupItem(
        utr_number=dup.utr_number,
        excel_count=dup.excel_count,
        pdf_count=dup.pdf_count,
        duplicate_in_excel=dup.duplicate_in_excel,
        duplicate_in_pdf=dup.duplicate_in_pdf,
        excel_total=format_decimal(dup.excel_total) or "0.00",
        pdf_total=format_decimal(dup.pdf_total) or "0.00",
        aggregated_in_reconciliation=dup.aggregated_in_reconciliation,
        needs_manual_review=dup.needs_manual_review,
        excel_transactions=[_serialize_source_row(r) for r in dup.excel_transactions],
        pdf_transactions=[_serialize_source_row(r) for r in dup.pdf_transactions],
    )


def serialize_summary(session_id: str, result: ReconciliationEngineResult) -> ReconciliationSummary:
    s = result.summary
    return ReconciliationSummary(
        session_id=session_id,
        total_excel_records=s.total_excel_records,
        total_pdf_records=s.total_pdf_records,
        invalid_excel_records=s.invalid_excel_records,
        invalid_pdf_records=s.invalid_pdf_records,
        unique_excel_utr_count=s.unique_excel_utr_count,
        unique_pdf_utr_count=s.unique_pdf_utr_count,
        total_reconciled_groups=s.total_reconciled_groups,
        matched_count=s.matched_count,
        amount_mismatch_count=s.amount_mismatch_count,
        missing_in_excel_count=s.missing_in_excel_count,
        missing_in_pdf_count=s.missing_in_pdf_count,
        missing_rrn_count=s.missing_rrn_count,
        duplicate_utr_excel_count=s.duplicate_utr_excel_count,
        duplicate_utr_pdf_count=s.duplicate_utr_pdf_count,
        duplicate_extra_excel_rows=s.duplicate_extra_excel_rows,
        duplicate_extra_pdf_rows=s.duplicate_extra_pdf_rows,
        partial_payment_match_count=s.partial_payment_match_count,
        manual_review_count=s.manual_review_count,
        total_excel_amount=format_decimal(s.total_excel_amount) or "0.00",
        total_pdf_amount=format_decimal(s.total_pdf_amount) or "0.00",
        total_matched_excel_amount=format_decimal(s.total_matched_excel_amount) or "0.00",
        total_matched_pdf_amount=format_decimal(s.total_matched_pdf_amount) or "0.00",
        total_absolute_discrepancy=format_decimal(s.total_absolute_discrepancy) or "0.00",
        net_variance=format_decimal(s.net_variance) or "0.00",
        match_rate_percent=s.match_rate_percent,
        execution_time_ms=s.execution_time_ms,
    )


def _resolve_column(
    *,
    requested: str | None,
    detected: str | None,
    available: list[str],
    label: str,
    filename: str | None = None,
    strict_requested: bool = True,
) -> str:
    if requested and requested in available:
        return requested
    if requested and strict_requested and requested not in available:
        raise FileValidationError(
            f"Selected {label} '{requested}' does not exist in extracted headers"
            + (f" of '{filename}'." if filename else "."),
            code="COLUMN_NOT_FOUND",
            details={"column": requested, "available_columns": available, "filename": filename},
        )
    chosen = detected
    if not chosen:
        raise FileValidationError(
            f"Could not automatically detect {label}"
            + (f" in '{filename}'." if filename else ".")
            + " Please specify it manually.",
            code="COLUMN_MAPPING_REQUIRED",
            details={"available_columns": available, "filename": filename},
        )
    if chosen not in available:
        raise FileValidationError(
            f"Detected {label} '{chosen}' does not exist in extracted headers"
            + (f" of '{filename}'." if filename else "."),
            code="COLUMN_NOT_FOUND",
            details={"column": chosen, "available_columns": available, "filename": filename},
        )
    return chosen


def _parse_slot_file(
    entry: StoredFileEntry,
    *,
    slot: str,
    sheet_name: str | None,
    use_ocr: bool,
    settings: Settings,
) -> ExcelExtractionResult | PDFExtractionResult:
    ext = entry.extension.lower()
    if slot == "excel":
        if ext in settings.excel_extension_set:
            return ExcelParser().parse(entry.temp_path, sheet_name=sheet_name)
        if ext in settings.pdf_extension_set:
            p1 = BankPDFParser(settings=settings).parse(entry.temp_path, use_ocr=use_ocr)
            return as_excel_result(file_type="pdf", headers=p1.headers, rows=p1.rows, warnings=p1.warnings)
        if ext in settings.image_extension_set:
            headers, rows, _text, _conf, _avail, _needs, warnings = parse_image_file(entry.temp_path, settings)
            return as_excel_result(file_type=ext.lstrip("."), headers=headers, rows=rows, warnings=warnings)
        if ext in settings.text_extension_set:
            headers, rows, _text, warnings = parse_text_file(entry.temp_path)
            return as_excel_result(file_type="txt", headers=headers, rows=rows, warnings=warnings)
        raise FileValidationError(f"Unsupported file format '{ext}' in '{entry.sanitized_filename}'.")

    if ext in settings.pdf_extension_set:
        return BankPDFParser(settings=settings).parse(entry.temp_path, use_ocr=use_ocr)
    if ext in settings.image_extension_set:
        headers, rows, text, conf, ocr_avail, needs_ver, warnings = parse_image_file(entry.temp_path, settings)
        return as_pdf_result(
            extraction_method=f"ocr_{ext.lstrip('.')}",
            headers=headers,
            rows=rows,
            extracted_text=text,
            warnings=warnings,
            ocr_used=True,
            ocr_available=ocr_avail,
            mean_ocr_confidence=conf,
            needs_manual_verification=needs_ver,
        )
    if ext in settings.text_extension_set:
        headers, rows, text, warnings = parse_text_file(entry.temp_path)
        return as_pdf_result(
            extraction_method="text_txt",
            headers=headers,
            rows=rows,
            extracted_text=text,
            warnings=warnings,
        )
    if ext in settings.excel_extension_set:
        e2 = ExcelParser().parse(entry.temp_path)
        return as_pdf_result(
            extraction_method=e2.file_type,
            headers=e2.headers,
            rows=e2.rows,
            extracted_text="",
            warnings=e2.warnings,
        )
    raise FileValidationError(f"Unsupported file format '{ext}' in '{entry.sanitized_filename}'.")


def execute_reconciliation_from_files(
    *,
    excel_entry: StoredFileEntry | None = None,
    pdf_entry: StoredFileEntry | None = None,
    excel_entries: list[StoredFileEntry] | None = None,
    pdf_entries: list[StoredFileEntry] | None = None,
    request: ReconciliationRunRequest,
    settings: Settings,
) -> tuple[ReconciliationEngineResult, dict[str, Any], list[str]]:
    """Parse all source files in both categories, normalize per-file mappings, and reconcile."""
    resolved_excel = excel_entries if excel_entries is not None else ([excel_entry] if excel_entry else [])
    resolved_pdf = pdf_entries if pdf_entries is not None else ([pdf_entry] if pdf_entry else [])
    if not resolved_excel or not resolved_pdf:
        raise FileValidationError("At least one Ledger file and one Bank Statement file are required.")

    options = ReconciliationOptions(
        amount_tolerance=request.amount_tolerance,
        case_sensitive_utr=request.case_sensitive_utr,
        strip_separators=request.strip_separators,
        detect_duplicates=request.detect_duplicates,
        aggregate_partial_payments=request.aggregate_partial_payments,
    )

    all_excel_valid: list[NormalizedTransactionRow] = []
    all_excel_invalid: list[NormalizedTransactionRow] = []
    all_pdf_valid: list[NormalizedTransactionRow] = []
    all_pdf_invalid: list[NormalizedTransactionRow] = []
    all_warnings: list[str] = []

    strict_excel = len(resolved_excel) == 1
    first_excel_mapping: dict[str, Any] = {}
    for idx, entry in enumerate(resolved_excel):
        parsed = _parse_slot_file(
            entry,
            slot="excel",
            sheet_name=request.excel_mapping.sheet_name if idx == 0 else None,
            use_ocr=request.use_ocr,
            settings=settings,
        )
        assert isinstance(parsed, ExcelExtractionResult)
        all_warnings.extend(parsed.warnings)
        ex_utr = _resolve_column(
            requested=request.excel_mapping.utr_column,
            detected=parsed.suggested_utr_column,
            available=parsed.headers,
            label="Excel UTR column",
            filename=entry.sanitized_filename,
            strict_requested=strict_excel,
        )
        ex_amt = _resolve_column(
            requested=request.excel_mapping.amount_column,
            detected=parsed.suggested_amount_column,
            available=parsed.headers,
            label="Excel Amount column",
            filename=entry.sanitized_filename,
            strict_requested=strict_excel,
        )
        req_date = request.excel_mapping.date_column
        ex_date = req_date if (req_date and req_date in parsed.headers) else parsed.suggested_date_column
        req_desc = request.excel_mapping.description_column
        ex_desc = req_desc if (req_desc and req_desc in parsed.headers) else parsed.suggested_description_column

        tagged_rows = [{**row, "_source_filename": entry.sanitized_filename} for row in parsed.rows]
        valid_rows, invalid_rows = normalize_source_rows(
            tagged_rows,
            source="excel",
            utr_column=ex_utr,
            amount_column=ex_amt,
            date_column=ex_date if ex_date in parsed.headers else None,
            description_column=ex_desc if ex_desc in parsed.headers else None,
            options=options,
        )
        all_excel_valid.extend(valid_rows)
        all_excel_invalid.extend(invalid_rows)
        if idx == 0:
            first_excel_mapping = {
                "sheet_name": parsed.selected_sheet,
                "utr_column": ex_utr,
                "amount_column": ex_amt,
                "date_column": ex_date if ex_date in parsed.headers else None,
                "description_column": ex_desc if ex_desc in parsed.headers else None,
                "files": [e.sanitized_filename for e in resolved_excel],
            }

    strict_pdf = len(resolved_pdf) == 1
    first_pdf_mapping: dict[str, Any] = {}
    for idx, entry in enumerate(resolved_pdf):
        parsed = _parse_slot_file(
            entry,
            slot="pdf",
            sheet_name=None,
            use_ocr=request.use_ocr,
            settings=settings,
        )
        assert isinstance(parsed, PDFExtractionResult)
        all_warnings.extend(parsed.warnings)
        pd_utr = _resolve_column(
            requested=request.pdf_mapping.utr_column,
            detected=parsed.suggested_utr_column,
            available=parsed.headers,
            label="PDF UTR column",
            filename=entry.sanitized_filename,
            strict_requested=strict_pdf,
        )
        pd_amt = _resolve_column(
            requested=request.pdf_mapping.amount_column,
            detected=parsed.suggested_amount_column,
            available=parsed.headers,
            label="PDF Amount column",
            filename=entry.sanitized_filename,
            strict_requested=strict_pdf,
        )
        req_date = request.pdf_mapping.date_column
        pd_date = req_date if (req_date and req_date in parsed.headers) else parsed.suggested_date_column
        req_desc = request.pdf_mapping.description_column
        pd_desc = req_desc if (req_desc and req_desc in parsed.headers) else parsed.suggested_description_column

        tagged_rows = [{**row, "_source_filename": entry.sanitized_filename} for row in parsed.rows]
        valid_rows, invalid_rows = normalize_source_rows(
            tagged_rows,
            source="pdf",
            utr_column=pd_utr,
            amount_column=pd_amt,
            date_column=pd_date if pd_date in parsed.headers else None,
            description_column=pd_desc if pd_desc in parsed.headers else None,
            options=options,
        )
        all_pdf_valid.extend(valid_rows)
        all_pdf_invalid.extend(invalid_rows)
        if idx == 0:
            first_pdf_mapping = {
                "extraction_method": parsed.extraction_method,
                "utr_column": pd_utr,
                "amount_column": pd_amt,
                "date_column": pd_date if pd_date in parsed.headers else None,
                "description_column": pd_desc if pd_desc in parsed.headers else None,
                "files": [e.sanitized_filename for e in resolved_pdf],
            }

    engine_result = reconcile_normalized_rows(
        excel_valid=all_excel_valid,
        excel_invalid=all_excel_invalid,
        pdf_valid=all_pdf_valid,
        pdf_invalid=all_pdf_invalid,
        options=options,
    )

    mapping_used = {
        "excel": first_excel_mapping,
        "pdf": first_pdf_mapping,
        "options": {
            "amount_tolerance": format_decimal(request.amount_tolerance),
            "case_sensitive_utr": request.case_sensitive_utr,
            "strip_separators": request.strip_separators,
            "detect_duplicates": request.detect_duplicates,
            "aggregate_partial_payments": request.aggregate_partial_payments,
        },
    }

    combined_warnings = list(dict.fromkeys(all_warnings))
    return engine_result, mapping_used, combined_warnings
