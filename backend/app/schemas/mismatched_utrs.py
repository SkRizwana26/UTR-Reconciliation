"""Pydantic schemas for permanent mismatched UTR storage (strictly UTR numbers only)."""

from pydantic import BaseModel, Field


class MismatchedUtrItem(BaseModel):
    """A single permanently stored mismatched UTR number (no financial data)."""

    utr_number: str = Field(..., min_length=1, max_length=128)


class MismatchedUtrListResponse(BaseModel):
    """List of permanently stored mismatched UTR numbers."""

    items: list[MismatchedUtrItem] = Field(default_factory=list)
    total: int = 0
    search_query: str | None = None


class MismatchedUtrCountResponse(BaseModel):
    """Total count of unique mismatched UTR numbers in Neon PostgreSQL."""

    count: int = 0


class MismatchedUtrDeleteResponse(BaseModel):
    """Result of deleting a stored mismatched UTR number."""

    utr_number: str
    deleted: bool


class MismatchedUtrPersistenceStatus(BaseModel):
    """Honest persistence outcome reported after a reconciliation completes."""

    attempted: int = 0
    inserted: int = 0
    skipped_duplicates: int = 0
    saved: bool = False
    error: str | None = None
