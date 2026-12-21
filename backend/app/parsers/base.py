"""Abstract parser interface for tabular and PDF financial documents."""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class BaseDocumentParser(ABC):
    """Contract implemented by Excel, CSV, digital PDF, and OCR PDF parsers."""

    @abstractmethod
    def detect_columns(self, file_path: Path, **options: Any) -> list[str]:
        """Return detected column headers from the source document."""

    @abstractmethod
    def extract_preview(self, file_path: Path, limit: int = 25, offset: int = 0, **options: Any) -> list[dict[str, Any]]:
        """Extract a bounded slice of rows for user verification and column mapping."""
