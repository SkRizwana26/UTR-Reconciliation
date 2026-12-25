"""Financial accuracy matrix (A-J), 6-sheet Excel/multi-page PDF report tests, and 100-10K benchmarks."""

from decimal import Decimal
import io
import time
import tracemalloc

from fastapi.testclient import TestClient
import openpyxl
import pymupdf

from app.main import app
from app.reconciliation.engine import ReconciliationOptions, reconcile_transactions
from app.reporting.exporter import generate_reconciliation_report
from app.schemas.reports import ReportFormat, ReportScope

client = TestClient(app)


def test_financial_accuracy_matrix_a_through_j():
    excel_rows = [
        # A. Exact match: 5000.00 vs 5000.00
        {"_row_number": 2, "UTR": "CASE_A_EXACT", "Amount": "₹5,000.00"},
        # B. Positive amount mismatch: PDF 2500 - Excel 2000 = +500.00
        {"_row_number": 3, "UTR": "CASE_B_POS_DIFF", "Amount": "₹2,000.00"},
        # C. Negative variance: PDF 2500 - Excel 3000 = -500.00
        {"_row_number": 4, "UTR": "CASE_C_NEG_DIFF", "Amount": "₹3,000.00"},
        # E. Missing in PDF
        {"_row_number": 5, "UTR": "CASE_E_ONLY_EXCEL", "Amount": "1200.00"},
        # F. Decimal precision: 1000.20 - 1000.10 = 0.10
        {"_row_number": 6, "UTR": "CASE_F_DECIMAL", "Amount": "₹1000.10"},
        # G. Partial payments: 2000 + 3000 = 5000
        {"_row_number": 7, "UTR": "CASE_G_PARTIAL", "Amount": "2000.00"},
        {"_row_number": 8, "UTR": "CASE_G_PARTIAL", "Amount": "3000.00"},
        # H. Duplicate UTR in Excel
        {"_row_number": 9, "UTR": "CASE_H_DUP", "Amount": "400.00"},
        {"_row_number": 10, "UTR": "CASE_H_DUP", "Amount": "400.00"},
        # I. Invalid amount (must never become zero)
        {"_row_number": 11, "UTR": "CASE_I_INVALID", "Amount": "NOT_A_NUMBER"},
        # J. Long UTR with leading zeros
        {"_row_number": 12, "UTR": "00001234567890ABCDEF1234", "Amount": "750.25"},
    ]
    pdf_rows = [
        {"_row_number": 1, "Ref": "CASE_A_EXACT", "Credit": "5000.00"},
        {"_row_number": 2, "Ref": "CASE_B_POS_DIFF", "Credit": "2500.00"},
        {"_row_number": 3, "Ref": "CASE_C_NEG_DIFF", "Credit": "2500.00"},
        # D. Missing in Excel
        {"_row_number": 4, "Ref": "CASE_D_ONLY_PDF", "Credit": "900.00"},
        {"_row_number": 5, "Ref": "CASE_F_DECIMAL", "Credit": "1000.20"},
        {"_row_number": 6, "Ref": "CASE_G_PARTIAL", "Credit": "5000.00"},
        {"_row_number": 7, "Ref": "00001234567890ABCDEF1234", "Credit": "750.25"},
    ]

    result = reconcile_transactions(
        excel_rows=excel_rows,
        pdf_rows=pdf_rows,
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="Ref",
        pdf_amount_column="Credit",
        options=ReconciliationOptions(aggregate_partial_payments=True),
    )

    by_utr = {g.utr_number: g for g in result.transactions}
    # A (underscores stripped during UTR normalization)
    assert by_utr["CASEAEXACT"].status == "MATCHED"
    assert by_utr["CASEAEXACT"].difference == Decimal("0.00")
    # B
    assert by_utr["CASEBPOSDIFF"].status == "AMOUNT_MISMATCH"
    assert by_utr["CASEBPOSDIFF"].difference == Decimal("500.00")
    assert by_utr["CASEBPOSDIFF"].absolute_difference == Decimal("500.00")
    # C
    assert by_utr["CASECNEGDIFF"].status == "AMOUNT_MISMATCH"
    assert by_utr["CASECNEGDIFF"].difference == Decimal("-500.00")
    assert by_utr["CASECNEGDIFF"].absolute_difference == Decimal("500.00")
    # D & E
    assert by_utr["CASEDONLYPDF"].status == "MISSING_IN_EXCEL"
    assert by_utr["CASEEONLYEXCEL"].status == "MISSING_IN_PDF"
    # F
    assert by_utr["CASEFDECIMAL"].difference == Decimal("0.10")
    # G
    assert by_utr["CASEGPARTIAL"].status == "MATCHED"
    assert by_utr["CASEGPARTIAL"].is_partial_payment is True
    assert len(by_utr["CASEGPARTIAL"].excel_transactions) == 2
    # H
    assert by_utr["CASEHDUP"].is_duplicate_in_excel is True
    assert by_utr["CASEHDUP"].excel_count == 2
    # I
    assert "CASEIINVALID" not in by_utr
    assert result.summary.invalid_excel_records == 1
    assert result.invalid_excel_rows[0].amount is None
    # J
    assert by_utr["00001234567890ABCDEF1234"].status == "MATCHED"

    # Cross-check summary metrics against row-level results
    s = result.summary
    assert s.matched_count == sum(1 for g in result.transactions if g.status == "MATCHED")
    assert s.amount_mismatch_count == sum(1 for g in result.transactions if g.status == "AMOUNT_MISMATCH")
    assert s.missing_in_excel_count == sum(1 for g in result.transactions if g.status == "MISSING_IN_EXCEL")
    assert s.missing_in_pdf_count == sum(1 for g in result.transactions if g.status == "MISSING_IN_PDF")
    assert s.net_variance == sum(
        (g.difference or Decimal("0"))
        for g in result.transactions
        if g.status in {"MATCHED", "AMOUNT_MISMATCH"}
    )


