"""File validation endpoints running real security checks."""

from fastapi import APIRouter, Depends, File, UploadFile, status

from app.core.config import Settings, get_settings
from app.core.exceptions import NotImplementedPhaseError
from app.core.security import run_security_checks, validate_file_id
from app.schemas.common import ApiResponse
from app.schemas.files import FileCategory, FileValidationResult
from app.services.system_service import read_upload_bounded

router = APIRouter(prefix="/validation", tags=["File Validation"])


@router.post(
    "/file",
    response_model=ApiResponse[FileValidationResult],
    summary="Run security validation checks on an Excel, CSV, or PDF file",
)
async def validate_uploaded_file(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[FileValidationResult]:
    """Execute extension, MIME type, file size, path traversal, and magic-byte checks without storing the file."""
    payload = await read_upload_bounded(file, settings)
    report = run_security_checks(
        filename=file.filename or "",
        mime_type=file.content_type,
        content_head=payload[:16],
        size_bytes=len(payload),
        settings=settings,
    )

    return ApiResponse(
        success=True,
        message="File passed foundation security validation checks.",
        data=FileValidationResult(
            valid=True,
            file_id=report.file_id,
            sanitized_filename=report.sanitized_filename,
            category=FileCategory(report.category),
            extension=report.extension,
            mime_type=report.mime_type,
            size_bytes=report.size_bytes,
            signature_verified=report.signature_verified,
            checks_passed=report.checks_passed,
            warnings=report.warnings,
        ),
    )


@router.post(
    "/{file_id}",
    response_model=ApiResponse[FileValidationResult],
    status_code=status.HTTP_501_NOT_IMPLEMENTED,
    summary="Run deep structural validation on a stored file (Phase 2)",
)
async def validate_stored_file(file_id: str) -> ApiResponse[FileValidationResult]:
    """Placeholder for post-upload structural validation of Excel sheets and PDF pages."""
    safe_id = validate_file_id(file_id)
    raise NotImplementedPhaseError(
        "Structural validation of stored files is scheduled for Phase 2.",
        phase="Phase 2 - File Ingestion & Parsing Engine",
        details={"file_id": safe_id},
    )
