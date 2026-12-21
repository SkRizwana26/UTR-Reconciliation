"""Reconciliation results retrieval route placeholders (Phase 3)."""

from fastapi import APIRouter, Query, status

from app.core.exceptions import NotImplementedPhaseError
from app.schemas.common import ApiResponse
from app.schemas.reconciliation import (
    MatchCategory,
    ReconciliationResultsPage,
    ReconciliationSummary,
)

router = APIRouter(prefix="/results", tags=["Results Retrieval"])


@router.get(
    "/{job_id}/summary",
    response_model=ApiResponse[ReconciliationSummary],
    status_code=status.HTTP_501_NOT_IMPLEMENTED,
    summary="Retrieve summary metrics for a reconciliation job (Phase 3)",
)
async def get_results_summary(job_id: str) -> ApiResponse[ReconciliationSummary]:
    """Placeholder for retrieving matched/discrepancy summary totals."""
    raise NotImplementedPhaseError(
        "Reconciliation summary retrieval is scheduled for Phase 3.",
        phase="Phase 3 - Mapping & Reconciliation Engine",
        details={"job_id": job_id},
    )


@router.get(
    "/{job_id}/items",
    response_model=ApiResponse[ReconciliationResultsPage],
    status_code=status.HTTP_501_NOT_IMPLEMENTED,
    summary="Retrieve paginated row-level reconciliation results (Phase 3)",
)
async def get_results_items(
    job_id: str,
    category: MatchCategory | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[ReconciliationResultsPage]:
    """Placeholder for querying row-level matched and mismatched transactions."""
    raise NotImplementedPhaseError(
        "Row-level reconciliation results retrieval is scheduled for Phase 3.",
        phase="Phase 3 - Mapping & Reconciliation Engine",
        details={
            "job_id": job_id,
            "category": category.value if category else None,
            "limit": limit,
            "offset": offset,
        },
    )
