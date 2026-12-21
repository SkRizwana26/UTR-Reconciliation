"""Excel/CSV and PDF extraction endpoints (/api/v1/extraction/*)."""

from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import FileValidationError
from app.parsers.document_parser import (
    as_excel_result,
    as_pdf_result,
    parse_image_file,
    parse_text_file,
)
from app.parsers.excel_parser import ExcelParser
from app.parsers.pdf_parser import BankPDFParser
from app.schemas.common import ApiResponse
from app.schemas.files import (
    ColumnMetadata,
    ExcelExtractionRequest,
    ExcelExtractionResponse,
    FileCategory,
    FilePreviewRequest,
    FilePreviewResponse,
    PDFExtractionRequest,
    PDFExtractionResponse,
    SuggestedMapping,
)
from app.services.reconciliation_service import (
    serialize_excel_extraction,
    serialize_pdf_extraction,
)
from app.services.session_store import session_store

router = APIRouter(prefix="/extraction", tags=["Data Extraction"])


@router.post(
    "/excel",
    response_model=ApiResponse[ExcelExtractionResponse],
    summary="Extract worksheets, headers, suggested mappings, and rows from Excel/CSV",
)
async def extract_excel(
    request: ExcelExtractionRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[ExcelExtractionResponse]:
    """Parse uploaded file in Slot 1 (.xlsx, .xls, .csv, .pdf, images, or .txt)."""
    entry = session_store.get_file(request.file_id, settings)
    ext = entry.extension.lower()
    if ext in settings.excel_extension_set:
        result = ExcelParser().parse(entry.temp_path, sheet_name=request.sheet_name)
    elif ext in settings.pdf_extension_set:
        pdf_res = BankPDFParser(settings=settings).parse(entry.temp_path, use_ocr=False)
        result = as_excel_result(
            file_type="pdf",
            headers=pdf_res.headers,
            rows=pdf_res.rows,
            warnings=pdf_res.warnings,
        )
    elif ext in settings.image_extension_set:
        headers, rows, _text, _conf, _used, _needs, warnings = parse_image_file(
            entry.temp_path, settings
        )
        result = as_excel_result(
            file_type=ext.lstrip("."),
            headers=headers,
            rows=rows,
            warnings=warnings,
        )
    elif ext in settings.text_extension_set:
        headers, rows, _text, warnings = parse_text_file(entry.temp_path)
        result = as_excel_result(
            file_type="txt",
            headers=headers,
            rows=rows,
            warnings=warnings,
        )
    else:
        raise FileValidationError(f"Unsupported file format '{ext}'.")
    data = serialize_excel_extraction(
        entry.file_id,
        result,
        limit=request.limit,
        offset=request.offset,
    )
    return ApiResponse(
        success=True,
        message=f"Extracted {result.total_rows} row(s) from sheet '{result.selected_sheet}'.",
        data=data,
    )


@router.post(
    "/pdf",
    response_model=ApiResponse[PDFExtractionResponse],
    summary="Extract tables, audit text, and OCR diagnostics from digital/scanned Bank PDF",
)
async def extract_pdf(
    request: PDFExtractionRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[PDFExtractionResponse]:
    """Parse uploaded file in Slot 2 (.pdf, images via OCR, .txt, .xlsx, .xls, or .csv)."""
    entry = session_store.get_file(request.file_id, settings)
    ext = entry.extension.lower()
    if ext in settings.pdf_extension_set:
        result = BankPDFParser(settings=settings).parse(
            entry.temp_path,
            use_ocr=request.use_ocr,
            ocr_confidence_threshold=request.ocr_confidence_threshold,
        )
    elif ext in settings.image_extension_set:
        headers, rows, text, conf, ocr_avail, needs_ver, warnings = parse_image_file(
            entry.temp_path,
            settings,
            confidence_threshold=request.ocr_confidence_threshold,
        )
        result = as_pdf_result(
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
    elif ext in settings.text_extension_set:
        headers, rows, text, warnings = parse_text_file(entry.temp_path)
        result = as_pdf_result(
            extraction_method="text_txt",
            headers=headers,
            rows=rows,
            extracted_text=text,
            warnings=warnings,
        )
    elif ext in settings.excel_extension_set:
        ex_res = ExcelParser().parse(entry.temp_path)
        result = as_pdf_result(
            extraction_method=ex_res.file_type,
            headers=ex_res.headers,
            rows=ex_res.rows,
            extracted_text="",
            warnings=ex_res.warnings,
        )
    else:
        raise FileValidationError(f"Unsupported file format '{ext}'.")
    data = serialize_pdf_extraction(
        entry.file_id,
        result,
        limit=request.limit,
        offset=request.offset,
    )
    return ApiResponse(
        success=True,
        message=f"Processed {result.page_count} page(s) using {result.extraction_method}.",
        data=data,
    )


@router.post(
    "/{file_id}/preview",
    response_model=ApiResponse[FilePreviewResponse],
    summary="Unified preview of extracted records for an uploaded Excel or PDF file",
)
async def preview_extracted_records(
    file_id: str,
    request: FilePreviewRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[FilePreviewResponse]:
    """Preview extracted records and detected columns for either spreadsheet or PDF uploads."""
    entry = session_store.get_file(file_id, settings)
    if entry.category == "excel":
        res = ExcelParser().parse(entry.temp_path, sheet_name=request.sheet_name)
        return ApiResponse(
            success=True,
            message="Excel/CSV preview extracted.",
            data=FilePreviewResponse(
                file_id=entry.file_id,
                source_type=FileCategory.EXCEL,
                columns=[
                    ColumnMetadata(
                        name=c.name,
                        inferred_type=c.inferred_type,
                        sample_values=c.sample_values,
                        null_count=c.null_count,
                    )
                    for c in res.columns
                ],
                rows=res.rows[request.offset : request.offset + request.limit],
                total_rows_detected=res.total_rows,
                extraction_method=res.file_type,
                suggested_mapping=SuggestedMapping(
                    utr_column=res.suggested_utr_column,
                    amount_column=res.suggested_amount_column,
                    date_column=res.suggested_date_column,
                    description_column=res.suggested_description_column,
                ),
                warnings=res.warnings,
            ),
        )

    pdf_res = BankPDFParser(settings=settings).parse(entry.temp_path, use_ocr=request.use_ocr)
    return ApiResponse(
        success=True,
        message="PDF preview extracted.",
        data=FilePreviewResponse(
            file_id=entry.file_id,
            source_type=FileCategory.PDF,
            columns=[
                ColumnMetadata(
                    name=c.name,
                    inferred_type=c.inferred_type,
                    sample_values=c.sample_values,
                    null_count=c.null_count,
                )
                for c in pdf_res.columns
            ],
            rows=pdf_res.rows[request.offset : request.offset + request.limit],
            total_rows_detected=pdf_res.total_rows,
            extraction_method=pdf_res.extraction_method,
            suggested_mapping=SuggestedMapping(
                utr_column=pdf_res.suggested_utr_column,
                amount_column=pdf_res.suggested_amount_column,
                date_column=pdf_res.suggested_date_column,
                description_column=pdf_res.suggested_description_column,
            ),
            warnings=pdf_res.warnings,
        ),
    )


@router.get(
    "/{file_id}/columns",
    response_model=ApiResponse[list[ColumnMetadata]],
    summary="List detected columns for an uploaded file",
)
async def get_detected_columns(
    file_id: str,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[list[ColumnMetadata]]:
    """Return detected column headers and inferred types for an uploaded file."""
    entry = session_store.get_file(file_id, settings)
    if entry.category == "excel":
        cols = ExcelParser().parse(entry.temp_path).columns
    else:
        cols = BankPDFParser(settings=settings).parse(entry.temp_path).columns

    return ApiResponse(
        success=True,
        message=f"Detected {len(cols)} column(s).",
        data=[
            ColumnMetadata(
                name=c.name,
                inferred_type=c.inferred_type,
                sample_values=c.sample_values,
                null_count=c.null_count,
            )
            for c in cols
        ],
    )
