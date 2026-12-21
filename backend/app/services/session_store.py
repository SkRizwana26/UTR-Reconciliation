"""Thread-safe ephemeral session store with isolated temp directories and TTL cleanup.

Security guarantees:
- Each session owns an isolated subdirectory under ``Settings.resolved_temp_dir``.
- Files are named strictly ``<uuid4_hex><ext>`` — never client-supplied names.
- Expired sessions and leftover temporary directories are purged automatically.
- No filesystem paths are ever serialized to API clients.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import threading
from typing import Any
from uuid import uuid4

from app.core.config import Settings
from app.core.exceptions import NotFoundError, SecurityError, UnsupportedFileTypeError
from app.core.logging import get_logger
from app.core.security import validate_file_id

logger = get_logger(__name__)


@dataclass
class StoredFileEntry:
    """Metadata and private server-side temp path for an uploaded file."""

    file_id: str
    session_id: str
    sanitized_filename: str
    category: str  # "excel" | "pdf"
    extension: str
    mime_type: str
    size_bytes: int
    temp_path: Path
    warnings: list[str] = field(default_factory=list)
    uploaded_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ReconciliationSession:
    """Ephemeral state for a single reconciliation session."""

    session_id: str
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    status: str = "created"  # created | files_uploaded | completed | deleted
    session_dir: Path | None = None
    files: dict[str, StoredFileEntry] = field(default_factory=dict)
    job_name: str | None = None
    excel_filename: str | None = None
    pdf_filename: str | None = None
    mapping_summary: dict[str, Any] | None = None
    result: Any | None = None  # ReconciliationEngineResult when completed


class EphemeralSessionStore:
    """In-memory session registry backed by isolated, self-cleaning temp folders."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, ReconciliationSession] = {}
        self._file_index: dict[str, str] = {}  # file_id -> session_id

    @staticmethod
    def _validate_session_id(session_id: str) -> str:
        return validate_file_id(session_id)

    @staticmethod
    def _new_session_id() -> str:
        return uuid4().hex

    def _ensure_session_dir(self, session_id: str, settings: Settings) -> Path:
        base = settings.resolved_temp_dir.resolve()
        candidate = (base / session_id).resolve()
        if base not in candidate.parents:
            raise SecurityError("Resolved session path escapes temp root directory.")
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate

    def _remove_dir_quietly(self, directory: Path | None) -> None:
        if directory and directory.exists():
            try:
                shutil.rmtree(directory, ignore_errors=True)
            except OSError:
                logger.warning("Failed to remove temporary session directory.")

    def purge_expired(self, settings: Settings) -> int:
        """Delete expired sessions and wipe their temp directories."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=settings.retention_minutes)
        removed_count = 0
        with self._lock:
            expired_ids = [
                sid for sid, sess in self._sessions.items() if sess.updated_at < cutoff
            ]
            for sid in expired_ids:
                sess = self._sessions.pop(sid, None)
                if not sess:
                    continue
                for fid in list(sess.files.keys()):
                    self._file_index.pop(fid, None)
                self._remove_dir_quietly(sess.session_dir)
                removed_count += 1
        return removed_count

    def get_or_create_session(
        self,
        settings: Settings,
        session_id: str | None = None,
    ) -> ReconciliationSession:
        """Return an existing session or initialize a new isolated session."""
        self.purge_expired(settings)
        with self._lock:
            if session_id:
                safe_sid = self._validate_session_id(session_id)
                existing = self._sessions.get(safe_sid)
                if existing is not None:
                    existing.updated_at = datetime.now(timezone.utc)
                    return existing
                sess_dir = self._ensure_session_dir(safe_sid, settings)
                sess = ReconciliationSession(session_id=safe_sid, session_dir=sess_dir)
                self._sessions[safe_sid] = sess
                return sess

            new_sid = self._new_session_id()
            sess_dir = self._ensure_session_dir(new_sid, settings)
            sess = ReconciliationSession(session_id=new_sid, session_dir=sess_dir)
            self._sessions[new_sid] = sess
            return sess

    def get_session(self, session_id: str, settings: Settings) -> ReconciliationSession:
        """Fetch an active session or raise NotFoundError."""
        self.purge_expired(settings)
        safe_sid = self._validate_session_id(session_id)
        with self._lock:
            sess = self._sessions.get(safe_sid)
            if sess is None:
                raise NotFoundError(
                    "Reconciliation session not found or has expired.",
                    details={"session_id": safe_sid},
                )
            return sess

    def save_uploaded_file(
        self,
        *,
        session_id: str | None,
        file_id: str,
        sanitized_filename: str,
        category: str,
        extension: str,
        mime_type: str,
        payload: bytes,
        warnings: list[str],
        settings: Settings,
    ) -> StoredFileEntry:
        """Persist bytes safely into an isolated session temp folder."""
        safe_fid = validate_file_id(file_id)
        if extension not in settings.all_allowed_extensions:
            raise UnsupportedFileTypeError(f"Unsupported extension '{extension}'.")

        with self._lock:
            sess = self.get_or_create_session(settings, session_id=session_id)
            sess_dir = sess.session_dir or self._ensure_session_dir(sess.session_id, settings)
            sess.session_dir = sess_dir

            target = (sess_dir / f"{safe_fid}{extension}").resolve()
            if sess_dir.resolve() not in target.parents:
                raise SecurityError("Resolved upload path escapes isolated session directory.")

            target.write_bytes(payload)
            entry = StoredFileEntry(
                file_id=safe_fid,
                session_id=sess.session_id,
                sanitized_filename=sanitized_filename,
                category=category,
                extension=extension,
                mime_type=mime_type,
                size_bytes=len(payload),
                temp_path=target,
                warnings=list(warnings),
            )
            sess.files[safe_fid] = entry
            self._file_index[safe_fid] = sess.session_id
            sess.updated_at = datetime.now(timezone.utc)
            if sess.status == "created":
                sess.status = "files_uploaded"
            return entry

    def get_file(self, file_id: str, settings: Settings) -> StoredFileEntry:
        """Look up a stored file by its randomized file_id."""
        self.purge_expired(settings)
        safe_fid = validate_file_id(file_id)
        with self._lock:
            sid = self._file_index.get(safe_fid)
            if not sid or sid not in self._sessions:
                raise NotFoundError(
                    "Uploaded file not found or session has expired.",
                    details={"file_id": safe_fid},
                )
            entry = self._sessions[sid].files.get(safe_fid)
            if entry is None or not entry.temp_path.exists():
                raise NotFoundError(
                    "Temporary file is no longer available. Please re-upload the file.",
                    details={"file_id": safe_fid},
                )
            return entry

    def delete_file(self, file_id: str, settings: Settings) -> bool:
        """Remove a single uploaded file from its session and unlink its temp file."""
        safe_fid = validate_file_id(file_id)
        with self._lock:
            sid = self._file_index.pop(safe_fid, None)
            if not sid:
                return False
            sess = self._sessions.get(sid)
            if not sess:
                return False
            entry = sess.files.pop(safe_fid, None)
            if entry and entry.temp_path.exists():
                try:
                    entry.temp_path.unlink()
                except OSError:
                    pass
            sess.updated_at = datetime.now(timezone.utc)
            return entry is not None

    def cleanup_session_files(self, session_id: str, settings: Settings) -> int:
        """Remove temporary uploaded source files while keeping completed result metadata."""
        safe_sid = self._validate_session_id(session_id)
        removed = 0
        with self._lock:
            sess = self._sessions.get(safe_sid)
            if not sess:
                return 0
            for fid, entry in list(sess.files.items()):
                if entry.temp_path.exists():
                    try:
                        entry.temp_path.unlink()
                        removed += 1
                    except OSError:
                        pass
                self._file_index.pop(fid, None)
            sess.files.clear()
            self._remove_dir_quietly(sess.session_dir)
            sess.session_dir = None
            sess.updated_at = datetime.now(timezone.utc)
        return removed

    def delete_session(self, session_id: str, settings: Settings) -> bool:
        """Delete the entire session, its in-memory results, and all temporary files."""
        safe_sid = self._validate_session_id(session_id)
        with self._lock:
            sess = self._sessions.pop(safe_sid, None)
            if sess is None:
                return False
            for fid in list(sess.files.keys()):
                self._file_index.pop(fid, None)
            self._remove_dir_quietly(sess.session_dir)
            return True

    def list_sessions(self, settings: Settings) -> list[ReconciliationSession]:
        """Return active sessions ordered by most recently updated."""
        self.purge_expired(settings)
        with self._lock:
            return sorted(
                self._sessions.values(),
                key=lambda s: s.updated_at,
                reverse=True,
            )

    def clear_all(self) -> None:
        """Clear all sessions and remove temp folders (used on shutdown and tests)."""
        with self._lock:
            for sess in self._sessions.values():
                self._remove_dir_quietly(sess.session_dir)
            self._sessions.clear()
            self._file_index.clear()


session_store = EphemeralSessionStore()
