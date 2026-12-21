"""Tests for permanent mismatched/missing UTR storage (SQLAlchemy + Neon contract)."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import fitz
import openpyxl
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.exceptions import DatabaseUnavailableError
from app.db.neon import MismatchedUtr, normalize_sqlalchemy_url
from app.main import app
from app.services import mismatched_utr_store as store


def _build_excel(rows: list[tuple[str, float]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Transactions"
    ws.append(["UTR Number", "Amount"])
    for utr, amt in rows:
        ws.append([utr, amt])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_pdf(rows: list[tuple[str, float]]) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    table = [["UTR Number", "Credit Amount"]] + [[utr, f"{amt:.2f}"] for utr, amt in rows]
    col_x = [60, 300, 500]
    row_h = 28
    for r_idx, row in enumerate(table):
        y0 = 80 + r_idx * row_h
        for c_idx, cell in enumerate(row):
            x0, x1 = col_x[c_idx], col_x[c_idx + 1]
            page.draw_rect(fitz.Rect(x0, y0, x1, y0 + row_h), color=(0, 0, 0), width=0.8)
            page.insert_text((x0 + 8, y0 + 18), cell, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def test_sqlalchemy_schema_has_single_utr_column() -> None:
    cols = list(MismatchedUtr.__table__.columns)
    assert len(cols) == 1
    assert cols[0].name == "utr_number"
    assert cols[0].primary_key is True


def test_normalize_sqlalchemy_url() -> None:
    assert (
        normalize_sqlalchemy_url("postgresql://u:p@host/db?sslmode=require")
        == "postgresql+psycopg://u:p@host/db?sslmode=require"
    )
    assert (
        normalize_sqlalchemy_url("postgres://u:p@host/db?sslmode=require")
        == "postgresql+psycopg://u:p@host/db?sslmode=require"
    )


def test_unconfigured_database_url_returns_503() -> None:
    def _override() -> Settings:
        return Settings(database_url="", app_env="test")

    app.dependency_overrides[get_settings] = _override
    try:
        with TestClient(app) as client:
            r1 = client.get("/api/v1/mismatched-utrs")
            r2 = client.get("/api/v1/mismatched-utrs/count")
            r3 = client.delete("/api/v1/mismatched-utrs/UTR999999")
            assert r1.status_code == 503
            assert r2.status_code == 503
            assert r3.status_code == 503
            assert r1.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
    finally:
        app.dependency_overrides.clear()


def test_reconciliation_saves_mismatch_and_missing_but_not_matched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_db: set[str] = set()

    def _fake_save(utrs, settings):
        attempted = 0
        inserted = 0
        for raw in utrs:
            attempted += 1
            norm = store.validate_and_normalize_utr(raw)
            if norm not in fake_db:
                fake_db.add(norm)
                inserted += 1
        return store.SaveMismatchedUtrsResult(
            attempted=attempted,
            inserted=inserted,
            skipped_duplicates=attempted - inserted,
        )

    def _fake_list(settings, *, q=None):
        rows = sorted(fake_db)
        if q and q.strip():
            needle = q.strip().upper()
            rows = [u for u in rows if needle in u.upper()]
        return rows

    def _fake_count(settings):
        return len(fake_db)

    def _fake_delete(utr_number, settings):
        norm = store.validate_and_normalize_utr(utr_number)
        if norm in fake_db:
            fake_db.remove(norm)
            return norm
        return None

    import app.api.v1.reconciliation as recon_api
    import app.api.v1.mismatched_utrs as utr_api

    monkeypatch.setattr(recon_api, "save_mismatched_utrs", _fake_save)
    monkeypatch.setattr(utr_api, "list_mismatched_utrs", _fake_list)
    monkeypatch.setattr(utr_api, "count_mismatched_utrs", _fake_count)
    monkeypatch.setattr(utr_api, "delete_mismatched_utr", _fake_delete)

    test_settings = Settings(
        database_url="postgresql://u:p@ep-test.neon.tech/neondb?sslmode=require",
        app_env="test",
        temp_upload_dir=str(tmp_path),
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    try:
        with TestClient(app) as client:
            # 1 match (UTR100001), 1 mismatch (UTR100002), 1 missing in PDF (UTR100003), 1 missing in Excel (UTR100004)
            xlsx = _build_excel([("UTR100001", 5000.0), ("UTR100002", 2000.0), ("UTR100003", 1000.0)])
            pdf = _build_pdf([("UTR100001", 5000.0), ("UTR100002", 2500.0), ("UTR100004", 750.0)])
            up_x = client.post(
                "/api/v1/files/upload",
                files={"file": ("t1.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            ).json()["data"]
            up_p = client.post(
                "/api/v1/files/upload",
                files={"file": ("t1.pdf", pdf, "application/pdf")},
            ).json()["data"]

            run_res = client.post(
                "/api/v1/reconciliation/run",
                json={
                    "excel_file_id": up_x["file_id"],
                    "pdf_file_id": up_p["file_id"],
                    "excel_mapping": {"utr_column": "UTR Number", "amount_column": "Amount"},
                    "pdf_mapping": {"utr_column": "UTR Number", "amount_column": "Credit Amount"},
                },
            )
            assert run_res.status_code == 200
            persisted = run_res.json()["data"]["mismatched_utrs_persistence"]
            assert persisted["saved"] is True
            assert persisted["inserted"] == 3
            assert fake_db == {"UTR100002", "UTR100003", "UTR100004"}
            assert "UTR100001" not in fake_db

            list_res = client.get("/api/v1/mismatched-utrs")
            assert list_res.status_code == 200
            assert list_res.json()["data"]["total"] == 3
            assert client.get("/api/v1/mismatched-utrs/count").json()["data"]["count"] == 3

            assert client.delete("/api/v1/mismatched-utrs/UTR100002").status_code == 200
            assert client.delete("/api/v1/mismatched-utrs/UTR100002").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_reconciliation_reports_db_failure_honestly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import app.api.v1.reconciliation as recon_api

    def _fail_save(utrs, settings):
        raise DatabaseUnavailableError("Unable to connect to Neon PostgreSQL database.")

    monkeypatch.setattr(recon_api, "save_mismatched_utrs", _fail_save)

    test_settings = Settings(
        database_url="postgresql://u:p@ep-test.neon.tech/neondb?sslmode=require",
        app_env="test",
        temp_upload_dir=str(tmp_path),
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    try:
        with TestClient(app) as client:
            xlsx = _build_excel([("UTR500001", 100.0), ("UTR500002", 200.0)])
            pdf = _build_pdf([("UTR500001", 150.0), ("UTR500002", 200.0)])
            up_x = client.post(
                "/api/v1/files/upload",
                files={"file": ("e.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            ).json()["data"]
            up_p = client.post(
                "/api/v1/files/upload",
                files={"file": ("p.pdf", pdf, "application/pdf")},
            ).json()["data"]
            run_res = client.post(
                "/api/v1/reconciliation/run",
                json={
                    "excel_file_id": up_x["file_id"],
                    "pdf_file_id": up_p["file_id"],
                    "excel_mapping": {"utr_column": "UTR Number", "amount_column": "Amount"},
                    "pdf_mapping": {"utr_column": "UTR Number", "amount_column": "Credit Amount"},
                },
            )
            assert run_res.status_code == 200
            persisted = run_res.json()["data"]["mismatched_utrs_persistence"]
            assert persisted["saved"] is False
            assert persisted["inserted"] == 0
            assert persisted["error"] is not None
    finally:
        app.dependency_overrides.clear()
