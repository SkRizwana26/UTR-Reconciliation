"""Column mapping route placeholders (Phase 3)."""

from fastapi import APIRouter, status

from app.core.exceptions import NotImplementedPhaseError
from app.core.security import validate_file_id
from app.schemas.common import ApiResponse
from app.schemas.mapping import ColumnMappingRequest, ColumnMappingResponse

router = APIRouter(prefix="/mapping", tags=["Column Mapping"])


@router.post(
    "",
    response_model=ApiResponse[ColumnMappingResponse],
    status_code=status.HTTP_501_NOT_IMPLEMENTED,
    summary="Save UTR and Amount column mapping configuration (Phase 3)",
)
async def create_column_mapping(
    request: ColumnMappingRequest,
) -> ApiResponse[ColumnMappingResponse]:
    """Validate mapping schema and file IDs. Persistence is scheduled for Phase 3."""
    validate_file_id(request.excel_file_id)
    validate_file_id(request.pdf_file_id)
    raise NotImplementedPhaseError(
        "Column mapping configuration persistence is scheduled for Phase 3.",
        phase="Phase 3 - Mapping & Reconciliation Engine",
    )


@router.get(
    "/{session_id}",
    response_model=ApiResponse[ColumnMappingResponse],
    status_code=status.HTTP_501_NOT_IMPLEMENTED,
    summary="Retrieve saved column mapping for a session (Phase 3)",
)
async def get_column_mapping(session_id: str) -> ApiResponse[ColumnMappingResponse]:
    """Placeholder for fetching a saved mapping configuration."""
    raise NotImplementedPhaseError(
        "Column mapping retrieval is scheduled for Phase 3.",
        phase="Phase 3 - Mapping & Reconciliation Engine",
        details={"session_id": session_id},
    )
