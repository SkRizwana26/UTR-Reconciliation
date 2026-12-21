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
    reconcile_transactions,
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
) -> str:
    chosen = requested or detected
    if not chosen:
        raise FileValidationError(
            f"Could not automatically detect {label}. Please specify it manually.",
            code="COLUMN_MAPPING_REQUIRED",
            details={"available_columns": available},
        )
    if chosen not in available:
        raise FileValidationError(
            f"Selected {label} '{chosen}' does not exist in extracted headers.",
            code="COLUMN_NOT_FOUND",
            details={"column": chosen, "available_columns": available},
        )
    return chosen


def execute_reconciliation_from_files(
    *,
    excel_entry: StoredFileEntry,
    pdf_entry: StoredFileEntry,
    request: ReconciliationRunRequest,
    settings: Settings,
) -> tuple[ReconciliationEngineResult, dict[str, Any], list[str]]:
    """Parse both source files (any supported format), resolve mappings, and execute reconciliation."""
    ext1 = excel_entry.extension.lower()
    if ext1 in settings.excel_extension_set:
        excel_res = ExcelParser().parse(
            excel_entry.temp_path,
            sheet_name=request.excel_mapping.sheet_name,
        )
    elif ext1 in settings.pdf_extension_set:
        p1 = BankPDFParser(settings=settings).parse(excel_entry.temp_path, use_ocr=request.use_ocr)
        excel_res = as_excel_result(file_type="pdf", headers=p1.headers, rows=p1.rows, warnings=p1.warnings)
    elif ext1 in settings.image_extension_set:
        headers, rows, _text, _conf, _avail, _needs, warnings = parse_image_file(excel_entry.temp_path, settings)
        excel_res = as_excel_result(file_type=ext1.lstrip("."), headers=headers, rows=rows, warnings=warnings)
    elif ext1 in settings.text_extension_set:
        headers, rows, _text, warnings = parse_text_file(excel_entry.temp_path)
        excel_res = as_excel_result(file_type="txt", headers=headers, rows=rows, warnings=warnings)
    else:
        raise FileValidationError(f"Unsupported file format '{ext1}'.")

    ext2 = pdf_entry.extension.lower()
    if ext2 in settings.pdf_extension_set:
        pdf_res = BankPDFParser(settings=settings).parse(pdf_entry.temp_path, use_ocr=request.use_ocr)
    elif ext2 in settings.image_extension_set:
        headers, rows, text, conf, ocr_avail, needs_ver, warnings = parse_image_file(pdf_entry.temp_path, settings)
        pdf_res = as_pdf_result(
            extraction_method=f"ocr_{ext2.lstrip('.')}",
            headers=headers,
            rows=rows,
            extracted_text=text,
            warnings=warnings,
            ocr_used=True,
            ocr_available=ocr_avail,
            mean_ocr_confidence=conf,
            needs_manual_verification=needs_ver,
        )
    elif ext2 in settings.text_extension_set:
        headers, rows, text, warnings = parse_text_file(pdf_entry.temp_path)
        pdf_res = as_pdf_result(
            extraction_method="text_txt",
            headers=headers,
            rows=rows,
            extracted_text=text,
            warnings=warnings,
        )
    elif ext2 in settings.excel_extension_set:
        e2 = ExcelParser().parse(pdf_entry.temp_path)
        pdf_res = as_pdf_result(
            extraction_method=e2.file_type,
            headers=e2.headers,
            rows=e2.rows,
            extracted_text="",
            warnings=e2.warnings,
        )
    else:
        raise FileValidationError(f"Unsupported file format '{ext2}'.")

    ex_utr = _resolve_column(
        requested=request.excel_mapping.utr_column,
        detected=excel_res.suggested_utr_column,
        available=excel_res.headers,
        label="Excel UTR column",
    )
    ex_amt = _resolve_column(
        requested=request.excel_mapping.amount_column,
        detected=excel_res.suggested_amount_column,
        available=excel_res.headers,
        label="Excel Amount column",
    )
    pd_utr = _resolve_column(
        requested=request.pdf_mapping.utr_column,
        detected=pdf_res.suggested_utr_column,
        available=pdf_res.headers,
        label="PDF UTR column",
    )
    pd_amt = _resolve_column(
        requested=request.pdf_mapping.amount_column,
        detected=pdf_res.suggested_amount_column,
        available=pdf_res.headers,
        label="PDF Amount column",
    )

    ex_date = request.excel_mapping.date_column or excel_res.suggested_date_column
    ex_desc = request.excel_mapping.description_column or excel_res.suggested_description_column
    pd_date = request.pdf_mapping.date_column or pdf_res.suggested_date_column
    pd_desc = request.pdf_mapping.description_column or pdf_res.suggested_description_column

    options = ReconciliationOptions(
        amount_tolerance=request.amount_tolerance,
        case_sensitive_utr=request.case_sensitive_utr,
        strip_separators=request.strip_separators,
        detect_duplicates=request.detect_duplicates,
        aggregate_partial_payments=request.aggregate_partial_payments,
    )

    engine_result = reconcile_transactions(
        excel_rows=excel_res.rows,
        pdf_rows=pdf_res.rows,
        excel_utr_column=ex_utr,
        excel_amount_column=ex_amt,
        pdf_utr_column=pd_utr,
        pdf_amount_column=pd_amt,
        excel_date_column=ex_date if ex_date in excel_res.headers else None,
        excel_description_column=ex_desc if ex_desc in excel_res.headers else None,
        pdf_date_column=pd_date if pd_date in pdf_res.headers else None,
        pdf_description_column=pd_desc if pd_desc in pdf_res.headers else None,
        options=options,
    )

    mapping_used = {
        "excel": {
            "sheet_name": excel_res.selected_sheet,
            "utr_column": ex_utr,
            "amount_column": ex_amt,
            "date_column": ex_date if ex_date in excel_res.headers else None,
            "description_column": ex_desc if ex_desc in excel_res.headers else None,
        },
        "pdf": {
            "extraction_method": pdf_res.extraction_method,
            "utr_column": pd_utr,
            "amount_column": pd_amt,
            "date_column": pd_date if pd_date in pdf_res.headers else None,
            "description_column": pd_desc if pd_desc in pdf_res.headers else None,
        },
        "options": {
            "amount_tolerance": format_decimal(request.amount_tolerance),
            "case_sensitive_utr": request.case_sensitive_utr,
            "strip_separators": request.strip_separators,
            "detect_duplicates": request.detect_duplicates,
            "aggregate_partial_payments": request.aggregate_partial_payments,
        },
    }

    combined_warnings = list(dict.fromkeys(excel_res.warnings + pdf_res.warnings))
    return engine_result, mapping_used, combined_warnings
