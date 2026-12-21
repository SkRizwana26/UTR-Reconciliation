"""File upload security controls and safe ephemeral temporary storage.

Security principles enforced here:
- Strict file extension allowlist (.xlsx, .xls, .csv, .pdf).
- MIME type allowlist matching each extension category.
- Magic-byte file signature inspection to detect disguised executables/scripts.
- File size limit enforcement before persisting bytes.
- Path traversal protection and filename sanitization.
- Randomized UUID4 file identifiers (never use client filenames on disk).
- Ephemeral temp storage only; no permanent retention by default.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from typing import Iterator
from uuid import uuid4

from app.core.config import Settings
from app.core.exceptions import (
    FileValidationError,
    PayloadTooLargeError,
    SecurityError,
    UnsupportedFileTypeError,
)

# Allowed MIME types per extension
ALLOWED_MIME_BY_EXTENSION: dict[str, frozenset[str]] = {
    ".xlsx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/octet-stream",  # Some browsers/OS send generic binary
            "application/zip",
        }
    ),
    ".xls": frozenset(
        {
            "application/vnd.ms-excel",
            "application/msexcel",
            "application/x-msexcel",
            "application/octet-stream",
        }
    ),
    ".csv": frozenset(
        {
            "text/csv",
            "application/csv",
            "text/plain",
            "application/vnd.ms-excel",
            "application/octet-stream",
        }
    ),
    ".pdf": frozenset(
        {
            "application/pdf",
            "application/x-pdf",
            "application/octet-stream",
        }
    ),
    ".png": frozenset({"image/png", "application/octet-stream"}),
    ".jpg": frozenset({"image/jpeg", "image/jpg", "application/octet-stream"}),
    ".jpeg": frozenset({"image/jpeg", "image/jpg", "application/octet-stream"}),
    ".tif": frozenset({"image/tiff", "image/x-tiff", "application/octet-stream"}),
    ".tiff": frozenset({"image/tiff", "image/x-tiff", "application/octet-stream"}),
    ".txt": frozenset({"text/plain", "text/csv", "application/octet-stream"}),
}

# Known file signatures (magic bytes)
MAGIC_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".xlsx": (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
    ".xls": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
}

_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]")
_FILE_ID_RE = re.compile(r"^[0-9a-f]{32}$")


@dataclass(frozen=True)
class SecurityValidationReport:
    """Result of executing security checks against an uploaded file."""

    file_id: str
    sanitized_filename: str
    extension: str
    category: str
    mime_type: str
    size_bytes: int
    signature_verified: bool
    checks_passed: list[str]
    warnings: list[str]


def generate_file_id() -> str:
    """Generate a cryptographically random 32-char hexadecimal file identifier."""
    return uuid4().hex


def validate_file_id(file_id: str) -> str:
    """Ensure a file identifier is a safe lowercase UUID hex string."""
    normalized = file_id.strip().lower()
    if not _FILE_ID_RE.match(normalized):
        raise SecurityError("Invalid file identifier format.")
    return normalized


def sanitize_filename(filename: str) -> str:
    """Strip directory components and unsafe characters from a client filename."""
    if not filename or "\x00" in filename:
        raise FileValidationError("Filename is empty or contains null bytes.")

    # Reject explicit traversal markers even before taking basename
    if ".." in filename.replace("\\", "/").split("/"):
        raise SecurityError("Path traversal sequence detected in filename.")

    basename = Path(filename.replace("\\", "/")).name.strip()
    if not basename or basename in {".", ".."}:
        raise FileValidationError("Invalid filename.")

    cleaned = _SAFE_FILENAME_RE.sub("_", basename)
    # Limit length while preserving extension
    if len(cleaned) > 120:
        stem = Path(cleaned).stem[:100]
        suffix = Path(cleaned).suffix[:15]
        cleaned = f"{stem}{suffix}"
    return cleaned


def extract_extension(filename: str) -> str:
    """Extract normalized lowercase extension from a sanitized filename."""
    ext = Path(filename).suffix.lower()
    if not ext:
        raise UnsupportedFileTypeError(
            "File must include a supported extension (.xlsx, .xls, .csv, or .pdf)."
        )
    return ext


def classify_extension(extension: str, settings: Settings) -> str:
    """Return 'excel' or 'pdf' for allowlisted extensions, otherwise raise.

    Images and plain-text statements are supported in both upload slots and are
    classified as 'pdf' by default unless the caller specifies `expected_category`.
    """
    if extension in settings.excel_extension_set:
        return "excel"
    if extension in settings.pdf_extension_set:
        return "pdf"
    if extension in settings.image_extension_set or extension in settings.text_extension_set:
        return "pdf"
    allowed = ", ".join(sorted(settings.all_allowed_extensions))
    raise UnsupportedFileTypeError(
        f"Unsupported file extension '{extension}'. Allowed extensions: {allowed}.",
        details={"extension": extension, "allowed_extensions": sorted(settings.all_allowed_extensions)},
    )


def validate_mime_type(extension: str, mime_type: str | None) -> str:
    """Validate client-declared MIME type against the allowlist for this extension."""
    normalized = (mime_type or "application/octet-stream").split(";")[0].strip().lower()
    allowed = ALLOWED_MIME_BY_EXTENSION.get(extension, frozenset())
    if normalized not in allowed:
        raise UnsupportedFileTypeError(
            f"MIME type '{normalized}' is not permitted for '{extension}' files.",
            details={
                "mime_type": normalized,
                "extension": extension,
                "allowed_mime_types": sorted(allowed),
            },
        )
    return normalized


def validate_file_size(size_bytes: int, settings: Settings) -> None:
    """Verify the payload is non-empty and within configured upload limits."""
    if size_bytes <= 0:
        raise FileValidationError("Uploaded file is empty.", code="EMPTY_FILE")
    if size_bytes > settings.max_upload_size_bytes:
        raise PayloadTooLargeError(
            f"File size ({size_bytes} bytes) exceeds the maximum limit of "
            f"{settings.max_upload_size_mb} MB.",
            details={
                "size_bytes": size_bytes,
                "max_upload_size_bytes": settings.max_upload_size_bytes,
                "max_upload_size_mb": settings.max_upload_size_mb,
            },
        )


def verify_magic_bytes(extension: str, header: bytes) -> tuple[bool, list[str]]:
    """Inspect leading bytes to verify the content matches its declared type."""
    warnings: list[str] = []
    signatures = MAGIC_SIGNATURES.get(extension)
    if signatures:
        matched = any(header.startswith(sig) for sig in signatures)
        if not matched:
            raise FileValidationError(
                f"File signature does not match expected format for '{extension}'.",
                code="SIGNATURE_MISMATCH",
                details={"extension": extension},
            )
        return True, warnings

    # CSV / TXT are plain text; reject files containing null bytes (likely binary)
    if extension in {".csv", ".txt"}:
        if b"\x00" in header:
            raise FileValidationError(
                f"{extension.upper()} file appears to contain binary content.",
                code="BINARY_TEXT_REJECTED",
            )
        try:
            header.decode("utf-8-sig")
        except UnicodeDecodeError:
            warnings.append(f"{extension.upper()} header is not valid UTF-8; encoding detection will run during parsing.")
        return True, warnings

    return False, warnings


def run_security_checks(
    *,
    filename: str,
    mime_type: str | None,
    content_head: bytes,
    size_bytes: int,
    settings: Settings,
    expected_category: str | None = None,
) -> SecurityValidationReport:
    """Execute the full security validation pipeline for an uploaded file."""
    checks: list[str] = []

    sanitized = sanitize_filename(filename)
    checks.append("filename_sanitized")

    extension = extract_extension(sanitized)
    category = classify_extension(extension, settings)
    checks.append("extension_allowlist")

    # Both upload slots accept all supported formats (.xlsx, .xls, .csv, .pdf, images, .txt).
    if expected_category in {"excel", "pdf"}:
        category = expected_category

    normalized_mime = validate_mime_type(extension, mime_type)
    checks.append("mime_type_allowlist")

    validate_file_size(size_bytes, settings)
    checks.append("file_size_limit")

    signature_verified, warnings = verify_magic_bytes(extension, content_head)
    if signature_verified:
        checks.append("magic_byte_signature")

    if normalized_mime == "application/octet-stream":
        warnings.append("Client reported generic MIME type; verified via extension and file signature.")

    return SecurityValidationReport(
        file_id=generate_file_id(),
        sanitized_filename=sanitized,
        extension=extension,
        category=category,
        mime_type=normalized_mime,
        size_bytes=size_bytes,
        signature_verified=signature_verified,
        checks_passed=checks,
        warnings=warnings,
    )


def resolve_safe_temp_path(file_id: str, extension: str, settings: Settings) -> Path:
    """Construct a temp file path guaranteed to stay inside the configured temp directory."""
    safe_id = validate_file_id(file_id)
    if extension not in settings.all_allowed_extensions:
        raise UnsupportedFileTypeError(f"Unsupported extension '{extension}' for temporary storage.")

    base_dir = settings.resolved_temp_dir.resolve()
    candidate = (base_dir / f"{safe_id}{extension}").resolve()

    if base_dir not in candidate.parents:
        raise SecurityError("Resolved path escapes the temporary upload directory.")
    return candidate


@contextmanager
def ephemeral_temp_file(
    *,
    file_id: str,
    extension: str,
    data: bytes,
    settings: Settings,
) -> Iterator[Path]:
    """Write bytes to a randomized temp file and guarantee removal on exit."""
    target = resolve_safe_temp_path(file_id, extension, settings)
    try:
        target.write_bytes(data)
        yield target
    finally:
        if target.exists():
            try:
                target.unlink()
            except OSError:
                pass


def purge_expired_temp_files(settings: Settings) -> int:
    """Delete any leftover ephemeral files older than RETENTION_MINUTES."""
    base_dir = settings.resolved_temp_dir
    if not base_dir.exists():
        return 0

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.retention_minutes)
    removed = 0
    for entry in base_dir.iterdir():
        if not entry.is_file():
            continue
        modified = datetime.fromtimestamp(entry.stat().st_mtime, tz=timezone.utc)
        if modified < cutoff:
            try:
                entry.unlink()
                removed += 1
            except OSError:
                continue
    return removed
