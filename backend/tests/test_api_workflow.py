"""End-to-end API integration tests and 10,000-record performance benchmark."""

from decimal import Decimal
import io
from pathlib import Path
import time

from fastapi.testclient import TestClient
import openpyxl
import pymupdf

from app.core.config import get_settings
from app.main import app
from app.reconciliation.engine import ReconciliationOptions, reconcile_transactions
from app.services.session_store import session_store

client = TestClient(app)


def _build_excel_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Settlements"
    ws.append(["UTR Number", "Transaction Amount", "Date", "Description"])
    ws.append(["0001234567890001", "₹1,000.10", "2026-12-01", "Vendor Alpha"])
    ws.append(["HDFC-2026-0002", "₹2,000.20", "2026-12-02", "Vendor Beta"])
    ws.append(["SBIN20260003", "500.00", "2026-12-03", "Missing in PDF"])
    ws.append(["PARTIAL999", "2000.00", "2026-12-04", "Part 1"])
    ws.append(["PARTIAL999", "3000.00", "2026-12-04", "Part 2"])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _build_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    table = [
        ["Date", "UTR No", "Credit", "Remarks"],
        ["2026-12-01", "0001234567890001", "1000.10", "Alpha"],
        ["2026-12-02", "HDFC20260002", "2050.20", "Beta variance"],
        ["2026-12-03", "ICIC20260004", "750.00", "Only in PDF"],
        ["2026-12-04", "PARTIAL999", "5000.00", "Consolidated"],
    ]
    col_x = [40, 120, 290, 390, 560]
    row_h = 28
    for r_idx, row in enumerate(table):
        y0 = 80 + r_idx * row_h
        for c_idx, cell in enumerate(row):
            x0, x1 = col_x[c_idx], col_x[c_idx + 1]
            page.draw_rect(pymupdf.Rect(x0, y0, x1, y0 + row_h), color=(0, 0, 0), width=0.8)
            page.insert_text((x0 + 5, y0 + 18), cell, fontsize=9)
    data = doc.tobytes()
    doc.close()
    return data


