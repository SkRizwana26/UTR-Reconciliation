"""Centralized environment-based configuration for the UTR Reconciliation API."""

from functools import lru_cache
import os
from pathlib import Path
import tempfile
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"

# Allow backend/.env to populate DATABASE_URL even if an empty placeholder exists in the shell
if os.environ.get("DATABASE_URL") == "" and _BACKEND_ENV_PATH.exists():
    os.environ.pop("DATABASE_URL", None)

# Load backend/.env securely before Settings reads environment variables
load_dotenv(_BACKEND_ENV_PATH, override=False)


class Settings(BaseSettings):
    """Application settings loaded from environment variables and optional .env files."""

    model_config = SettingsConfigDict(
        env_file=(_BACKEND_ENV_PATH, ".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application metadata
    app_name: str = Field(default="UTR Reconciliation API")
    app_version: str = Field(default="0.1.0")
    app_env: Literal["development", "staging", "production", "test"] = Field(
        default="development"
    )
    debug: bool = Field(default=False)
    log_level: str = Field(default="INFO")

    # API server
    api_v1_prefix: str = Field(default="/api/v1")
    host: str = Field(default="127.0.0.1")
    port: int = Field(default=8000, ge=1, le=65535)

    # CORS (comma-separated string in env)
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173"
    )

    # Security & upload limits
    max_upload_size_mb: int = Field(
        default=50,
        ge=1,
        le=200,
    )
    allowed_excel_extensions: str = Field(default=".xlsx,.xls,.csv")
    allowed_pdf_extensions: str = Field(default=".pdf")
    allowed_image_extensions: str = Field(default=".png,.jpg,.jpeg,.tif,.tiff")
    allowed_text_extensions: str = Field(default=".txt")
    temp_upload_dir: str = Field(default="")
    retention_minutes: int = Field(default=30, ge=1, le=1440)
    enable_persistent_storage: bool = Field(default=False)
    rate_limit_requests_per_minute: int = Field(default=120, ge=10, le=10000)

    # Neon Serverless PostgreSQL (permanent mismatched_utrs + optional ephemeral TTL state)
    database_url: str = Field(default="")
    force_neon_ephemeral: bool = Field(default=False)

    # Vercel Blob direct uploads (server-only token; never exposed to frontend)
    blob_read_write_token: str = Field(default="")

    # OCR settings (external Tesseract binary)
    tesseract_cmd: str = Field(default="")
    ocr_language: str = Field(default="eng")
    ocr_dpi: int = Field(default=300, ge=150, le=600)

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        normalized = value.upper().strip()
        if normalized not in allowed:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(allowed)}")
        return normalized

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def excel_extension_set(self) -> frozenset[str]:
        return frozenset(
            ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}"
            for ext in self.allowed_excel_extensions.split(",")
            if ext.strip()
        )

    @property
    def pdf_extension_set(self) -> frozenset[str]:
        return frozenset(
            ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}"
            for ext in self.allowed_pdf_extensions.split(",")
            if ext.strip()
        )

    @property
    def image_extension_set(self) -> frozenset[str]:
        return frozenset(
            ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}"
            for ext in self.allowed_image_extensions.split(",")
            if ext.strip()
        )

    @property
    def text_extension_set(self) -> frozenset[str]:
        return frozenset(
            ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}"
            for ext in self.allowed_text_extensions.split(",")
            if ext.strip()
        )

    @property
    def all_allowed_extensions(self) -> frozenset[str]:
        return (
            self.excel_extension_set
            | self.pdf_extension_set
            | self.image_extension_set
            | self.text_extension_set
        )

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def blob_uploads_enabled(self) -> bool:
        token = (self.blob_read_write_token or "").strip()
        parts = token.split("_")
        return token.startswith("vercel_blob_rw_") and len(parts) > 3 and bool(parts[3])

    @property
    def resolved_temp_dir(self) -> Path:
        """Return a dedicated, resolved temp directory for ephemeral file handling."""
        if self.temp_upload_dir.strip():
            target = Path(self.temp_upload_dir).expanduser().resolve()
        else:
            target = Path(tempfile.gettempdir()).resolve() / "utr_reconciliation_ephemeral"
        target.mkdir(parents=True, exist_ok=True)
        return target


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
