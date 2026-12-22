"""Pydantic schemas for permanent mismatched UTR storage."""

from pydantic import BaseModel, Field


class MismatchedUtrItem(BaseModel):
    """A permanently stored mismatched UTR record."""

    utr_number: str = Field(..., min_length=1, max_length=128)
    transaction_date: str | None = Field(default=None, max_length=64)
    amount_difference: str | None = Field(default=None, max_length=64)


class MismatchedUtrListResponse(BaseModel):
    """List of permanently stored mismatched UTR records."""

    items: list[MismatchedUtrItem] = Field(default_factory=list)
    total: int = 0
    total_stored: int | None = None
    search_query: str | None = None


class MismatchedUtrCountResponse(BaseModel):
    """Total count of unique mismatched UTR numbers in Neon PostgreSQL."""

    count: int = 0


class MismatchedUtrDeleteResponse(BaseModel):
    """Result of deleting a stored mismatched UTR number."""

    utr_number: str
    deleted: bool


class MismatchedUtrBulkDeleteRequest(BaseModel):
    """Request payload for bulk deleting stored mismatched UTRs."""

    utr_numbers: list[str] = Field(..., min_length=1, max_length=1000)


class MismatchedUtrBulkDeleteResponse(BaseModel):
    """Result of bulk deleting stored mismatched UTR numbers."""

    deleted_utrs: list[str] = Field(default_factory=list)
    deleted_count: int = 0


class MismatchedUtrPersistenceStatus(BaseModel):
    """Honest persistence outcome reported after a reconciliation completes."""

    attempted: int = 0
    inserted: int = 0
    skipped_duplicates: int = 0
    saved: bool = False
    error: str | None = None
