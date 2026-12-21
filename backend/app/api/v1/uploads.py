"""Category-specific file upload endpoints (/api/v1/uploads/*)."""

from fastapi import APIRouter, Depends, File, Form, UploadFile, status

from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError
from app.core.security import run_security_checks
from app.schemas.common import ApiResponse
from app.schemas.files import FileCategory, UploadResponse
from app.services.session_store import session_store
from app.services.system_service import read_upload_bounded

router = APIRouter(prefix="/uploads", tags=["File Uploads"])


async def _handle_category_upload(
    *,
    file: UploadFile,
    category: str,
    session_id: str | None,
    settings: Settings,
) -> ApiResponse[UploadResponse]:
    payload = await read_upload_bounded(file, settings)
    report = run_security_checks(
        filename=file.filename or "",
        mime_type=file.content_type,
        content_head=payload[:16],
        size_bytes=len(payload),
        settings=settings,
        expected_category=category,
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
        message=f"{category.upper()} file validated and stored in isolated session.",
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
    "/excel",
    response_model=ApiResponse[UploadResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Upload Excel/CSV ledger file into an ephemeral session",
)
async def upload_excel_file(
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[UploadResponse]:
    """Validate and ephemerally store an Excel or CSV ledger."""
    return await _handle_category_upload(
        file=file,
        category="excel",
        session_id=session_id,
        settings=settings,
    )


@router.post(
    "/pdf",
    response_model=ApiResponse[UploadResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Upload Bank PDF statement into an ephemeral session",
)
async def upload_pdf_file(
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> ApiResponse[UploadResponse]:
    """Validate and ephemerally store a Bank PDF statement."""
    return await _handle_category_upload(
        file=file,
        category="pdf",
        session_id=session_id,
        settings=settings,
    )


@router.delete(
    "/{file_id}",
    response_model=ApiResponse[dict],
    summary="Delete an ephemerally stored upload immediately",
)
async def delete_uploaded_file(
    file_id: str,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[dict]:
    """Remove a single uploaded file and delete its temporary file from disk."""
    removed = session_store.delete_file(file_id, settings)
    if not removed:
        raise NotFoundError("Uploaded file not found or already deleted.")
    return ApiResponse(
        success=True,
        message="Temporary uploaded file deleted.",
        data={"file_id": file_id, "deleted": True},
    )
