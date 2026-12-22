"""Schemas for file upload, validation, Excel extraction, and PDF extraction endpoints."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class FileCategory(str, Enum):
    EXCEL = "excel"
    PDF = "pdf"


class UploadResponse(BaseModel):
    """Response metadata returned after a file upload is accepted into an isolated session."""

    file_id: str = Field(description="Randomized UUID4 hex identifier")
    session_id: str = Field(description="Isolated ephemeral session identifier")
    sanitized_filename: str
    category: FileCategory
    extension: str
    mime_type: str
    size_bytes: int
    stored_ephemerally: bool = True
    checks_passed: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class FileValidationResult(BaseModel):
    """Security and structural validation outcome for an uploaded file."""

    valid: bool
    file_id: str
    sanitized_filename: str
    category: FileCategory
    extension: str
    mime_type: str
    size_bytes: int
    signature_verified: bool
    checks_passed: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    note: str = Field(
        default="File passed security validation. Ready for isolated session upload and extraction."
    )


class ColumnMetadata(BaseModel):
    """Metadata describing a detected column in an uploaded dataset."""

    name: str
    inferred_type: str = Field(description="string | number | date | currency | unknown")
    sample_values: list[str] = Field(default_factory=list)
    null_count: int = 0


class SuggestedMapping(BaseModel):
    """Auto-detected canonical column suggestions for user confirmation."""

    utr_column: str | None = None
    amount_column: str | None = None
    date_column: str | None = None
    description_column: str | None = None


class ExcelExtractionRequest(BaseModel):
    """Request parameters for extracting sheets and records from Excel/CSV."""

    file_id: str = Field(..., min_length=32, max_length=32)
    sheet_name: str | None = Field(default=None, description="Worksheet name; defaults to first sheet")
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class ExcelExtractionResponse(BaseModel):
    """Structured Excel/CSV extraction result."""

    file_id: str
    file_type: str
    sheet_names: list[str]
    selected_sheet: str
    header_row_index: int
    headers: list[str]
    columns: list[ColumnMetadata] = Field(default_factory=list)
    suggested_mapping: SuggestedMapping
    rows: list[dict[str, Any]] = Field(default_factory=list)
    total_rows: int
    limit: int
    offset: int
    warnings: list[str] = Field(default_factory=list)


class PDFPageDiagnostics(BaseModel):
    """Extraction details for a single PDF page."""

    page_number: int
    method: str  # digital | ocr | ocr_unavailable
    char_count: int
    tables_found: int
    extracted_count: int = 0
    valid_rrn_count: int = 0
    missing_rrn_count: int = 0
    ocr_confidence: float | None = None
    needs_manual_verification: bool = False
    warning: str | None = None


class PDFExtractionRequest(BaseModel):
    """Request parameters for digital and scanned PDF extraction."""

    file_id: str = Field(..., min_length=32, max_length=32)
    use_ocr: bool = Field(default=False, description="Force OCR even on pages with digital text")
    ocr_confidence_threshold: float = Field(default=75.0, ge=0.0, le=100.0)
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class PDFExtractionResponse(BaseModel):
    """Structured PDF extraction result including audit text and OCR diagnostics."""

    file_id: str
    page_count: int
    extraction_method: str
    ocr_used: bool
    ocr_available: bool
    requires_manual_mapping: bool
    needs_manual_verification: bool
    mean_ocr_confidence: float | None = None
    headers: list[str] = Field(default_factory=list)
    columns: list[ColumnMetadata] = Field(default_factory=list)
    suggested_mapping: SuggestedMapping
    rows: list[dict[str, Any]] = Field(default_factory=list)
    total_rows: int
    limit: int
    offset: int
    removed_headers_footers: list[str] = Field(default_factory=list)
    pages: list[PDFPageDiagnostics] = Field(default_factory=list)
    extracted_text: str = ""
    warnings: list[str] = Field(default_factory=list)


class FilePreviewRequest(BaseModel):
    """Parameters controlling extracted record preview."""

    sheet_name: str | None = Field(default=None, description="Optional Excel worksheet name")
    page_range: str | None = Field(default=None, description="Optional PDF page range")
    limit: int = Field(default=25, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    use_ocr: bool = Field(default=False, description="Force OCR fallback for scanned PDFs")


class FilePreviewResponse(BaseModel):
    """Unified preview response for either Excel/CSV or PDF sources."""

    file_id: str
    source_type: FileCategory
    columns: list[ColumnMetadata] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    total_rows_detected: int = 0
    extraction_method: str
    suggested_mapping: SuggestedMapping = Field(default_factory=SuggestedMapping)
    warnings: list[str] = Field(default_factory=list)