def test_full_api_workflow_and_temp_cleanup():
    session_store.clear_all()
    settings = get_settings()

    # 1. Upload Excel
    ex_resp = client.post(
        "/api/v1/files/upload",
        files={
            "file": (
                "ledger.xlsx",
                io.BytesIO(_build_excel_bytes()),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert ex_resp.status_code == 201
    ex_data = ex_resp.json()["data"]
    excel_id = ex_data["file_id"]
    session_id = ex_data["session_id"]

    # Never leak filesystem temp path in API responses
    assert str(settings.resolved_temp_dir) not in str(ex_data)

    # 2. Upload PDF into same session
    pdf_resp = client.post(
        "/api/v1/files/upload",
        data={"session_id": session_id},
        files={"file": ("bank.pdf", io.BytesIO(_build_pdf_bytes()), "application/pdf")},
    )
    assert pdf_resp.status_code == 201
    pdf_id = pdf_resp.json()["data"]["file_id"]

    # Confirm temp files exist before cleanup
    ex_entry = session_store.get_file(excel_id, settings)
    pdf_entry = session_store.get_file(pdf_id, settings)
    assert ex_entry.temp_path.exists()
    assert pdf_entry.temp_path.exists()
    temp_dir = Path(ex_entry.temp_path).parent

    # 3. Extract Excel
    ext_ex = client.post(
        "/api/v1/extraction/excel",
        json={"file_id": excel_id, "sheet_name": "Settlements", "limit": 10},
    )
    assert ext_ex.status_code == 200
    assert ext_ex.json()["data"]["total_rows"] == 5
    assert ext_ex.json()["data"]["sheet_names"] == ["Settlements"]

    # 4. Extract PDF
    ext_pdf = client.post(
        "/api/v1/extraction/pdf",
        json={"file_id": pdf_id, "limit": 10},
    )
    assert ext_pdf.status_code == 200
    assert ext_pdf.json()["data"]["total_rows"] == 4

    # 5. Preview reconciliation
    preview = client.post(
        "/api/v1/reconciliation/preview",
        json={
            "session_id": session_id,
            "excel_file_id": excel_id,
            "pdf_file_id": pdf_id,
        },
    )
    assert preview.status_code == 200
    assert preview.json()["data"]["summary"]["matched_count"] == 2

    # 6. Run reconciliation with immediate source file cleanup
    run = client.post(
        "/api/v1/reconciliation/run",
        json={
            "session_id": session_id,
            "excel_file_id": excel_id,
            "pdf_file_id": pdf_id,
            "job_name": "December Audit",
            "cleanup_source_files": True,
        },
    )
    assert run.status_code == 200
    run_summary = run.json()["data"]["summary"]
    assert run_summary["matched_count"] == 2
    assert run_summary["amount_mismatch_count"] == 1
    assert run_summary["missing_in_excel_count"] == 1
    assert run_summary["missing_in_pdf_count"] == 1
    assert run_summary["partial_payment_match_count"] == 1
    assert run_summary["total_excel_amount"] == "8500.30"
    assert run_summary["total_pdf_amount"] == "8800.30"
    assert run_summary["net_variance"] == "300.00"
    assert not temp_dir.exists()  # Source temp files wiped immediately

    # 7. Session detail & summary endpoints
    sess_resp = client.get(f"/api/v1/reconciliation/{session_id}")
    assert sess_resp.status_code == 200
    assert sess_resp.json()["data"]["job_name"] == "December Audit"

    sum_resp = client.get(f"/api/v1/reconciliation/{session_id}/summary")
    assert sum_resp.status_code == 200
    assert sum_resp.json()["data"]["net_variance"] == "300.00"

    # 8. Transactions filtering, search, pagination
    all_tx = client.get(f"/api/v1/reconciliation/{session_id}/transactions?limit=2&offset=0")
    assert all_tx.status_code == 200
    assert all_tx.json()["data"]["total"] == 5
    assert len(all_tx.json()["data"]["items"]) == 2

    mismatch_tx = client.get(
        f"/api/v1/reconciliation/{session_id}/transactions?status=AMOUNT_MISMATCH"
    )
    assert mismatch_tx.status_code == 200
    assert mismatch_tx.json()["data"]["total"] == 1
    assert mismatch_tx.json()["data"]["items"][0]["difference"] == "50.00"

    search_tx = client.get(f"/api/v1/reconciliation/{session_id}/transactions?q=000123456789")
    assert search_tx.status_code == 200
    assert search_tx.json()["data"]["total"] == 1

    # 9. Duplicates endpoint
    dups = client.get(f"/api/v1/reconciliation/{session_id}/duplicates")
    assert dups.status_code == 200
    assert dups.json()["data"]["total"] == 1
    assert dups.json()["data"]["items"][0]["utr_number"] == "PARTIAL999"

    # 10. History reflects active session with filenames and counts
    hist = client.get("/api/v1/reconciliation/history")
    assert hist.status_code == 200
    assert hist.json()["data"]["total"] == 1
    hist_item = hist.json()["data"]["items"][0]
    assert hist_item["excel_filename"] == "ledger.xlsx"
    assert hist_item["pdf_filename"] == "bank.pdf"
    assert hist_item["matched_count"] == 2
    assert hist_item["mismatched_count"] == 1
    assert hist_item["missing_count"] == 2

    # 10b. Generate and download real XLSX, CSV, and PDF reports
    for fmt in ("xlsx", "csv", "pdf"):
        gen = client.post(
            f"/api/v1/reports/{session_id}/generate",
            json={"format": fmt, "scope": "all"},
        )
        assert gen.status_code == 200
        rep_id = gen.json()["data"]["report_id"]
        dl = client.get(f"/api/v1/reports/{rep_id}/download")
        assert dl.status_code == 200
        assert len(dl.content) > 50

    reps = client.get("/api/v1/reports")
    assert reps.status_code == 200
    assert reps.json()["data"]["total"] >= 3

    # 11. Delete session completely
    deleted = client.delete(f"/api/v1/reconciliation/{session_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/reconciliation/{session_id}").status_code == 404


def test_benchmark_10000_records():
    """Benchmark reconciling 10,000 Excel and 10,000 PDF records with exact Decimal math."""
    excel_rows = [
        {
            "_row_number": i + 2,
            "UTR": f"0000UTR{i:08d}",
            "Amount": "1000.10" if i % 10 != 0 else "2000.20",
        }
        for i in range(10000)
    ]
    pdf_rows = [
        {
            "_row_number": i + 1,
            "Ref": f"0000UTR{i:08d}",
            "Credit": "1000.10" if i % 10 != 0 else "2000.25",
        }
        for i in range(10000)
    ]

    t0 = time.perf_counter()
    res = reconcile_transactions(
        excel_rows=excel_rows,
        pdf_rows=pdf_rows,
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="Ref",
        pdf_amount_column="Credit",
        options=ReconciliationOptions(),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert res.summary.matched_count == 9000
    assert res.summary.amount_mismatch_count == 1000
    assert res.summary.net_variance == Decimal("50.00")
    assert res.summary.total_absolute_discrepancy == Decimal("50.00")
    print(f"\nBENCHMARK_10K_ELAPSED_MS={elapsed_ms:.2f}")
