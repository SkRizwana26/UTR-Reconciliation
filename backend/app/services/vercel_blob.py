"""Vercel Blob direct-upload helpers compatible with @vercel/blob/client.

Implements the exact client-token signing protocol used by
``generateClientTokenFromReadWriteToken`` in ``@vercel/blob/client`` using
only Python standard library primitives, plus SSRF-safe bounded downloads and
best-effort temporary blob cleanup.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from urllib.parse import urlparse

import httpx

from app.core.config import Settings
from app.core.exceptions import FileValidationError, PayloadTooLargeError
from app.core.logging import get_logger
from app.core.security import ALLOWED_MIME_BY_EXTENSION

logger = get_logger(__name__)

_BLOB_API_BASE = "https://blob.vercel-storage.com"
_ALLOWED_BLOB_HOST_SUFFIXES = (".blob.vercel-storage.com",)


def parse_store_id_from_rw_token(token: str) -> str:
    """Extract the Vercel Blob store ID from a ``vercel_blob_rw_<storeId>_...`` token."""
    parts = (token or "").split("_")
    return parts[3] if len(parts) > 3 else ""


def is_valid_rw_token(token: str) -> bool:
    """Return True if token looks like a valid Vercel Blob read/write token."""
    stripped = (token or "").strip()
    return stripped.startswith("vercel_blob_rw_") and bool(parse_store_id_from_rw_token(stripped))


def allowed_content_types_for_extension(extension: str) -> list[str]:
    """Return sorted allowed MIME types for a given lowercase file extension."""
    allowed = ALLOWED_MIME_BY_EXTENSION.get(extension.lower())
    return sorted(allowed) if allowed else ["application/octet-stream"]


def generate_client_token_from_rw_token(
    *,
    read_write_token: str,
    pathname: str,
    maximum_size_in_bytes: int,
    allowed_content_types: list[str] | None = None,
    valid_until_ms: int | None = None,
    add_random_suffix: bool = True,
) -> str:
    """Generate a short-lived ``vercel_blob_client_`` token matching ``@vercel/blob/client``."""
    rw_token = (read_write_token or "").strip()
    store_id = parse_store_id_from_rw_token(rw_token)
    if not store_id:
        raise ValueError("Invalid BLOB_READ_WRITE_TOKEN format.")

    if valid_until_ms is None:
        valid_until_ms = int((time.time() + 120) * 1000)

    payload_dict: dict[str, object] = {
        "pathname": pathname,
        "maximumSizeInBytes": maximum_size_in_bytes,
        "addRandomSuffix": add_random_suffix,
        "validUntil": valid_until_ms,
    }
    if allowed_content_types:
        payload_dict["allowedContentTypes"] = allowed_content_types

    payload_json = json.dumps(payload_dict, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.b64encode(payload_json).decode("ascii")
    secured_key = hmac.new(
        rw_token.encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    outer_b64 = base64.b64encode(f"{secured_key}.{payload_b64}".encode("utf-8")).decode("ascii")
    return f"vercel_blob_client_{store_id}_{outer_b64}"


def is_allowed_blob_url(url: str) -> bool:
    """Verify URL is HTTPS and hosted strictly on Vercel Blob storage (SSRF guard)."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return any(host.endswith(suffix) for suffix in _ALLOWED_BLOB_HOST_SUFFIXES)


async def download_blob_bounded(blob_url: str, settings: Settings) -> bytes:
    """Stream a Vercel Blob object into memory without exceeding MAX_UPLOAD_SIZE_MB."""
    if not is_allowed_blob_url(blob_url):
        raise FileValidationError(
            "Invalid blob URL host. Only HTTPS Vercel Blob URLs are accepted.",
            code="INVALID_BLOB_URL",
        )

    max_bytes = settings.max_upload_size_bytes
    buffer = bytearray()
    total = 0

    headers: dict[str, str] = {}
    token = settings.blob_read_write_token.strip()
    if token and ".private.blob.vercel-storage.com" in blob_url.lower():
        headers["Authorization"] = f"Bearer {token}"

    timeout = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        async with client.stream("GET", blob_url, headers=headers) as response:
            if response.status_code != 200:
                raise FileValidationError(
                    f"Unable to retrieve uploaded file from Vercel Blob (HTTP {response.status_code}).",
                    code="BLOB_FETCH_FAILED",
                )
            content_length = response.headers.get("content-length")
            if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                raise PayloadTooLargeError(
                    f"File exceeds the maximum allowed upload size of {settings.max_upload_size_mb} MB.",
                    details={
                        "size_bytes": int(content_length),
                        "max_upload_size_bytes": max_bytes,
                        "max_upload_size_mb": settings.max_upload_size_mb,
                    },
                )
            async for chunk in response.aiter_bytes(chunk_size=1024 * 1024):
                if not chunk:
                    continue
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


async def delete_blob(blob_url: str, settings: Settings) -> bool:
    """Best-effort delete of a temporary Vercel Blob object after ingestion."""
    token = settings.blob_read_write_token.strip()
    if not token or not is_allowed_blob_url(blob_url):
        return False
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{_BLOB_API_BASE}/delete",
                headers={
                    "Authorization": f"Bearer {token}",
                    "x-api-version": "7",
                },
                json={"urls": [blob_url]},
            )
            return resp.status_code == 200
    except httpx.HTTPError as exc:
        logger.warning("Best-effort Vercel Blob cleanup failed: %s", exc.__class__.__name__)
        return False
