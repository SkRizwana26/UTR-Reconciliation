"""Unified file upload and validation endpoints (/api/v1/files/*)."""

from fastapi import APIRouter, Depends, File, Form, UploadFile, status

from app.core.config import Settings, get_settings
from app.core.security import run_security_checks
from app.schemas.common import ApiResponse
from app.schemas.files import FileCategory, FileValidationResult, UploadResponse
from app.services.session_store import session_store
from app.services.system_service import read_upload_bounded

router = APIRouter(prefix="/files", tags=["Files"])


@router.post(
    "/upload",
    response_model=ApiResponse[UploadResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Upload an Excel, CSV, or PDF file into an isolated ephemeral session",
)
async def upload_file(
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    expected_category: FileCategory | None = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[UploadResponse]:
    """Validate and temporarily store an uploaded file inside a session-isolated folder."""
    payload = await read_upload_bounded(file, settings)
    report = run_security_checks(
        filename=file.filename or "",
        mime_type=file.content_type,
        content_head=payload[:16],
        size_bytes=len(payload),
        settings=settings,
        expected_category=expected_category.value if expected_category else None,
    )

    entry = session_store.save_uploaded_file(
        session_id=session_id,
        file_id=report.file_id,
        sanitized_filename=report.sanitized_filename,
        category=report.category,
        extension=report.extension,
        mime_type=report.mime_type,
        payload=payload,
        warnings=report.warnings,
        settings=settings,
    )

    return ApiResponse(
        success=True,
        message="File passed security validation and was stored ephemerally for processing.",
        data=UploadResponse(
            file_id=entry.file_id,
            session_id=entry.session_id,
            sanitized_filename=entry.sanitized_filename,
            category=FileCategory(entry.category),
            extension=entry.extension,
            mime_type=entry.mime_type,
            size_bytes=entry.size_bytes,
            stored_ephemerally=True,
            checks_passed=report.checks_passed,
            warnings=entry.warnings,
        ),
    )


@router.post(
    "/validate",
    response_model=ApiResponse[FileValidationResult],
    summary="Validate file security constraints without storing the file",
)
async def validate_file(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[FileValidationResult]:
    """Execute extension, MIME type, size limit, traversal, and magic-byte validation."""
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
        message="File passed security validation checks.",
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
