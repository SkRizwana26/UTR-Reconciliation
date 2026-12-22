"""Schemas for reconciliation execution, preview, summary, duplicates, and paginated results."""

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.schemas.mapping import ReconciliationConfig


class ReconciliationStatus(str, Enum):
    CREATED = "created"
    FILES_UPLOADED = "files_uploaded"
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class MatchCategory(str, Enum):
    MATCHED = "MATCHED"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
    MISSING_IN_EXCEL = "MISSING_IN_EXCEL"
    MISSING_IN_PDF = "MISSING_IN_PDF"
    MISSING_RRN = "MISSING_RRN"


class SourceMappingInput(BaseModel):
    """Column names to extract from a single source (Excel or PDF)."""

    utr_column: str | None = Field(
        default=None,
        description="Leave blank to use automatic column detection.",
    )
    amount_column: str | None = Field(
        default=None,
        description="Leave blank to use automatic column detection.",
    )
    date_column: str | None = None
    description_column: str | None = None
    sheet_name: str | None = Field(
        default=None,
        description="Optional worksheet name for Excel files.",
    )


class ReconciliationRunRequest(BaseModel):
    """Request payload for /reconciliation/preview and /reconciliation/run."""

    session_id: str | None = Field(default=None, min_length=32, max_length=32)
    excel_file_id: str | None = Field(default=None, min_length=32, max_length=32)
    pdf_file_id: str | None = Field(default=None, min_length=32, max_length=32)
    excel_file_ids: list[str] = Field(default_factory=list)
    pdf_file_ids: list[str] = Field(default_factory=list)
    job_name: str | None = Field(default=None, max_length=120)
    excel_mapping: SourceMappingInput = Field(default_factory=SourceMappingInput)
    pdf_mapping: SourceMappingInput = Field(default_factory=SourceMappingInput)
    amount_tolerance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    case_sensitive_utr: bool = False
    strip_separators: bool = True
    detect_duplicates: bool = True
    aggregate_partial_payments: bool = True
    use_ocr: bool = False
    cleanup_source_files: bool = Field(
        default=False,
        description="If true, immediately delete temporary uploaded source files after reconciliation finishes.",
    )
    preview_limit: int = Field(default=25, ge=1, le=200)

    @staticmethod
    def _merge_ids(primary: str | None, extra: list[str]) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        for raw in ([primary] if primary else []) + list(extra):
            cleaned = (raw or "").strip()
            if not cleaned or cleaned in seen:
                continue
            if len(cleaned) != 32:
                raise ValueError(f"Invalid file_id '{cleaned}'; expected 32-character hex ID.")
            seen.add(cleaned)
            ordered.append(cleaned)
        return ordered

    @model_validator(mode="after")
    def _validate_file_lists(self) -> "ReconciliationRunRequest":
        ex = self._merge_ids(self.excel_file_id, self.excel_file_ids)
        pd = self._merge_ids(self.pdf_file_id, self.pdf_file_ids)
        if not ex:
            raise ValueError("At least one Ledger (excel) file_id is required.")
        if not pd:
            raise ValueError("At least one Bank Statement (pdf) file_id is required.")
        self.excel_file_ids = ex
        self.pdf_file_ids = pd
        if not self.excel_file_id:
            self.excel_file_id = ex[0]
        if not self.pdf_file_id:
            self.pdf_file_id = pd[0]
        return self

    @property
    def resolved_excel_file_ids(self) -> list[str]:
        return self._merge_ids(self.excel_file_id, self.excel_file_ids)

    @property
    def resolved_pdf_file_ids(self) -> list[str]:
        return self._merge_ids(self.pdf_file_id, self.pdf_file_ids)


class StartReconciliationRequest(BaseModel):
    """Compatibility payload for legacy /reconciliation/start route."""

    session_id: str = Field(..., min_length=1, max_length=64)
    job_name: str | None = Field(default=None, max_length=120)
    config_override: ReconciliationConfig | None = None


class SourceTransactionAudit(BaseModel):
    """Original normalized transaction row preserved for audit inspection."""

    source: str
    row_number: int
    page_number: int | None = None
    raw_utr: str
    normalized_utr: str | None = None
    raw_amount: str
    amount: str | None = None
    date: str | None = None
    description: str | None = None
    valid: bool
    source_filename: str | None = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    original_data: dict[str, Any] = Field(default_factory=dict)


class ReconciledTransactionItem(BaseModel):
    """Row-level reconciliation outcome for a distinct normalized UTR."""

    utr_number: str
    status: MatchCategory
    excel_amount: str | None = None
    pdf_amount: str | None = None
    difference: str | None = None
    absolute_difference: str | None = None
    excel_count: int
    pdf_count: int
    is_duplicate_in_excel: bool
    is_duplicate_in_pdf: bool
    is_aggregated: bool
    is_partial_payment: bool
    needs_manual_review: bool
    notes: list[str] = Field(default_factory=list)
    excel_transactions: list[SourceTransactionAudit] = Field(default_factory=list)
    pdf_transactions: list[SourceTransactionAudit] = Field(default_factory=list)


