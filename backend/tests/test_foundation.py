"""Backend foundation tests covering health, routing, security validation, and error envelopes."""

import io
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import (
    FileValidationError,
    PayloadTooLargeError,
    SecurityError,
    UnsupportedFileTypeError,
)
from app.core.security import (
    ephemeral_temp_file,
    generate_file_id,
    resolve_safe_temp_path,
    sanitize_filename,
    validate_file_id,
    validate_file_size,
    verify_magic_bytes,
)
from app.main import app
from app.services.session_store import session_store

client = TestClient(app)


def test_root_endpoint():
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["data"]["health"] == "/api/v1/health"
    assert "X-Request-ID" in resp.headers
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_health_endpoint():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["data"]["status"] in {"healthy", "degraded"}
    assert body["data"]["persistent_storage_enabled"] is False
    assert "tesseract_ocr" in body["data"]
    assert isinstance(body["data"]["dependencies"], list)


def test_system_capabilities_endpoint():
    resp = client.get("/api/v1/system/capabilities")
    assert resp.status_code == 200
    body = resp.json()
    assert ".xlsx" in body["data"]["allowed_excel_extensions"]
    assert ".pdf" in body["data"]["allowed_pdf_extensions"]
    assert len(body["data"]["modules"]) == 4


def test_validate_valid_pdf():
    pdf_bytes = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n"
    resp = client.post(
        "/api/v1/validation/file",
        files={"file": ("bank_statement.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["valid"] is True
    assert data["category"] == "pdf"
    assert data["signature_verified"] is True
    assert len(data["file_id"]) == 32


def test_validate_valid_csv():
    csv_bytes = b"UTR,Amount,Date\nHDFC123456,1500.00,2026-12-01\n"
    resp = client.post(
        "/api/v1/validation/file",
        files={"file": ("ledger.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["valid"] is True
    assert data["category"] == "excel"


def test_validate_rejects_disallowed_extension():
    resp = client.post(
        "/api/v1/validation/file",
        files={"file": ("script.exe", io.BytesIO(b"MZtest"), "application/octet-stream")},
    )
    assert resp.status_code == 415
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"


def test_validate_rejects_spoofed_pdf_signature():
    resp = client.post(
        "/api/v1/validation/file",
        files={"file": ("fake.pdf", io.BytesIO(b"NOT_A_PDF_HEADER"), "application/pdf")},
    )
    assert resp.status_code == 400
    body = resp.json()
    assert body["error"]["code"] == "SIGNATURE_MISMATCH"


def test_validate_rejects_path_traversal_filename():
    resp = client.post(
        "/api/v1/validation/file",
        files={"file": ("../../etc/passwd.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv")},
    )
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "SECURITY_VIOLATION"


def test_upload_excel_stores_ephemerally_and_deletes():
    session_store.clear_all()
    csv_bytes = b"UTR,Amount\nSBIN0001,200.50\n"
    resp = client.post(
        "/api/v1/uploads/excel",
        files={"file": ("payouts.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["stored_ephemerally"] is True
    fid = data["file_id"]
    sid = data["session_id"]

    del_resp = client.delete(f"/api/v1/uploads/{fid}")
    assert del_resp.status_code == 200
    assert del_resp.json()["data"]["deleted"] is True
    client.delete(f"/api/v1/reconciliation/{sid}")


def test_history_and_reports_lists_when_empty():
    from app.reporting.exporter import report_store
    session_store.clear_all()
    report_store.clear_all()
    hist = client.get("/api/v1/reconciliation/history")
    assert hist.status_code == 200
    assert hist.json()["data"]["items"] == []
    assert hist.json()["data"]["total"] == 0

    reps = client.get("/api/v1/reports")
    assert reps.status_code == 200
    assert reps.json()["data"]["items"] == []
    assert reps.json()["data"]["total"] == 0


def test_report_generation_returns_404_for_missing_session():
    assert client.post("/api/v1/reports/" + ("a" * 32) + "/generate", json={"format": "xlsx"}).status_code == 404
    assert client.get("/api/v1/reports/" + ("b" * 32) + "/download").status_code == 404
    assert client.get("/api/v1/reports/not-a-valid-id/download").status_code == 400


def test_security_helpers():
    settings = Settings(max_upload_size_mb=1)
    assert sanitize_filename("my report (2026).xlsx") == "my_report__2026_.xlsx"

    try:
        sanitize_filename("../secret.csv")
        raise AssertionError("Expected SecurityError")
    except SecurityError:
        pass

    try:
        validate_file_id("../../../bad")
        raise AssertionError("Expected SecurityError")
    except SecurityError:
        pass

    try:
        validate_file_size(0, settings)
        raise AssertionError("Expected FileValidationError")
    except FileValidationError:
        pass

    try:
        validate_file_size(2 * 1024 * 1024, settings)
        raise AssertionError("Expected PayloadTooLargeError")
    except PayloadTooLargeError:
        pass

    try:
        verify_magic_bytes(".xlsx", b"badbytes")
        raise AssertionError("Expected FileValidationError")
    except FileValidationError:
        pass

    try:
        resolve_safe_temp_path(generate_file_id(), ".exe", settings)
        raise AssertionError("Expected UnsupportedFileTypeError")
    except UnsupportedFileTypeError:
        pass


def test_ephemeral_temp_file_cleans_up():
    settings = Settings()
    fid = generate_file_id()
    saved_path = None
    with ephemeral_temp_file(file_id=fid, extension=".csv", data=b"a,b\n1,2\n", settings=settings) as path:
        saved_path = path
        assert path.exists()
    assert saved_path is not None and not saved_path.exists()


def test_50mb_upload_limit_boundaries():
    settings = Settings()
    assert settings.max_upload_size_mb == 50
    limit_bytes = 50 * 1024 * 1024

    # Below 50 MB: accepted
    validate_file_size(limit_bytes - 1, settings)
    # Exactly 50 MB: accepted
    validate_file_size(limit_bytes, settings)
    # Above 50 MB: rejected with clear message
    try:
        validate_file_size(limit_bytes + 1, settings)
        raise AssertionError("Expected PayloadTooLargeError")
    except PayloadTooLargeError as exc:
        assert "50 MB" in str(exc)


def test_read_upload_bounded_enforces_50mb():
    import asyncio
    from app.services.system_service import read_upload_bounded

    class _FakeUpload:
        def __init__(self, total_bytes: int):
            self.remaining = total_bytes

        async def read(self, size: int) -> bytes:
            if self.remaining <= 0:
                return b""
            n = min(size, self.remaining)
            self.remaining -= n
            return b"a" * n

    settings = Settings()
    limit_bytes = 50 * 1024 * 1024

    # Exactly 50 MB succeeds
    data = asyncio.run(read_upload_bounded(_FakeUpload(limit_bytes), settings))
    assert len(data) == limit_bytes

    # 50 MB + 1 byte fails with PayloadTooLargeError mentioning 50 MB
    try:
        asyncio.run(read_upload_bounded(_FakeUpload(limit_bytes + 1), settings))
        raise AssertionError("Expected PayloadTooLargeError")
    except PayloadTooLargeError as exc:
        assert "50 MB" in str(exc)
