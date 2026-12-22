"""Regression tests for coordinate-based PDF extraction, Missing RRN handling, and Net Variance."""

from decimal import Decimal
from pathlib import Path

import pymupdf
import pytest

from app.parsers.excel_parser import ExcelParser
from app.parsers.pdf_parser import BankPDFParser
from app.reconciliation.engine import reconcile_transactions
from app.reporting.exporter import _build_csv, _build_pdf, _build_xlsx
from app.schemas.reports import ReportScope


def _create_table_pdf(
    path: Path,
    pages_rows: list[list[tuple[str, str, str, str, str]]],
) -> None:
    """Create a digital multi-page bank statement PDF with explicit column positions."""
    doc = pymupdf.open()
    headers = [("TXN DT", 40), ("PAYER", 130), ("RRN", 270), ("TXN AMT", 390), ("REMARKS", 490)]

    for page_idx, rows in enumerate(pages_rows, start=1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((40, 35), "Test Bank UPI Statement", fontsize=12)
        y = 70
        for label, x in headers:
            page.insert_text((x, y), label, fontsize=9, fontname="hebo")
        y += 22
        for txn_dt, payer, rrn, amt, remarks in rows:
            page.insert_text((40, y), txn_dt, fontsize=8.5)
            if payer:
                page.insert_text((130, y), payer, fontsize=8.5)
            if rrn:
                page.insert_text((270, y), rrn, fontsize=8.5)
            page.insert_text((390, y), amt, fontsize=8.5)
            if remarks:
                page.insert_text((490, y), remarks, fontsize=8.5)
            y += 18
        page.insert_text((40, 810), f"Page {page_idx} of {len(pages_rows)}", fontsize=8)

    doc.save(path)
    doc.close()


def test_net_variance_matched_utrs_only_user_case() -> None:
    """Net Variance must equal sum(PDF - Excel) for matched UTRs present in BOTH datasets only."""
    excel_rows = [
        {"_row_number": 1, "UTR": "UTR001", "Amount": "5000", "Date": "17-12-2026"},
        {"_row_number": 2, "UTR": "UTR002", "Amount": "2000", "Date": "17-12-2026"},
        {"_row_number": 3, "UTR": "UTR003", "Amount": "3000", "Date": "17-12-2026"},
        {"_row_number": 4, "UTR": "UTR004", "Amount": "1500", "Date": "17-12-2026"},
    ]
    pdf_rows = [
        {"_row_number": 1, "RRN": "UTR001", "TXN AMT": "5500", "TXN DT": "17-12-2026"},
        {"_row_number": 2, "RRN": "UTR002", "TXN AMT": "1800", "TXN DT": "17-12-2026"},
        {"_row_number": 3, "RRN": "UTR003", "TXN AMT": "3000", "TXN DT": "17-12-2026"},
        {"_row_number": 4, "RRN": "UTR005", "TXN AMT": "6000", "TXN DT": "17-12-2026"},
    ]

    result = reconcile_transactions(
        excel_rows=excel_rows,
        pdf_rows=pdf_rows,
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        excel_date_column="Date",
        pdf_utr_column="RRN",
        pdf_amount_column="TXN AMT",
        pdf_date_column="TXN DT",
    )

    s = result.summary
    assert s.matched_count == 1
    assert s.amount_mismatch_count == 2
    assert s.matched_count + s.amount_mismatch_count == 3  # 3 UTRs present in both
    assert s.missing_in_excel_count == 1  # UTR005
    assert s.missing_in_pdf_count == 1  # UTR004
    assert s.net_variance == Decimal("300.00")  # +500 - 200 + 0 = +300


def test_pdf_all_valid_rrns_and_missing_rrns_not_merged(tmp_path: Path) -> None:
    """Test PDF with all valid RRNs, PDF with multiple missing RRNs, and exports."""
    valid_pdf = tmp_path / "all_valid.pdf"
    _create_table_pdf(
        valid_pdf,
        [
            [
                ("17-12-2026", "Alice", "123456789012", "1,000.00", "UPI"),
                ("17-12-2026", "Bob", "234567890123", "2,500.00", "UPI"),
            ],
            [
                ("18-12-2026", "Charlie", "345678901234", "3,500.00", "UPI"),
            ],
        ],
    )
    res_valid = BankPDFParser().parse(valid_pdf)
    assert res_valid.total_rows == 3
    assert sum(p.valid_rrn_count for p in res_valid.pages) == 3
    assert sum(p.missing_rrn_count for p in res_valid.pages) == 0

    missing_pdf = tmp_path / "with_missing_rrn.pdf"
    _create_table_pdf(
        missing_pdf,
        [
            [
                ("17-12-2026", "Alice", "123456789012", "1,000.00", "UPI"),
                ("17-12-2026", "NoRRN-1", "", "500.00", "UPI"),
                ("17-12-2026", "NoRRN-2", "", "750.00", "UPI"),
            ]
        ],
    )
    res_missing = BankPDFParser().parse(missing_pdf)
    assert res_missing.total_rows == 3
    assert res_missing.pages[0].extracted_count == 3
    assert res_missing.pages[0].valid_rrn_count == 1
    assert res_missing.pages[0].missing_rrn_count == 2

    excel_rows = [
        {"_row_number": 1, "UTR": "123456789012", "Amount": "1000.00", "Date": "17-12-2026"},
    ]
    rec = reconcile_transactions(
        excel_rows=excel_rows,
        pdf_rows=res_missing.rows,
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        excel_date_column="Date",
        pdf_utr_column=res_missing.suggested_utr_column or "RRN",
        pdf_amount_column=res_missing.suggested_amount_column or "TXN AMT",
        pdf_date_column=res_missing.suggested_date_column,
    )
    assert rec.summary.matched_count == 1
    assert rec.summary.missing_rrn_count == 2
    missing_groups = [g for g in rec.transactions if g.status == "MISSING_RRN"]
    assert len(missing_groups) == 2
    assert {g.pdf_amount for g in missing_groups} == {Decimal("500.00"), Decimal("750.00")}

    # Exports must include MISSING_RRN records without error
    csv_bytes = _build_csv(rec, scope=ReportScope.ALL, include_matched=True, include_discrepancies=True)
    assert b"MISSING_RRN" in csv_bytes
    xlsx_bytes = _build_xlsx(
        job_id="test_missing_rrn",
        result=rec,
        title="Test Report",
        excel_filename="ledger.csv",
        pdf_filename="with_missing_rrn.pdf",
        reconciliation_date="2026-12-22",
    )
    assert len(xlsx_bytes) > 0
    pdf_bytes = _build_pdf(
        job_id="test_missing_rrn",
        result=rec,
        title="Test Report",
        excel_filename="ledger.csv",
        pdf_filename="with_missing_rrn.pdf",
        reconciliation_date="2026-12-22",
    )
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as out_pdf:
        pdf_text = "\n".join(page.get_text("text") for page in out_pdf)
    assert "Missing RRN" in pdf_text
    assert "SECTION 2 - MISSING TRANSACTION RECORDS" in pdf_text


def test_multiple_uploaded_pdfs_consolidated(tmp_path: Path) -> None:
    """Multiple uploaded PDFs must combine cleanly and retain source filenames."""
    pdf1 = tmp_path / "bank_part1.pdf"
    pdf2 = tmp_path / "bank_part2.pdf"
    _create_table_pdf(pdf1, [[("17-12-2026", "Alice", "111122223333", "400.00", "UPI")]])
    _create_table_pdf(pdf2, [[("18-12-2026", "Bob", "444455556666", "600.00", "UPI")]])

    p1 = BankPDFParser().parse(pdf1)
    p2 = BankPDFParser().parse(pdf2)
    for r in p1.rows:
        r["_source_filename"] = "bank_part1.pdf"
    for r in p2.rows:
        r["_source_filename"] = "bank_part2.pdf"

    excel_rows = [
        {"_row_number": 1, "_source_filename": "ledger.csv", "UTR": "111122223333", "Amount": "400.00", "Date": "17-12-2026"},
        {"_row_number": 2, "_source_filename": "ledger.csv", "UTR": "444455556666", "Amount": "550.00", "Date": "18-12-2026"},
    ]
    rec = reconcile_transactions(
        excel_rows=excel_rows,
        pdf_rows=p1.rows + p2.rows,
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        excel_date_column="Date",
        pdf_utr_column="RRN",
        pdf_amount_column="TXN AMT",
        pdf_date_column="TXN DT",
    )
    assert rec.summary.total_pdf_records == 2
    assert rec.summary.matched_count == 1
    assert rec.summary.amount_mismatch_count == 1
    assert rec.summary.net_variance == Decimal("50.00")


def test_supplied_union_bank_pdf_mandatory_regression() -> None:
    """Mandatory regression test on supplied 17-12-26---msdhatri union bank.pdf (217 total, 216 valid, 1 missing)."""
    sample_pdf = Path(r"C:\Users\DELL\Downloads\17-12-26---msdhatri union bank.pdf")
    if not sample_pdf.exists():
        pytest.skip("Supplied local sample PDF not present in this environment")

    res = BankPDFParser().parse(sample_pdf)
    assert res.total_rows == 217
    assert sum(p.extracted_count for p in res.pages) == 217
    assert sum(p.valid_rrn_count for p in res.pages) == 216
    assert sum(p.missing_rrn_count for p in res.pages) == 1

    csv1 = Path(r"C:\Users\DELL\Downloads\17-12-26 msdhatri naxpe.csv")
    csv2 = Path(r"C:\Users\DELL\Downloads\18-12-26 msdhatri naxpe.csv")
    if csv1.exists() and csv2.exists():
        ex1 = ExcelParser().parse(csv1)
        ex2 = ExcelParser().parse(csv2)
        for r in ex1.rows:
            r["_source_filename"] = csv1.name
        for r in ex2.rows:
            r["_source_filename"] = csv2.name
        for r in res.rows:
            r["_source_filename"] = sample_pdf.name

        rec = reconcile_transactions(
            excel_rows=ex1.rows + ex2.rows,
            pdf_rows=res.rows,
            excel_utr_column=ex1.suggested_utr_column or "UTR",
            excel_amount_column=ex1.suggested_amount_column or "Amount",
            excel_date_column=ex1.suggested_date_column,
            pdf_utr_column=res.suggested_utr_column or "RRN",
            pdf_amount_column=res.suggested_amount_column or "TXN AMT",
            pdf_date_column=res.suggested_date_column,
        )
        assert rec.summary.total_pdf_records == 217
        assert rec.summary.missing_rrn_count == 1
        # Verify Net Variance equals sum of (pdf_amount - excel_amount) for matched+mismatched UTRs only
        expected_nv = sum(
            (g.difference or Decimal("0"))
            for g in rec.transactions
            if g.status in {"MATCHED", "AMOUNT_MISMATCH"}
        )
        assert rec.summary.net_variance == expected_nv
