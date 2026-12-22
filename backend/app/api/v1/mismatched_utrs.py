"""API endpoints for permanently stored mismatched UTR numbers (Neon PostgreSQL)."""

from fastapi import APIRouter, Depends, Query

from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError
from app.schemas.common import ApiResponse
from app.schemas.mismatched_utrs import (
    MismatchedUtrBulkDeleteRequest,
    MismatchedUtrBulkDeleteResponse,
    MismatchedUtrCountResponse,
    MismatchedUtrDeleteResponse,
    MismatchedUtrItem,
    MismatchedUtrListResponse,
)
from app.services.mismatched_utr_store import (
    count_mismatched_utrs,
    delete_mismatched_utr,
    delete_mismatched_utrs_bulk,
    list_mismatched_utrs,
)

router = APIRouter(prefix="/mismatched-utrs", tags=["Mismatched UTRs"])


@router.get(
    "",
    response_model=ApiResponse[MismatchedUtrListResponse],
    summary="List permanently stored mismatched UTR numbers (no financial data)",
)
async def get_mismatched_utrs(
    q: str | None = Query(
        default=None,
        max_length=128,
        description="Optional case-insensitive substring search by UTR number",
    ),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[MismatchedUtrListResponse]:
    """Return stored mismatched UTR records from Neon PostgreSQL."""
    records = list_mismatched_utrs(settings, q=q)
    items = [
        MismatchedUtrItem(
            utr_number=r.utr_number,
            transaction_date=r.transaction_date,
            amount_difference=r.amount_difference,
        )
        for r in records
    ]
    total_stored = count_mismatched_utrs(settings) if (q and q.strip()) else len(items)
    return ApiResponse(
        success=True,
        message=f"Returned {len(items)} mismatched UTR number(s).",
        data=MismatchedUtrListResponse(
            items=items,
            total=len(items),
            total_stored=total_stored,
            search_query=q,
        ),
    )


@router.get(
    "/count",
    response_model=ApiResponse[MismatchedUtrCountResponse],
    summary="Return total count of unique permanently stored mismatched UTRs",
)
async def get_mismatched_utrs_count(
    settings: Settings = Depends(get_settings),
) -> ApiResponse[MismatchedUtrCountResponse]:
    """Return total unique count of mismatched UTR numbers stored in Neon."""
    total = count_mismatched_utrs(settings)
    return ApiResponse(
        success=True,
        message=f"Total unique mismatched UTRs: {total}.",
        data=MismatchedUtrCountResponse(count=total),
    )


@router.post(
    "/bulk-delete",
    response_model=ApiResponse[MismatchedUtrBulkDeleteResponse],
    summary="Bulk delete multiple stored mismatched UTR numbers from Neon PostgreSQL",
)
async def bulk_remove_mismatched_utrs(
    payload: MismatchedUtrBulkDeleteRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[MismatchedUtrBulkDeleteResponse]:
    """Delete multiple mismatched UTR numbers from Neon PostgreSQL in one transaction."""
    deleted = delete_mismatched_utrs_bulk(payload.utr_numbers, settings)
    return ApiResponse(
        success=True,
        message=f"Deleted {len(deleted)} mismatched UTR(s) from Neon PostgreSQL.",
        data=MismatchedUtrBulkDeleteResponse(
            deleted_utrs=deleted,
            deleted_count=len(deleted),
        ),
    )


@router.delete(
    "/{utr_number}",
    response_model=ApiResponse[MismatchedUtrDeleteResponse],
    summary="Delete a specific stored mismatched UTR number from Neon PostgreSQL",
)
async def remove_mismatched_utr(
    utr_number: str,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[MismatchedUtrDeleteResponse]:
    """Delete a single mismatched UTR number from Neon PostgreSQL."""
    deleted_utr = delete_mismatched_utr(utr_number, settings)
    if deleted_utr is None:
        raise NotFoundError(f"Mismatched UTR '{utr_number}' was not found.")
    return ApiResponse(
        success=True,
        message=f"Deleted mismatched UTR '{deleted_utr}' from Neon PostgreSQL.",
        data=MismatchedUtrDeleteResponse(utr_number=deleted_utr, deleted=True),
    )
