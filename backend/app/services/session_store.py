"""Thread-safe ephemeral session store with isolated temp directories and TTL cleanup.

Supports two storage modes transparently:
- **Serverless / Multi-instance mode** (when ``DATABASE_URL`` is configured outside
  ``pytest``): persists active ephemeral sessions and temporary file payloads in Neon
  TTL tables (``ephemeral_sessions``, ``ephemeral_files``) with strict
  ``RETENTION_MINUTES`` expiration and immediate deletion on cleanup, materializing
  files into ``Settings.resolved_temp_dir`` on demand for document parsers.
- **Local / Test mode** (in-memory registry + isolated temp folders): used in unit
  tests and offline local development when ``DATABASE_URL`` is empty.

Security guarantees:
- Files are named strictly ``<uuid4_hex><ext>`` — never client-supplied names.
- Expired sessions and leftover temporary directories are purged automatically.
- No filesystem paths are ever serialized to API clients.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import threading
import time
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import NotFoundError, SecurityError, UnsupportedFileTypeError
from app.core.logging import get_logger
from app.core.security import validate_file_id
from app.db.neon import (
    EphemeralFileRow,
    EphemeralReportRow,
    EphemeralSessionRow,
    ensure_ephemeral_schema,
    get_engine,
)
from app.services.engine_serialization import (
    deserialize_engine_result,
    serialize_engine_result,
)

logger = get_logger(__name__)

_PURGE_INTERVAL_SECONDS = 60.0


def should_use_neon_ephemeral(settings: Settings) -> bool:
    """Return True when ephemeral session/report state should be backed by Neon TTL tables."""
    if getattr(settings, "force_neon_ephemeral", False):
        return bool((settings.database_url or "").strip())
    if settings.app_env == "test" or "PYTEST_CURRENT_TEST" in os.environ:
        return False
    return bool((settings.database_url or "").strip())


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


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
    uploaded_at: datetime = field(default_factory=_utc_now)


@dataclass
class ReconciliationSession:
    """Ephemeral state for a single reconciliation session."""

    session_id: str
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)
    status: str = "created"  # created | files_uploaded | completed | deleted
    session_dir: Path | None = None
    files: dict[str, StoredFileEntry] = field(default_factory=dict)
    job_name: str | None = None
    excel_filename: str | None = None
    pdf_filename: str | None = None
    mapping_summary: dict[str, Any] | None = None
    result: Any | None = None  # ReconciliationEngineResult when completed


class EphemeralSessionStore:
    """Session registry backed by Neon TTL tables on serverless or in-memory locally."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, ReconciliationSession] = {}
        self._file_index: dict[str, str] = {}  # file_id -> session_id
        self._last_db_purge: float = 0.0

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

    def _safe_file_path(self, session_id: str, file_id: str, extension: str, settings: Settings) -> Path:
        sess_dir = self._ensure_session_dir(session_id, settings)
        target = (sess_dir / f"{file_id}{extension}").resolve()
        if sess_dir.resolve() not in target.parents:
            raise SecurityError("Resolved upload path escapes isolated session directory.")
        return target

    def _remove_dir_quietly(self, directory: Path | None) -> None:
        if directory and directory.exists():
            try:
                shutil.rmtree(directory, ignore_errors=True)
            except OSError:
                logger.warning("Failed to remove temporary session directory.")

    def _db_engine(self, settings: Settings):
        engine = get_engine(settings.database_url)
        ensure_ephemeral_schema(engine)
        return engine

    def _expiry_for(self, settings: Settings, now: datetime | None = None) -> datetime:
        base = now or _utc_now()
        return base + timedelta(minutes=settings.retention_minutes)

    def _purge_db_if_due(self, settings: Settings, *, force: bool = False) -> None:
        now_mono = time.monotonic()
        if not force and (now_mono - self._last_db_purge) < _PURGE_INTERVAL_SECONDS:
            return
        self._last_db_purge = now_mono
        try:
            engine = self._db_engine(settings)
            cutoff = _utc_now()
            with Session(engine) as db:
                db.execute(delete(EphemeralFileRow).where(EphemeralFileRow.expires_at < cutoff))
                db.execute(delete(EphemeralSessionRow).where(EphemeralSessionRow.expires_at < cutoff))
                db.execute(delete(EphemeralReportRow).where(EphemeralReportRow.expires_at < cutoff))
                db.commit()
        except SQLAlchemyError as exc:
            logger.warning("Ephemeral DB purge skipped: %s", exc.__class__.__name__)

    def _row_to_session(
        self,
        row: EphemeralSessionRow,
        file_rows: list[tuple[str, str, str, str, str, int, str, datetime]],
        settings: Settings,
    ) -> ReconciliationSession:
        files: dict[str, StoredFileEntry] = {}
        for fid, sid, fname, cat, ext, mime, size_b, warns_json, up_at in file_rows:
            temp_path = (settings.resolved_temp_dir.resolve() / sid / f"{fid}{ext}").resolve()
            files[fid] = StoredFileEntry(
                file_id=fid,
                session_id=sid,
                sanitized_filename=fname,
                category=cat,
                extension=ext,
                mime_type=mime,
                size_bytes=size_b,
                temp_path=temp_path,
                warnings=json.loads(warns_json or "[]"),
                uploaded_at=_ensure_aware(up_at),
            )
        mapping = json.loads(row.mapping_summary_json) if row.mapping_summary_json else None
        result = deserialize_engine_result(row.result_json) if row.result_json else None
        return ReconciliationSession(
            session_id=row.session_id,
            created_at=_ensure_aware(row.created_at),
            updated_at=_ensure_aware(row.updated_at),
            status=row.status,
            session_dir=None,
            files=files,
            job_name=row.job_name,
            excel_filename=row.excel_filename,
            pdf_filename=row.pdf_filename,
            mapping_summary=mapping,
            result=result,
        )

    def purge_expired(self, settings: Settings) -> int:
        """Delete expired sessions and wipe their temp directories."""
        if should_use_neon_ephemeral(settings):
            self._purge_db_if_due(settings)
        cutoff = _utc_now() - timedelta(minutes=settings.retention_minutes)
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
        if should_use_neon_ephemeral(settings):
            now = _utc_now()
            expires_at = self._expiry_for(settings, now)
            safe_sid = self._validate_session_id(session_id) if session_id else self._new_session_id()
            engine = self._db_engine(settings)
            with Session(engine) as db:
                row = db.get(EphemeralSessionRow, safe_sid)
                if row is not None and _ensure_aware(row.expires_at) >= now:
                    row.updated_at = now
                    row.expires_at = expires_at
                    db.commit()
                    file_rows = db.execute(
                        select(
                            EphemeralFileRow.file_id,
                            EphemeralFileRow.session_id,
                            EphemeralFileRow.sanitized_filename,
                            EphemeralFileRow.category,
                            EphemeralFileRow.extension,
                            EphemeralFileRow.mime_type,
                            EphemeralFileRow.size_bytes,
                            EphemeralFileRow.warnings_json,
                            EphemeralFileRow.uploaded_at,
                        ).where(
                            EphemeralFileRow.session_id == safe_sid,
                            EphemeralFileRow.expires_at >= now,
                        )
                    ).all()
                    return self._row_to_session(row, list(file_rows), settings)
                if row is not None:
                    db.delete(row)
                    db.flush()
                new_row = EphemeralSessionRow(
                    session_id=safe_sid,
                    created_at=now,
                    updated_at=now,
                    expires_at=expires_at,
                    status="created",
                )
                db.add(new_row)
                db.commit()
                return ReconciliationSession(
                    session_id=safe_sid,
                    created_at=now,
                    updated_at=now,
                    status="created",
                )

        with self._lock:
            if session_id:
                safe_sid = self._validate_session_id(session_id)
                existing = self._sessions.get(safe_sid)
                if existing is not None:
                    existing.updated_at = _utc_now()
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
        if should_use_neon_ephemeral(settings):
            now = _utc_now()
            engine = self._db_engine(settings)
            with Session(engine) as db:
                row = db.get(EphemeralSessionRow, safe_sid)
                if row is None or _ensure_aware(row.expires_at) < now:
                    raise NotFoundError(
                        "Reconciliation session not found or has expired.",
                        details={"session_id": safe_sid},
                    )
                file_rows = db.execute(
                    select(
                        EphemeralFileRow.file_id,
                        EphemeralFileRow.session_id,
                        EphemeralFileRow.sanitized_filename,
                        EphemeralFileRow.category,
                        EphemeralFileRow.extension,
                        EphemeralFileRow.mime_type,
                        EphemeralFileRow.size_bytes,
                        EphemeralFileRow.warnings_json,
                        EphemeralFileRow.uploaded_at,
                    ).where(
                        EphemeralFileRow.session_id == safe_sid,
                        EphemeralFileRow.expires_at >= now,
                    )
                ).all()
                return self._row_to_session(row, list(file_rows), settings)

        with self._lock:
            sess = self._sessions.get(safe_sid)
            if sess is None:
                raise NotFoundError(
                    "Reconciliation session not found or has expired.",
                    details={"session_id": safe_sid},
                )
            return sess

    def save_session_result(
        self,
        sess: ReconciliationSession,
        settings: Settings,
    ) -> None:
        """Persist updated session metadata and completed reconciliation result."""
        if not should_use_neon_ephemeral(settings):
            return
        now = _utc_now()
        expires_at = self._expiry_for(settings, now)
        engine = self._db_engine(settings)
        serialized_result = serialize_engine_result(sess.result) if sess.result is not None else None
        mapping_json = json.dumps(sess.mapping_summary) if sess.mapping_summary is not None else None
        with Session(engine) as db:
            row = db.get(EphemeralSessionRow, sess.session_id)
            if row is None:
                row = EphemeralSessionRow(
                    session_id=sess.session_id,
                    created_at=sess.created_at,
                    updated_at=now,
                    expires_at=expires_at,
                    status=sess.status,
                )
                db.add(row)
            row.status = sess.status
            row.job_name = sess.job_name
            row.excel_filename = sess.excel_filename
            row.pdf_filename = sess.pdf_filename
            row.mapping_summary_json = mapping_json
            row.result_json = serialized_result
            row.updated_at = now
            row.expires_at = expires_at
            db.commit()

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
        """Persist bytes safely into an isolated session temp folder (and Neon TTL table if active)."""
        safe_fid = validate_file_id(file_id)
        if extension not in settings.all_allowed_extensions:
            raise UnsupportedFileTypeError(f"Unsupported extension '{extension}'.")

        if should_use_neon_ephemeral(settings):
            now = _utc_now()
            expires_at = self._expiry_for(settings, now)
            sess = self.get_or_create_session(settings, session_id=session_id)
            target = self._safe_file_path(sess.session_id, safe_fid, extension, settings)
            target.write_bytes(payload)

            engine = self._db_engine(settings)
            with Session(engine) as db:
                sess_row = db.get(EphemeralSessionRow, sess.session_id)
                if sess_row is not None:
                    sess_row.updated_at = now
                    sess_row.expires_at = expires_at
                    if sess_row.status == "created":
                        sess_row.status = "files_uploaded"
                db.add(
                    EphemeralFileRow(
                        file_id=safe_fid,
                        session_id=sess.session_id,
                        sanitized_filename=sanitized_filename,
                        category=category,
                        extension=extension,
                        mime_type=mime_type,
                        size_bytes=len(payload),
                        payload=payload,
                        warnings_json=json.dumps(list(warnings)),
                        uploaded_at=now,
                        expires_at=expires_at,
                    )
                )
                db.commit()
            return StoredFileEntry(
                file_id=safe_fid,
                session_id=sess.session_id,
                sanitized_filename=sanitized_filename,
                category=category,
                extension=extension,
                mime_type=mime_type,
                size_bytes=len(payload),
                temp_path=target,
                warnings=list(warnings),
                uploaded_at=now,
            )

        with self._lock:
            sess = self.get_or_create_session(settings, session_id=session_id)
            target = self._safe_file_path(sess.session_id, safe_fid, extension, settings)
            sess.session_dir = target.parent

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
            sess.updated_at = _utc_now()
            if sess.status == "created":
                sess.status = "files_uploaded"
            return entry

    def get_file(self, file_id: str, settings: Settings) -> StoredFileEntry:
        """Look up a stored file by its randomized file_id, materializing to /tmp if needed."""
        self.purge_expired(settings)
        safe_fid = validate_file_id(file_id)
        if should_use_neon_ephemeral(settings):
            now = _utc_now()
            engine = self._db_engine(settings)
            with Session(engine) as db:
                row = db.get(EphemeralFileRow, safe_fid)
                if row is None or _ensure_aware(row.expires_at) < now:
                    raise NotFoundError(
                        "Uploaded file not found or session has expired.",
                        details={"file_id": safe_fid},
                    )
                target = self._safe_file_path(row.session_id, safe_fid, row.extension, settings)
                if not target.exists():
                    target.write_bytes(row.payload)
                return StoredFileEntry(
                    file_id=row.file_id,
                    session_id=row.session_id,
                    sanitized_filename=row.sanitized_filename,
                    category=row.category,
                    extension=row.extension,
                    mime_type=row.mime_type,
                    size_bytes=row.size_bytes,
                    temp_path=target,
                    warnings=json.loads(row.warnings_json or "[]"),
                    uploaded_at=_ensure_aware(row.uploaded_at),
                )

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
        if should_use_neon_ephemeral(settings):
            engine = self._db_engine(settings)
            with Session(engine) as db:
                row = db.get(EphemeralFileRow, safe_fid)
                if row is None:
                    return False
                sid = row.session_id
                ext = row.extension
                db.delete(row)
                db.commit()
            local_path = (settings.resolved_temp_dir.resolve() / sid / f"{safe_fid}{ext}").resolve()
            if local_path.exists():
                try:
                    local_path.unlink()
                except OSError:
                    pass
            return True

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
            sess.updated_at = _utc_now()
            return entry is not None

    def cleanup_session_files(self, session_id: str, settings: Settings) -> int:
        """Remove temporary uploaded source files while keeping completed result metadata."""
        safe_sid = self._validate_session_id(session_id)
        if should_use_neon_ephemeral(settings):
            engine = self._db_engine(settings)
            with Session(engine) as db:
                res = db.execute(
                    delete(EphemeralFileRow).where(EphemeralFileRow.session_id == safe_sid)
                )
                db.commit()
                removed = int(res.rowcount or 0)
            local_dir = (settings.resolved_temp_dir.resolve() / safe_sid).resolve()
            self._remove_dir_quietly(local_dir)
            return removed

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
            sess.updated_at = _utc_now()
        return removed

    def delete_session(self, session_id: str, settings: Settings) -> bool:
        """Delete the entire session, its results, and all temporary files."""
        safe_sid = self._validate_session_id(session_id)
        if should_use_neon_ephemeral(settings):
            engine = self._db_engine(settings)
            with Session(engine) as db:
                db.execute(delete(EphemeralFileRow).where(EphemeralFileRow.session_id == safe_sid))
                res = db.execute(
                    delete(EphemeralSessionRow).where(EphemeralSessionRow.session_id == safe_sid)
                )
                db.commit()
                deleted = (res.rowcount or 0) > 0
            local_dir = (settings.resolved_temp_dir.resolve() / safe_sid).resolve()
            self._remove_dir_quietly(local_dir)
            return deleted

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
        if should_use_neon_ephemeral(settings):
            now = _utc_now()
            engine = self._db_engine(settings)
            with Session(engine) as db:
                rows = db.execute(
                    select(EphemeralSessionRow)
                    .where(EphemeralSessionRow.expires_at >= now)
                    .order_by(EphemeralSessionRow.updated_at.desc())
                ).scalars().all()
                return [self._row_to_session(r, [], settings) for r in rows]

        with self._lock:
            return sorted(
                self._sessions.values(),
                key=lambda s: s.updated_at,
                reverse=True,
            )

    def clear_all(self) -> None:
        """Clear local in-memory sessions and remove local temp folders (used on shutdown and tests)."""
        with self._lock:
            for sess in self._sessions.values():
                self._remove_dir_quietly(sess.session_dir)
            self._sessions.clear()
            self._file_index.clear()


session_store = EphemeralSessionStore()