class DuplicateGroupItem(BaseModel):
    """Duplicate UTR audit group with all original occurrences preserved."""

    utr_number: str
    excel_count: int
    pdf_count: int
    duplicate_in_excel: bool
    duplicate_in_pdf: bool
    excel_total: str
    pdf_total: str
    aggregated_in_reconciliation: bool
    needs_manual_review: bool
    excel_transactions: list[SourceTransactionAudit] = Field(default_factory=list)
    pdf_transactions: list[SourceTransactionAudit] = Field(default_factory=list)


class ReconciliationSummary(BaseModel):
    """Aggregate exact-Decimal reconciliation metrics (zero double-counting)."""

    session_id: str
    total_excel_records: int
    total_pdf_records: int
    invalid_excel_records: int
    invalid_pdf_records: int
    unique_excel_utr_count: int
    unique_pdf_utr_count: int
    total_reconciled_groups: int
    matched_count: int
    amount_mismatch_count: int
    missing_in_excel_count: int
    missing_in_pdf_count: int
    missing_rrn_count: int = 0
    duplicate_utr_excel_count: int
    duplicate_utr_pdf_count: int
    duplicate_extra_excel_rows: int
    duplicate_extra_pdf_rows: int
    partial_payment_match_count: int
    manual_review_count: int
    total_excel_amount: str
    total_pdf_amount: str
    total_matched_excel_amount: str
    total_matched_pdf_amount: str
    total_absolute_discrepancy: str
    net_variance: str
    match_rate_percent: float
    execution_time_ms: float


class ReconciliationPreviewResponse(BaseModel):
    """Dry-run reconciliation summary and sample results."""

    summary: ReconciliationSummary
    sample_transactions: list[ReconciledTransactionItem] = Field(default_factory=list)
    duplicates_count: int
    mapping_used: dict[str, Any]
    warnings: list[str] = Field(default_factory=list)


class ReconciliationSessionFile(BaseModel):
    """Sanitized metadata of a file attached to a session (no filesystem path)."""

    file_id: str
    sanitized_filename: str
    category: str
    extension: str
    size_bytes: int
    uploaded_at: datetime


from app.schemas.mismatched_utrs import MismatchedUtrPersistenceStatus


class ReconciliationSessionDetail(BaseModel):
    """Full status snapshot for a reconciliation session."""

    session_id: str
    job_name: str | None = None
    status: ReconciliationStatus
    created_at: datetime
    updated_at: datetime
    files: list[ReconciliationSessionFile] = Field(default_factory=list)
    mapping_used: dict[str, Any] | None = None
    summary: ReconciliationSummary | None = None
    mismatched_utrs_persistence: MismatchedUtrPersistenceStatus | None = None


class ReconciliationTransactionsPage(BaseModel):
    """Paginated, filtered, and searchable reconciliation transactions."""

    session_id: str
    items: list[ReconciledTransactionItem] = Field(default_factory=list)
    total: int
    limit: int
    offset: int
    status_filter: str | None = None
    search_query: str | None = None
    needs_manual_review: bool | None = None


class ReconciliationDuplicatesPage(BaseModel):
    """Paginated list of duplicate UTR groups."""

    session_id: str
    items: list[DuplicateGroupItem] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class ReconciliationJob(BaseModel):
    """Status snapshot for a reconciliation job."""

    job_id: str
    session_id: str
    job_name: str | None = None
    status: ReconciliationStatus
    created_at: datetime
    completed_at: datetime | None = None


class ReconciliationHistoryItem(BaseModel):
    """Summary entry for active reconciliation sessions."""

    job_id: str
    job_name: str
    excel_filename: str | None = None
    pdf_filename: str | None = None
    status: ReconciliationStatus
    created_at: datetime
    total_records: int = 0
    matched_count: int = 0
    mismatched_count: int = 0
    missing_count: int = 0
    duplicate_count: int = 0
    discrepancy_count: int = 0
    mismatch_discrepancy_amount: str = "0.00"
    missing_discrepancy_amount: str = "0.00"
    total_absolute_discrepancy: str = "0.00"


class ReconciliationHistoryPage(BaseModel):
    """List of reconciliation history records currently stored ephemerally."""

    items: list[ReconciliationHistoryItem] = Field(default_factory=list)
    total: int = 0
    persistence_enabled: bool = False
    implementation_phase: str = "Phase 2 (Ephemeral In-Memory)"


class ReconciliationResultItem(BaseModel):
    """Legacy row-level summary schema kept for backward compatibility."""

    utr_number: str
    category: MatchCategory
    excel_amount: str | None = None
    pdf_amount: str | None = None
    variance: str | None = None
    transaction_date: str | None = None
    notes: str | None = None


class ReconciliationResultsPage(BaseModel):
    """Legacy paginated results schema."""

    job_id: str
    items: list[ReconciliationResultItem] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0
