"""Internal domain structures for foundation modules (no mock persistence)."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class EphemeralFileRecord:
    """In-memory metadata record for an ephemerally validated/uploaded file."""

    file_id: str
    sanitized_filename: str
    category: str
    extension: str
    mime_type: str
    size_bytes: int
    temp_path: Path | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
