"""Shared service utilities for reading uploads safely within size limits."""

import importlib.metadata

from fastapi import UploadFile

from app.core.config import Settings
from app.core.exceptions import PayloadTooLargeError
from app.schemas.common import DependencyStatus

TRACKED_PACKAGES: tuple[str, ...] = (
    "fastapi",
    "pydantic",
    "pandas",
    "openpyxl",
    "xlrd",
    "PyMuPDF",
    "pdfplumber",
    "pytesseract",
    "rapidocr",
    "onnxruntime",
)


async def read_upload_bounded(upload: UploadFile, settings: Settings) -> bytes:
    """Stream an uploaded file in 1 MiB chunks without exceeding MAX_UPLOAD_SIZE_MB."""
    max_bytes = settings.max_upload_size_bytes
    chunk_size = 1024 * 1024  # 1 MiB
    buffer = bytearray()
    total = 0

    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise PayloadTooLargeError(
                f"File exceeds the maximum allowed upload size of {settings.max_upload_size_mb} MB.",
                details={
                    "size_bytes": total,
                    "max_upload_size_bytes": max_bytes,
                    "max_upload_size_mb": settings.max_upload_size_mb,
                },
            )
        buffer.extend(chunk)

    return bytes(buffer)


def inspect_python_dependencies() -> list[DependencyStatus]:
    """Report actual installed versions of key backend libraries."""
    statuses: list[DependencyStatus] = []
    for pkg in TRACKED_PACKAGES:
        try:
            version = importlib.metadata.version(pkg)
            statuses.append(DependencyStatus(name=pkg, available=True, version=version))
        except importlib.metadata.PackageNotFoundError:
            statuses.append(
                DependencyStatus(
                    name=pkg,
                    available=False,
                    version=None,
                    note="Not installed in the active Python environment.",
                )
            )
    return statuses
