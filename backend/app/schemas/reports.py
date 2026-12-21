"""Schemas for reconciliation report generation and download."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class ReportFormat(str, Enum):
    XLSX = "xlsx"
    CSV = "csv"
    PDF = "pdf"


class ReportScope(str, Enum):
    ALL = "all"
    SUMMARY = "summary"
    DISCREPANCIES = "discrepancies"
    MISSING = "missing"
    DUPLICATES = "duplicates"


class ReportGenerateRequest(BaseModel):
    """Request parameters for generating an exportable reconciliation report."""

    format: ReportFormat = ReportFormat.XLSX
    scope: ReportScope = ReportScope.ALL
    include_matched: bool = True
    include_discrepancies: bool = True
    include_summary_sheet: bool = True
    report_title: str | None = Field(default=None, max_length=120)


class ReportMetadata(BaseModel):
    """Metadata describing a generated report artifact."""

    report_id: str
    job_id: str
    format: ReportFormat
    scope: ReportScope = ReportScope.ALL
    filename: str
    content_type: str = "application/octet-stream"
    generated_at: datetime
    size_bytes: int = 0
    implementation_phase: str = "Phase 3"


class ReportListPage(BaseModel):
    """List of available generated reports."""

    items: list[ReportMetadata] = Field(default_factory=list)
    total: int = 0
    persistence_enabled: bool = False
    implementation_phase: str = "Phase 3"
