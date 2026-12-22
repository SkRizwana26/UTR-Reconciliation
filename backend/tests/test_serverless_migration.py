"""Tests for Vercel serverless adaptations: entrypoint, DB ephemeral state, and RapidOCR."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import io
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from sqlalchemy import create_engine

import main as vercel_entry
from app.core.config import Settings
from app.db.neon import ensure_ephemeral_schema
from app.parsers.ocr_engine import check_tesseract_availability, run_ocr_on_image
from app.reconciliation.engine import ReconciliationOptions, reconcile_transactions
from app.reporting.exporter import generate_reconciliation_report, report_store
from app.schemas.reports import ReportFormat, ReportScope
from app.services.engine_serialization import (
    deserialize_engine_result,
    serialize_engine_result,
)
from app.services.session_store import EphemeralSessionStore


def test_vercel_entrypoint_exports_fastapi_app() -> None:
    assert vercel_entry.app is not None
    assert vercel_entry.app.title == "UTR Reconciliation API"


def test_engine_serialization_preserves_decimal_precision() -> None:
    result = reconcile_transactions(
        excel_rows=[
            {"_row_number": 2, "UTR": "0001234567890001", "Amount": "1000.10", "Date": "2026-12-01"},
            {"_row_number": 3, "UTR": "HDFC20260002", "Amount": "2000.20", "Date": "2026-12-02"},
        ],
        pdf_rows=[
            {"_row_number": 1, "Ref": "0001234567890001", "Credit": "1000.10", "Date": "2026-12-01"},
            {"_row_number": 2, "Ref": "HDFC20260002", "Credit": "2050.25", "Date": "2026-12-02"},
        ],
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="Ref",
        pdf_amount_column="Credit",
        excel_date_column="Date",
        pdf_date_column="Date",
        options=ReconciliationOptions(),
    )

    payload = serialize_engine_result(result)
    restored = deserialize_engine_result(payload)

    assert restored.summary.total_excel_amount == Decimal("3000.30")
    assert restored.summary.total_pdf_amount == Decimal("3050.35")
    assert restored.summary.net_variance == Decimal("50.05")
    assert restored.transactions[0].utr_number == "0001234567890001"
    assert restored.transactions[1].difference == Decimal("50.05")


def test_serverless_ephemeral_db_session_and_report_lifecycle(tmp_path: Path) -> None:
    sqlite_engine = create_engine(f"sqlite:///{tmp_path / 'ephemeral.db'}")
    ensure_ephemeral_schema(sqlite_engine)

    settings = Settings(
        app_env="production",
        database_url="postgresql://example:example@localhost/db",
        force_neon_ephemeral=True,
        temp_upload_dir=str(tmp_path / "ephemeral_tmp"),
        retention_minutes=30,
    )

    with (
        patch("app.services.session_store.get_engine", return_value=sqlite_engine),
        patch("app.reporting.exporter.get_engine", return_value=sqlite_engine),
    ):
        # Instance 1 uploads files
        store_inst1 = EphemeralSessionStore()
        ex_entry = store_inst1.save_uploaded_file(
            session_id=None,
            file_id="a" * 32,
            sanitized_filename="ledger.csv",
            category="excel",
            extension=".csv",
            mime_type="text/csv",
            payload=b"UTR,Amount\nUTR100,500.00\n",
            warnings=[],
            settings=settings,
        )
        sid = ex_entry.session_id

        # Simulate cold start / different serverless instance with empty local temp disk
        for p in (tmp_path / "ephemeral_tmp").glob("**/*"):
            if p.is_file():
                p.unlink()

        store_inst2 = EphemeralSessionStore()
        hydrated = store_inst2.get_file("a" * 32, settings)
        assert hydrated.temp_path.exists()
        assert hydrated.temp_path.read_bytes() == b"UTR,Amount\nUTR100,500.00\n"

        # Save reconciliation result on instance 2, read on instance 3
        sess2 = store_inst2.get_session(sid, settings)
        sess2.status = "completed"
        sess2.job_name = "Serverless Audit"
        sess2.excel_filename = "ledger.csv"
        sess2.pdf_filename = "bank.pdf"
        sess2.result = reconcile_transactions(
            excel_rows=[{"_row_number": 2, "UTR": "UTR100", "Amount": "500.00"}],
            pdf_rows=[{"_row_number": 1, "Ref": "UTR100", "Credit": "500.00"}],
            excel_utr_column="UTR",
            excel_amount_column="Amount",
            pdf_utr_column="Ref",
            pdf_amount_column="Credit",
        )
        store_inst2.save_session_result(sess2, settings)
        store_inst2.cleanup_session_files(sid, settings)

        store_inst3 = EphemeralSessionStore()
        sessions = store_inst3.list_sessions(settings)
        assert len(sessions) == 1
        assert sessions[0].job_name == "Serverless Audit"
        assert sessions[0].result is not None
        assert sessions[0].result.summary.matched_count == 1

        # Generate report on instance 2, download on instance 3
        rep = generate_reconciliation_report(
            job_id=sid,
            result=sessions[0].result,
            fmt=ReportFormat.CSV,
            scope=ReportScope.ALL,
            include_matched=True,
            include_discrepancies=True,
            settings=settings,
        )
        fetched = report_store.get(rep.report_id, settings=settings)
        assert fetched is not None
        assert fetched.filename == rep.filename
        assert b"UTR100" in fetched.content

        assert store_inst3.delete_session(sid, settings) is True
        report_store.delete_for_job(sid, settings=settings)
        assert report_store.get(rep.report_id, settings=settings) is None


def test_rapidocr_fallback_when_tesseract_missing() -> None:
    settings = Settings(tesseract_cmd="")
    with patch("app.parsers.ocr_engine.shutil.which", return_value=None):
        status = check_tesseract_availability(settings)
        assert status.available is True
        assert status.version is not None and "RapidOCR" in status.version

        img = Image.new("RGB", (480, 120), "white")
        draw = ImageDraw.Draw(img)
        draw.text((20, 40), "HDFC20260011 1250.00", fill="black")
        res = run_ocr_on_image(img, settings)
        assert res.available is True
        assert "HDFC" in res.text.upper() or "2026" in res.text
        assert res.mean_confidence is not None and res.mean_confidence > 0
