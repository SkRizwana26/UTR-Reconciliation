"""Shared API response envelope and system schemas."""

from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

from app.core.logging import request_id_ctx

T = TypeVar("T")


class ResponseMeta(BaseModel):
    """Standard metadata attached to every API response."""

    request_id: str = Field(default_factory=lambda: request_id_ctx.get())
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    api_version: str = Field(default="v1")


class ApiError(BaseModel):
    """Standard error payload structure."""

    code: str
    message: str
    details: Any | None = None


class ApiResponse(BaseModel, Generic[T]):
    """Consistent response envelope for all API endpoints."""

    success: bool = True
    data: T | None = None
    message: str = "OK"
    error: ApiError | None = None
    meta: ResponseMeta = Field(default_factory=ResponseMeta)


class DependencyStatus(BaseModel):
    """Real-time availability status for a backend dependency."""

    name: str
    available: bool
    version: str | None = None
    note: str | None = None


class HealthData(BaseModel):
    """Payload returned by the health-check endpoint."""

    status: str = Field(description="Overall service health: healthy or degraded")
    service: str
    version: str
    environment: str
    persistent_storage_enabled: bool
    max_upload_size_mb: int
    tesseract_ocr: DependencyStatus
    dependencies: list[DependencyStatus] = Field(default_factory=list)


class ModuleReadiness(BaseModel):
    """Implementation status of an application subsystem."""

    module: str
    phase: str
    status: str
    description: str


class CapabilitiesData(BaseModel):
    """Overview of active foundation features and planned phases."""

    allowed_excel_extensions: list[str]
    allowed_pdf_extensions: list[str]
    max_upload_size_mb: int
    retention_minutes: int
    persistent_storage_enabled: bool
    blob_uploads_enabled: bool = False
    modules: list[ModuleReadiness]