def test_six_sheet_xlsx_and_multipage_pdf_reports_and_auth_check():
    excel_rows = [
        {"_row_number": i + 2, "UTR": f"UTR{i:05d}", "Amount": "1000.10" if i % 3 else "2000.00"}
        for i in range(90)
    ]
    excel_rows.append({"_row_number": 92, "UTR": "PART001", "Amount": "2000.00"})
    excel_rows.append({"_row_number": 93, "UTR": "PART001", "Amount": "3000.00"})
    pdf_rows = [
        {"_row_number": i + 1, "Ref": f"UTR{i:05d}", "Credit": "1000.10" if i % 3 else "2050.00"}
        for i in range(85)
    ]
    pdf_rows.append({"_row_number": 86, "Ref": "ONLYPDF01", "Credit": "999.99"})
    pdf_rows.append({"_row_number": 87, "Ref": "PART001", "Credit": "5000.00"})

    result = reconcile_transactions(
        excel_rows=excel_rows,
        pdf_rows=pdf_rows,
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="Ref",
        pdf_amount_column="Credit",
    )

    job_id = "11111111111111111111111111111111"
    xlsx_rep = generate_reconciliation_report(
        job_id=job_id,
        result=result,
        fmt=ReportFormat.XLSX,
        scope=ReportScope.ALL,
        include_matched=True,
        include_discrepancies=True,
        excel_filename="ledger.xlsx",
        pdf_filename="statement.pdf",
    )
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_rep.content))
    assert wb.sheetnames == [
        "Summary",
        "Matched",
        "Mismatches",
        "Missing",
        "Duplicates",
        "Partial Payments",
    ]
    assert wb["Matched"].freeze_panes == "A2"
    assert wb["Mismatches"].auto_filter.ref is not None
    assert len(wb["Mismatches"].conditional_formatting) >= 1

    # Verify ONLY Column A has status-based fill colors; Columns B+ have NO fill.
    def _assert_col_a_only_fill(ws, expected_col_a_rgb: str | None = None):
        if ws.max_row < 2:
            return
        for r_idx in range(2, ws.max_row + 1):
            col_a = ws.cell(row=r_idx, column=1)
            assert col_a.fill.fill_type == "solid"
            if expected_col_a_rgb:
                assert col_a.fill.start_color.rgb.endswith(expected_col_a_rgb)
            for c_idx in range(2, ws.max_column + 1):
                cell = ws.cell(row=r_idx, column=c_idx)
                assert cell.fill.fill_type in (None, "none"), (
                    f"{ws.title}!{cell.coordinate} unexpectedly has fill {cell.fill.fill_type}"
                )
        for cf in ws.conditional_formatting:
            sqref = str(cf.sqref)
            assert sqref.startswith("A"), f"{ws.title} conditional formatting targets {sqref}, expected Column A only"

    _assert_col_a_only_fill(wb["Matched"], "DCFCE7")
    _assert_col_a_only_fill(wb["Mismatches"], "FEE2E2")
    _assert_col_a_only_fill(wb["Missing"], "FEF3C7")
    _assert_col_a_only_fill(wb["Partial Payments"])

    # Verify Summary sheet has no status fill on column B
    for r_idx in range(4, wb["Summary"].max_row + 1):
        assert wb["Summary"].cell(row=r_idx, column=2).fill.fill_type in (None, "none")

    wb.close()

    pdf_rep = generate_reconciliation_report(
        job_id=job_id,
        result=result,
        fmt=ReportFormat.PDF,
        scope=ReportScope.ALL,
        include_matched=True,
        include_discrepancies=True,
        excel_filename="ledger.xlsx",
        pdf_filename="statement.pdf",
    )
    doc = pymupdf.open(stream=pdf_rep.content, filetype="pdf")
    assert doc.page_count >= 2
    full_text = "\n".join(p.get_text("text") for p in doc)
    assert "SECTION 1 - AMOUNT MISMATCH RECORDS" in full_text
    assert "SECTION 2 - MISSING TRANSACTION RECORDS" in full_text
    assert "SECTION 3 - MATCHED TRANSACTIONS" in full_text
    assert "SECTION 5 - SUMMARY" in full_text
    assert (
        full_text.index("SECTION 1 - AMOUNT MISMATCH RECORDS")
        < full_text.index("SECTION 2 - MISSING TRANSACTION RECORDS")
        < full_text.index("SECTION 3 - MATCHED TRANSACTIONS")
        < full_text.index("SECTION 5 - SUMMARY")
    )
    assert "Executive Summary" not in full_text
    assert "Financial Variance" not in full_text
    assert "Partial Payments" not in full_text
    assert "Duplicate Records" not in full_text
    assert "Page 1 of" in full_text
    doc.close()

    # Wrong session_id rejected with 400 SECURITY_VIOLATION
    wrong_sid = "22222222222222222222222222222222"
    denied = client.get(f"/api/v1/reports/{xlsx_rep.report_id}/download?session_id={wrong_sid}")
    assert denied.status_code == 400
    assert denied.json()["error"]["code"] == "SECURITY_VIOLATION"

    # Matching session_id succeeds
    allowed = client.get(f"/api/v1/reports/{xlsx_rep.report_id}/download?session_id={job_id}")
    assert allowed.status_code == 200
    assert len(allowed.content) == len(xlsx_rep.content)


