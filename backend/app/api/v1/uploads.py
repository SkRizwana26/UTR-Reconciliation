"""Category-specific file upload endpoints (/api/v1/uploads/*)."""

from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, FileValidationError, NotFoundError
from app.core.security import (
    classify_extension,
    extract_extension,
    run_security_checks,
    sanitize_filename,
)
from app.schemas.common import ApiResponse
from app.schemas.files import FileCategory, UploadResponse
from app.services.session_store import session_store
from app.services.system_service import read_upload_bounded
from app.services.vercel_blob import (
    allowed_content_types_for_extension,
    delete_blob,
    download_blob_bounded,
    generate_client_token_from_rw_token,
)

router = APIRouter(prefix="/uploads", tags=["File Uploads"])


class BlobCompleteRequest(BaseModel):
    """Payload submitted after a browser uploads directly to Vercel Blob."""

    blob_url: str = Field(..., min_length=1)
    filename: str = Field(..., min_length=1)
    content_type: str | None = Field(default=None)
    session_id: str | None = Field(default=None)
    expected_category: FileCategory | None = Field(default=None)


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


@router.post(
    "/blob-token",
    summary="Issue a short-lived Vercel Blob client upload token (max 50 MB)",
)
async def create_blob_upload_token(
    body: dict[str, Any],
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    """Handle @vercel/blob/client token requests securely using BLOB_READ_WRITE_TOKEN."""
    event_type = body.get("type")
    if event_type == "blob.upload-completed":
        return JSONResponse({"type": event_type, "response": "ok"})

    if event_type != "blob.generate-client-token":
        raise FileValidationError(
            "Unsupported Vercel Blob upload event type.",
            code="INVALID_BLOB_EVENT",
        )

    if not settings.blob_uploads_enabled:
        raise AppError(
            "Vercel Blob direct uploads are not configured. Set BLOB_READ_WRITE_TOKEN in Vercel environment variables.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="BLOB_NOT_CONFIGURED",
        )

    payload = body.get("payload") or {}
    raw_pathname = str(payload.get("pathname") or "").strip()
    if not raw_pathname:
        raise FileValidationError("Blob upload pathname is required.", code="MISSING_PATHNAME")

    filename_only = raw_pathname.rsplit("/", 1)[-1]
    sanitized = sanitize_filename(filename_only)
    extension = extract_extension(sanitized)
    classify_extension(extension, settings)

    safe_pathname = f"utr-uploads/{sanitized}"
    allowed_types = allowed_content_types_for_extension(extension)
    client_token = generate_client_token_from_rw_token(
        read_write_token=settings.blob_read_write_token,
        pathname=safe_pathname,
        maximum_size_in_bytes=settings.max_upload_size_bytes,
        allowed_content_types=allowed_types,
        add_random_suffix=True,
    )
    return JSONResponse({"type": event_type, "clientToken": client_token})


@router.post(
    "/blob-complete",
    response_model=ApiResponse[UploadResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Validate, ingest, and clean up a file uploaded via Vercel Blob",
)
async def complete_blob_upload(
    req: BlobCompleteRequest,
    settings: Settings = Depends(get_settings),
) -> ApiResponse[UploadResponse]:
    """Download a Vercel Blob object bounded to MAX_UPLOAD_SIZE_MB, run full security checks, and delete the temporary blob."""
    try:
        payload = await download_blob_bounded(req.blob_url, settings)
        report = run_security_checks(
            filename=req.filename,
            mime_type=req.content_type,
            content_head=payload[:16],
            size_bytes=len(payload),
            settings=settings,
            expected_category=req.expected_category.value if req.expected_category else None,
        )
        entry = session_store.save_uploaded_file(
            session_id=req.session_id,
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
            message="File uploaded via Vercel Blob, validated, and stored ephemerally.",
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
    finally:
        await delete_blob(req.blob_url, settings)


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
