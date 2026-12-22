"""Tests for 3-column mismatched UTR storage and multi-format upload/extraction."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
import fitz
import openpyxl
from PIL import Image
import pytest

from app.core.config import Settings, get_settings
from app.core.exceptions import DatabaseUnavailableError
from app.db.neon import MismatchedUtr, normalize_sqlalchemy_url
from app.main import app
from app.services import mismatched_utr_store as store


def _build_excel(rows: list[tuple[str, str, float]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Transactions"
    ws.append(["UTR Number", "Transaction Date", "Amount"])
    for utr, dt, amt in rows:
        ws.append([utr, dt, amt])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_pdf(rows: list[tuple[str, str, float]]) -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    table = [["UTR Number", "Date", "Credit Amount"]] + [
        [utr, dt, f"{amt:.2f}"] for utr, dt, amt in rows
    ]
    col_x = [40, 220, 360, 520]
    row_h = 28
    for r_idx, row in enumerate(table):
        y0 = 80 + r_idx * row_h
        for c_idx, cell in enumerate(row):
            x0, x1 = col_x[c_idx], col_x[c_idx + 1]
            page.draw_rect(fitz.Rect(x0, y0, x1, y0 + row_h), color=(0, 0, 0), width=0.8)
            page.insert_text((x0 + 6, y0 + 18), cell, fontsize=9)
    data = doc.tobytes()
    doc.close()
    return data


def _build_image(fmt: str) -> bytes:
    img = Image.new("RGB", (200, 80), color=(255, 255, 255))
    buf = BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def test_sqlalchemy_schema_has_expected_columns() -> None:
    cols = [c.name for c in MismatchedUtr.__table__.columns]
    assert cols == ["utr_number", "transaction_date", "amount_difference", "status"]
    assert MismatchedUtr.__table__.c.utr_number.primary_key is True


def test_normalize_sqlalchemy_url() -> None:
    assert (
        normalize_sqlalchemy_url("postgresql://u:p@host/db?sslmode=require")
        == "postgresql+psycopg://u:p@host/db?sslmode=require"
    )


def test_unconfigured_database_url_returns_503() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(database_url="", app_env="test")
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/mismatched-utrs").status_code == 503
            assert client.get("/api/v1/mismatched-utrs/count").status_code == 503
            assert client.delete("/api/v1/mismatched-utrs/UTR999999").status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_reconciliation_saves_utr_date_and_difference_and_handles_duplicates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake_db: dict[str, store.MismatchedUtrRecord] = {
        "EXISTING001": store.MismatchedUtrRecord(
            utr_number="EXISTING001", transaction_date=None, amount_difference=None
        )
    }

    def _fake_save(records, settings):
        attempted = 0
        inserted = 0
        for item in records:
            attempted += 1
            rec = (
                item
                if isinstance(item, store.MismatchedUtrRecord)
                else store.MismatchedUtrRecord(utr_number=str(item))
            )
            norm = store.validate_and_normalize_utr(rec.utr_number)
            if norm not in fake_db:
                fake_db[norm] = store.MismatchedUtrRecord(
                    utr_number=norm,
                    transaction_date=rec.transaction_date,
                    amount_difference=rec.amount_difference,
                )
                inserted += 1
            else:
                cur = fake_db[norm]
                fake_db[norm] = store.MismatchedUtrRecord(
                    utr_number=norm,
                    transaction_date=cur.transaction_date or rec.transaction_date,
                    amount_difference=cur.amount_difference or rec.amount_difference,
                )
        return store.SaveMismatchedUtrsResult(
            attempted=attempted,
            inserted=inserted,
            skipped_duplicates=attempted - inserted,
        )

    def _fake_list(settings, *, q=None):
        rows = sorted(fake_db.values(), key=lambda r: r.utr_number)
        if q and q.strip():
            needle = q.strip().upper()
            rows = [r for r in rows if needle in r.utr_number.upper()]
        return rows

    import app.api.v1.mismatched_utrs as utr_api
    import app.api.v1.reconciliation as recon_api

    monkeypatch.setattr(recon_api, "save_mismatched_utrs", _fake_save)
    monkeypatch.setattr(utr_api, "list_mismatched_utrs", _fake_list)
    monkeypatch.setattr(utr_api, "count_mismatched_utrs", lambda s: len(fake_db))

    test_settings = Settings(
        database_url="postgresql://u:p@ep-test.neon.tech/neondb?sslmode=require",
        app_env="test",
        temp_upload_dir=str(tmp_path),
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    try:
        with TestClient(app) as client:
            xlsx = _build_excel([
                ("UTR100001", "21-12-2026", 5000.0),  # Matched
                ("UTR100002", "21-12-2026", 2000.0),  # Diff +500.00
                ("UTR100003", "20-12-2026", 3000.0),  # Diff -250.00
                ("UTR100004", "19-12-2026", 1000.0),  # Missing in PDF -> diff None
            ])
            pdf = _build_pdf([
                ("UTR100001", "21-12-2026", 5000.0),
                ("UTR100002", "21-12-2026", 2500.0),
                ("UTR100003", "20-12-2026", 2750.0),
            ])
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
                    "excel_mapping": {
                        "utr_column": "UTR Number",
                        "amount_column": "Amount",
                        "date_column": "Transaction Date",
                    },
                    "pdf_mapping": {
                        "utr_column": "UTR Number",
                        "amount_column": "Credit Amount",
                        "date_column": "Date",
                    },
                },
            )
            assert run_res.status_code == 200
            assert "UTR100001" not in fake_db
            assert fake_db["UTR100002"].transaction_date == "21-12-2026"
            assert fake_db["UTR100002"].amount_difference == "500.00"
            assert fake_db["UTR100003"].transaction_date == "20-12-2026"
            assert fake_db["UTR100003"].amount_difference == "-250.00"
            # Missing-in-PDF / Missing-in-Excel must NOT be stored permanently
            assert "UTR100004" not in fake_db
            # Existing record preserved with NULL fields (shown as N/A in UI)
            assert fake_db["EXISTING001"].transaction_date is None
            assert fake_db["EXISTING001"].amount_difference is None

            items = client.get("/api/v1/mismatched-utrs").json()["data"]["items"]
            assert any(
                i["utr_number"] == "UTR100002"
                and i["transaction_date"] == "21-12-2026"
                and i["amount_difference"] == "500.00"
                for i in items
            )
            assert any(
                i["utr_number"] == "EXISTING001"
                and i["transaction_date"] is None
                and i["amount_difference"] is None
                for i in items
            )

            # Bulk delete endpoint removes only selected UTRs
            monkeypatch.setattr(
                utr_api,
                "delete_mismatched_utrs_bulk",
                lambda utrs, s: [u for u in utrs if fake_db.pop(u, None) is not None],
            )
            bulk_res = client.post(
                "/api/v1/mismatched-utrs/bulk-delete",
                json={"utr_numbers": ["UTR100002", "UTR100003"]},
            )
            assert bulk_res.status_code == 200
            assert bulk_res.json()["data"]["deleted_count"] == 2
            assert "UTR100002" not in fake_db
            assert "UTR100003" not in fake_db
            assert "EXISTING001" in fake_db
    finally:
        app.dependency_overrides.clear()


def test_both_upload_boxes_accept_all_formats_and_extract_txt(tmp_path: Path) -> None:
    test_settings = Settings(app_env="test", temp_upload_dir=str(tmp_path))
    app.dependency_overrides[get_settings] = lambda: test_settings
    try:
        with TestClient(app) as client:
            txt_bytes = (
                b"UTR Number,Transaction Date,Amount\n"
                b"UTR500001,21-12-2026,5000.00\n"
                b"UTR500002,20-12-2026,2000.00\n"
            )
            csv_bytes = b"UTR Number,Date,Amount\nUTR500001,21-12-2026,5000.00\n"
            xlsx_bytes = _build_excel([("UTR500001", "21-12-2026", 5000.0)])
            pdf_bytes = _build_pdf([("UTR500001", "21-12-2026", 5000.0)])
            png_bytes = _build_image("PNG")
            jpg_bytes = _build_image("JPEG")
            tif_bytes = _build_image("TIFF")

            uploads = [
                ("a.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                ("b.csv", csv_bytes, "text/csv"),
                ("c.pdf", pdf_bytes, "application/pdf"),
                ("d.png", png_bytes, "image/png"),
                ("e.jpg", jpg_bytes, "image/jpeg"),
                ("f.jpeg", jpg_bytes, "image/jpeg"),
                ("g.tif", tif_bytes, "image/tiff"),
                ("h.tiff", tif_bytes, "image/tiff"),
                ("i.txt", txt_bytes, "text/plain"),
            ]

            for expected_cat in ("excel", "pdf"):
                for fname, payload, mime in uploads:
                    r = client.post(
                        "/api/v1/files/upload",
                        data={"expected_category": expected_cat},
                        files={"file": (fname, payload, mime)},
                    )
                    assert r.status_code == 201, f"Failed {expected_cat} {fname}: {r.text}"

            # Verify TXT extraction works in both extraction endpoints
            up_txt = client.post(
                "/api/v1/files/upload",
                data={"expected_category": "excel"},
                files={"file": ("stmt.txt", txt_bytes, "text/plain")},
            ).json()["data"]
            ex1 = client.post("/api/v1/extraction/excel", json={"file_id": up_txt["file_id"]})
            assert ex1.status_code == 200
            assert ex1.json()["data"]["total_rows"] == 2
            assert ex1.json()["data"]["suggested_mapping"]["utr_column"] == "UTR Number"
            assert ex1.json()["data"]["suggested_mapping"]["date_column"] == "Transaction Date"
            assert ex1.json()["data"]["suggested_mapping"]["amount_column"] == "Amount"

            ex2 = client.post("/api/v1/extraction/pdf", json={"file_id": up_txt["file_id"]})
            assert ex2.status_code == 200
            assert ex2.json()["data"]["total_rows"] == 2

            # Unsupported extension rejected clearly
            bad = client.post(
                "/api/v1/files/upload",
                data={"expected_category": "excel"},
                files={"file": ("virus.exe", b"MZ\x90\x00", "application/octet-stream")},
            )
            assert bad.status_code == 415
    finally:
        app.dependency_overrides.clear()


def test_reconciliation_reports_db_failure_honestly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import app.api.v1.reconciliation as recon_api

    def _fail_save(records, settings):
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
            xlsx = _build_excel([("UTR500001", "21-12-2026", 100.0)])
            pdf = _build_pdf([("UTR500001", "21-12-2026", 150.0)])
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