def test_total_discrepancy_amount_formula_and_edge_cases():
    """Verify Total Discrepancy Amount = sum(ABS(PDF - Excel) mismatches) + sum(missing amounts)."""
    # 1. Exact prompt example: Expected = 250 + 1500 + 2000 = 3750.00
    res_example = reconcile_transactions(
        excel_rows=[
            {"_row_number": 2, "UTR": "UTR001", "Amount": "5000.00"},
            {"_row_number": 3, "UTR": "UTR002", "Amount": "1500.00"},
            {"_row_number": 4, "UTR": "UTR004", "Amount": "3000.00"},
        ],
        pdf_rows=[
            {"_row_number": 1, "UTR": "UTR001", "Amount": "5250.00"},
            {"_row_number": 2, "UTR": "UTR003", "Amount": "2000.00"},
            {"_row_number": 3, "UTR": "UTR004", "Amount": "3000.00"},
        ],
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="UTR",
        pdf_amount_column="Amount",
    )
    assert res_example.summary.total_absolute_discrepancy == Decimal("3750.00")

    # 2. Only amount mismatches (positive and negative variances)
    res_mis = reconcile_transactions(
        excel_rows=[
            {"_row_number": 2, "UTR": "M1", "Amount": "1000.00"},
            {"_row_number": 3, "UTR": "M2", "Amount": "2000.00"},
        ],
        pdf_rows=[
            {"_row_number": 1, "UTR": "M1", "Amount": "1200.00"},
            {"_row_number": 2, "UTR": "M2", "Amount": "1700.00"},
        ],
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="UTR",
        pdf_amount_column="Amount",
    )
    assert res_mis.summary.total_absolute_discrepancy == Decimal("500.00")

    # 3. Only missing transactions
    res_miss = reconcile_transactions(
        excel_rows=[{"_row_number": 2, "UTR": "EX1", "Amount": "800.00"}],
        pdf_rows=[{"_row_number": 1, "UTR": "PD1", "Amount": "1200.00"}],
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="UTR",
        pdf_amount_column="Amount",
    )
    assert res_miss.summary.total_absolute_discrepancy == Decimal("2000.00")

    # 4. All matched (including zero amount) -> 0.00
    res_all_match = reconcile_transactions(
        excel_rows=[
            {"_row_number": 2, "UTR": "OK1", "Amount": "4500.00"},
            {"_row_number": 3, "UTR": "OK2", "Amount": "0.00"},
        ],
        pdf_rows=[
            {"_row_number": 1, "UTR": "OK1", "Amount": "4500.00"},
            {"_row_number": 2, "UTR": "OK2", "Amount": "0.00"},
        ],
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="UTR",
        pdf_amount_column="Amount",
    )
    assert res_all_match.summary.total_absolute_discrepancy == Decimal("0.00")

    # 5. Duplicate UTRs aggregated without double-counting
    res_dup = reconcile_transactions(
        excel_rows=[
            {"_row_number": 2, "UTR": "DUP1", "Amount": "2000.00"},
            {"_row_number": 3, "UTR": "DUP1", "Amount": "3000.00"},
        ],
        pdf_rows=[
            {"_row_number": 1, "UTR": "DUP1", "Amount": "5200.00"},
        ],
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="UTR",
        pdf_amount_column="Amount",
    )
    assert res_dup.summary.total_absolute_discrepancy == Decimal("200.00")


def test_performance_benchmarks_100_1k_5k_10k():
    for size in (100, 1000, 5000, 10000):
        excel_rows = [
            {
                "_row_number": i + 2,
                "UTR": f"0000UTR{i:08d}",
                "Amount": "1000.10" if i % 10 != 0 else "2000.20",
            }
            for i in range(size)
        ]
        pdf_rows = [
            {
                "_row_number": i + 1,
                "Ref": f"0000UTR{i:08d}",
                "Credit": "1000.10" if i % 10 != 0 else "2000.25",
            }
            for i in range(size)
        ]

        tracemalloc.start()
        t0 = time.perf_counter()
        res = reconcile_transactions(
            excel_rows=excel_rows,
            pdf_rows=pdf_rows,
            excel_utr_column="UTR",
            excel_amount_column="Amount",
            pdf_utr_column="Ref",
            pdf_amount_column="Credit",
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _curr, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        peak_mb = peak_bytes / (1024 * 1024)
        assert res.summary.total_reconciled_groups == size
        print(f"\nBENCHMARK_{size}: elapsed_ms={elapsed_ms:.2f} peak_mb={peak_mb:.2f}")
