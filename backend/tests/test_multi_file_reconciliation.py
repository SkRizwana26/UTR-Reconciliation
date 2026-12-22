"""Comprehensive tests for multi-file upload and consolidated UTR reconciliation."""

from __future__ import annotations

import csv
import io

from fastapi.testclient import TestClient
import openpyxl
import pymupdf

from app.main import app
from app.services.session_store import session_store

client = TestClient(app)


def _upload(filename: str, content: bytes, mime: str, category: str, session_id: str | None = None) -> tuple[str, str]:
    data = {"expected_category": category}
    if session_id:
        data["session_id"] = session_id
    resp = client.post(
        "/api/v1/files/upload",
        data=data,
        files={"file": (filename, io.BytesIO(content), mime)},
    )
    assert resp.status_code == 201, resp.text
    payload = resp.json()["data"]
    return payload["session_id"], payload["file_id"]


def _build_xlsx(headers: list[str], rows: list[list[str]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _build_pdf(rows: list[list[str]]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    col_x = [40, 150, 320, 430, 560]
    row_h = 28
    for r_idx, row in enumerate(rows):
        y0 = 80 + r_idx * row_h
        for c_idx, cell in enumerate(row):
            x0, x1 = col_x[c_idx], col_x[c_idx + 1]
            page.draw_rect(pymupdf.Rect(x0, y0, x1, y0 + row_h), color=(0, 0, 0), width=0.8)
            page.insert_text((x0 + 5, y0 + 18), cell, fontsize=9)
    data = doc.tobytes()
    doc.close()
    return data


def test_single_file_compatibility_csv_pair() -> None:
    session_store.clear_all()
    sid, ex_id = _upload(
        "ledger1.csv",
        b"UTR Number,Amount,Date\nUTR001,100.10,2026-12-01\nUTR002,200.00,2026-12-02\n",
        "text/csv",
        "excel",
    )
    _, pd_id = _upload(
        "bank1.csv",
        b"UTR Number,Amount,Date\nUTR001,100.10,2026-12-01\nUTR002,250.00,2026-12-02\n",
        "text/csv",
        "pdf",
        session_id=sid,
    )

    resp = client.post(
        "/api/v1/reconciliation/run",
        json={"session_id": sid, "excel_file_id": ex_id, "pdf_file_id": pd_id, "cleanup_source_files": True},
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()["data"]["summary"]
    assert s["matched_count"] == 1
    assert s["amount_mismatch_count"] == 1
    assert s["net_variance"] == "50.00"
    client.delete(f"/api/v1/reconciliation/{sid}")


def test_multiple_ledger_files_3_and_1_bank_file() -> None:
    session_store.clear_all()
    sid, ex1 = _upload("l1.csv", b"UTR,Amount\nU1,100.00\n", "text/csv", "excel")
    _, ex2 = _upload("l2.csv", b"UTR,Amount\nU2,200.00\n", "text/csv", "excel", session_id=sid)
    _, ex3 = _upload("l3.csv", b"UTR,Amount\nU3,300.00\n", "text/csv", "excel", session_id=sid)
    _, pd1 = _upload("b1.csv", b"UTR,Amount\nU1,100.00\nU2,200.00\nU3,300.00\n", "text/csv", "pdf", session_id=sid)

    resp = client.post(
        "/api/v1/reconciliation/run",
        json={"session_id": sid, "excel_file_ids": [ex1, ex2, ex3], "pdf_file_ids": [pd1]},
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()["data"]["summary"]
    assert s["total_excel_records"] == 3
    assert s["matched_count"] == 3
    assert s["total_excel_amount"] == "600.00"
    client.delete(f"/api/v1/reconciliation/{sid}")


def test_multiple_bank_files_1_ledger_and_3_bank_files() -> None:
    session_store.clear_all()
    sid, ex1 = _upload("l1.csv", b"UTR,Amount\nB1,10.00\nB2,20.00\nB3,30.00\n", "text/csv", "excel")
    _, pd1 = _upload("b1.csv", b"UTR,Amount\nB1,10.00\n", "text/csv", "pdf", session_id=sid)
    _, pd2 = _upload("b2.csv", b"UTR,Amount\nB2,20.00\n", "text/csv", "pdf", session_id=sid)
    _, pd3 = _upload("b3.csv", b"UTR,Amount\nB3,30.00\n", "text/csv", "pdf", session_id=sid)

    resp = client.post(
        "/api/v1/reconciliation/run",
        json={"session_id": sid, "excel_file_ids": [ex1], "pdf_file_ids": [pd1, pd2, pd3]},
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()["data"]["summary"]
    assert s["total_pdf_records"] == 3
    assert s["matched_count"] == 3
    assert s["total_pdf_amount"] == "60.00"
    client.delete(f"/api/v1/reconciliation/{sid}")


def test_consolidated_3_ledger_4_bank_cross_file_matching_duplicates_and_traceability() -> None:
    session_store.clear_all()
    # 3 Ledger files with different column names/ordering & formats
    sid, ex1 = _upload(
        "ledger_jan.csv",
        b"UTR Number,Amount,Date\nCROSS001,1000.10,2026-12-01\nSPLIT99,200.00,2026-12-02\n",
        "text/csv",
        "excel",
    )
    _, ex2 = _upload(
        "ledger_feb.xlsx",
        _build_xlsx(
            ["Transaction Date", "Credit Amount", "Reference No"],
            [["2026-12-02", "300.00", "SPLIT99"], ["2026-12-03", "400.00", "MISMATCH01"]],
        ),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "excel",
        session_id=sid,
    )
    _, ex3 = _upload(
        "ledger_mar.csv",
        b"Amount,UTR,Date\n150.00,ONLYLEDGER01,2026-12-04\n",
        "text/csv",
        "excel",
        session_id=sid,
    )

    # 4 Bank files (CSV + PDF + CSV + CSV)
    _, pd1 = _upload(
        "bank_a.csv",
        b"UTR,Amount,Date\nSPLIT99,500.00,2026-12-02\n",
        "text/csv",
        "pdf",
        session_id=sid,
    )
    _, pd2 = _upload(
        "bank_b.pdf",
        _build_pdf([
            ["Date", "UTR No", "Credit", "Remarks"],
            ["2026-12-05", "MISMATCH01", "425.50", "Short/Over"],
        ]),
        "application/pdf",
        "pdf",
        session_id=sid,
    )
    _, pd3 = _upload(
        "bank_c.csv",
        b"Reference,Credit,Txn Date\nCROSS001,1000.10,2026-12-01\n",
        "text/csv",
        "pdf",
        session_id=sid,
    )
    _, pd4 = _upload(
        "bank_d.csv",
        b"UTR,Amount,Date\nONLYBANK01,99.90,2026-12-06\n",
        "text/csv",
        "pdf",
        session_id=sid,
    )

    run = client.post(
        "/api/v1/reconciliation/run",
        json={
            "session_id": sid,
            "excel_file_ids": [ex1, ex2, ex3],
            "pdf_file_ids": [pd1, pd2, pd3, pd4],
            "job_name": "Multi-File Consolidated",
            "cleanup_source_files": True,
        },
    )
    assert run.status_code == 200, run.text
    s = run.json()["data"]["summary"]
    assert s["total_excel_records"] == 5
    assert s["total_pdf_records"] == 4
    assert s["matched_count"] == 2  # CROSS001 + SPLIT99
    assert s["amount_mismatch_count"] == 1  # MISMATCH01
    assert s["missing_in_excel_count"] == 1  # ONLYBANK01
    assert s["missing_in_pdf_count"] == 1  # ONLYLEDGER01
    assert s["partial_payment_match_count"] == 1  # SPLIT99 across ledger_jan.csv + ledger_feb.xlsx
    assert s["total_excel_amount"] == "2050.10"
    assert s["total_pdf_amount"] == "2025.50"
    assert s["net_variance"] == "-24.60"

    # Verify source_filename traceability & date diff note
    txs = client.get(f"/api/v1/reconciliation/{sid}/transactions?limit=50").json()["data"]["items"]
    by_utr = {t["utr_number"]: t for t in txs}
    assert by_utr["CROSS001"]["excel_transactions"][0]["source_filename"] == "ledger_jan.csv"
    assert by_utr["CROSS001"]["pdf_transactions"][0]["source_filename"] == "bank_c.csv"
    split_files = {r["source_filename"] for r in by_utr["SPLIT99"]["excel_transactions"]}
    assert split_files == {"ledger_jan.csv", "ledger_feb.xlsx"}
    assert any("Date differs" in n for n in by_utr["MISMATCH01"]["notes"])

    # Verify CSV export includes Ledger Source Files & Bank Source Files
    gen_csv = client.post(f"/api/v1/reports/{sid}/generate", json={"format": "csv", "scope": "all"})
    assert gen_csv.status_code == 200
    rep_id = gen_csv.json()["data"]["report_id"]
    csv_bytes = client.get(f"/api/v1/reports/{rep_id}/download?session_id={sid}").content
    rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
    assert "Ledger Source Files" in rows[0]
    assert "Bank Source Files" in rows[0]

    # Verify XLSX export includes all records
    gen_xlsx = client.post(f"/api/v1/reports/{sid}/generate", json={"format": "xlsx", "scope": "all"})
    assert gen_xlsx.status_code == 200
    xlsx_id = gen_xlsx.json()["data"]["report_id"]
    xlsx_bytes = client.get(f"/api/v1/reports/{xlsx_id}/download?session_id={sid}").content
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    assert wb["Matched"].max_row == 3  # header + 2 matched
    assert wb["Mismatches"].max_row == 2  # header + 1 mismatch
    assert wb["Missing"].max_row == 3  # header + 2 missing
    wb.close()

    client.delete(f"/api/v1/reconciliation/{sid}")


def test_validation_rejects_corrupted_and_unsupported_without_breaking_valid() -> None:
    session_store.clear_all()
    sid, ex_valid = _upload("valid.csv", b"UTR,Amount\nOK1,10.00\n", "text/csv", "excel")
    bad_ext = client.post(
        "/api/v1/files/upload",
        data={"session_id": sid, "expected_category": "excel"},
        files={"file": ("malware.exe", io.BytesIO(b"MZ123"), "application/octet-stream")},
    )
    assert bad_ext.status_code == 415

    bad_pdf = client.post(
        "/api/v1/files/upload",
        data={"session_id": sid, "expected_category": "pdf"},
        files={"file": ("corrupt.pdf", io.BytesIO(b"NOTPDF"), "application/pdf")},
    )
    assert bad_pdf.status_code == 400

    # Valid file remains usable in the session
    ext = client.post("/api/v1/extraction/excel", json={"file_id": ex_valid, "limit": 10})
    assert ext.status_code == 200
    assert ext.json()["data"]["total_rows"] == 1
    client.delete(f"/api/v1/reconciliation/{sid}")
