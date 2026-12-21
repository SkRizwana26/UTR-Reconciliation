"""Schemas for column mapping and reconciliation configuration."""

from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field


class MatchingMode(str, Enum):
    EXACT = "exact"
    NORMALIZED_UTR = "normalized_utr"
    FUZZY_ASSISTED = "fuzzy_assisted"


class SourceColumnMapping(BaseModel):
    """Column bindings for either the Excel ledger or the Bank PDF statement."""

    utr_column: str = Field(..., min_length=1, max_length=120)
    amount_column: str = Field(..., min_length=1, max_length=120)
    date_column: str | None = Field(default=None, max_length=120)
    description_column: str | None = Field(default=None, max_length=120)
    debit_column: str | None = Field(default=None, max_length=120)
    credit_column: str | None = Field(default=None, max_length=120)


class ReconciliationConfig(BaseModel):
    """Rules controlling how UTR records are compared."""

    matching_mode: MatchingMode = Field(default=MatchingMode.NORMALIZED_UTR)
    amount_tolerance: Decimal = Field(
        default=Decimal("0.00"),
        ge=Decimal("0.00"),
        le=Decimal("10000.00"),
        description="Maximum absolute currency difference still treated as matched.",
    )
    case_sensitive_utr: bool = False
    strip_whitespace_and_hyphens: bool = True
    detect_duplicates: bool = True
    include_unmatched_records: bool = True


class ColumnMappingRequest(BaseModel):
    """Request payload binding Excel and PDF file IDs to column mappings."""

    excel_file_id: str = Field(..., min_length=32, max_length=32)
    pdf_file_id: str = Field(..., min_length=32, max_length=32)
    excel_mapping: SourceColumnMapping
    pdf_mapping: SourceColumnMapping
    config: ReconciliationConfig = Field(default_factory=ReconciliationConfig)


class ColumnMappingResponse(BaseModel):
    """Saved mapping session metadata."""

    session_id: str
    excel_file_id: str
    pdf_file_id: str
    excel_mapping: SourceColumnMapping
    pdf_mapping: SourceColumnMapping
    config: ReconciliationConfig
    implementation_phase: str = "Phase 3"
