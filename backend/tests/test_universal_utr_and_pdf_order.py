"""Comprehensive tests for universal 12-digit UTR extraction and ordered PDF reconciliation reports."""

from decimal import Decimal
from pathlib import Path

import openpyxl
import pymupdf

from app.parsers.excel_parser import ExcelParser
from app.parsers.pdf_parser import BankPDFParser
from app.reconciliation.engine import ReconciliationOptions, reconcile_transactions
from app.reporting.exporter import generate_reconciliation_report
from app.schemas.reports import ReportFormat, ReportScope
from app.utils.normalization import detect_utr_column, extract_universal_utr


def test_universal_12_digit_utr_narration_formats() -> None:
    """Extract 12-digit UTRs across UPI-CR/DR, IMPS, NEFT, RTGS, leading zeros, and exclusions."""
    cases = [
        ("UPI-CR/854147160007/9966133755@ybl", "854147160007", True, False),
        ("UPI/854147160007/Transaction", "854147160007", True, False),
        ("IMPS/854147160007/Payment", "854147160007", True, False),
        ("IMPS/P2A/004147160007/Vendor", "004147160007", True, False),
        ("NEFT/854147160007/Transfer", "854147160007", True, False),
        ("BY TRANSFER-NEFT*SBIN0001234*000123456789*ACME", "000123456789", True, False),
        ("RTGS/854147160007/Transfer", "854147160007", True, False),
        ("RTGS:009876543210:SETTLEMENT", "009876543210", True, False),
        ("UPI-DR/854147160007/Reference", "854147160007", True, False),
        # Mobile & account exclusion alongside valid UTR
        ("UPI-CR/854147160007/MOB 919876543210/919966133755@ybl", "854147160007", True, False),
        ("NEFT/000012345678/AC 998877665544/Supplier", "000012345678", True, False),
        # Spaced/hyphenated 12-digit standalone
        ("0041 4716 0007", "004147160007", True, False),
        # Ambiguous multiple candidates (flagged, never silently picked)
        ("TXN 111122223333 / 444455556666 PAYMENT", None, False, True),
        # No valid UTR in narration -> Missing RRN
        ("CASH DEPOSIT BRANCH", None, False, False),
        ("UPI/CHARGES/DEC", None, False, False),
        ("MOB 919876543210", None, False, False),
    ]
    for raw, expected_utr, expected_valid, expected_ambiguous in cases:
        res = extract_universal_utr(raw)
        assert res.valid is expected_valid, f"Failed valid for {raw}: {res}"
        assert res.normalized == expected_utr, f"Failed normalized for {raw}: {res}"
        assert res.ambiguous is expected_ambiguous, f"Failed ambiguous for {raw}: {res}"


def _build_bank_statement_pdf(path: Path, rows: list[tuple[str, str, str]]) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for label, x in [("Date", 40), ("Particulars", 120), ("Amount", 460)]:
        page.insert_text((x, 60), label, fontsize=9, fontname="hebo")
    y = 82
    for dt, narration, amt in rows:
        page.insert_text((40, y), dt, fontsize=8.5)
        page.insert_text((120, y), narration, fontsize=8.5)
        page.insert_text((460, y), amt, fontsize=8.5)
        y += 18
    doc.save(path)
    doc.close()


def test_multiformat_multi_file_narration_reconciliation_and_pdf_order(tmp_path: Path) -> None:
    """Test narration auto-detection, multiple Excel/CSV + PDF files, and exact PDF report order."""
    # Two ledger files: CSV + XLSX (with leading-zero UTRs and narration UTRs)
    csv_ledger = tmp_path / "ledger_1.csv"
    csv_ledger.write_text(
        "UTR,Amount,Date\n"
        "854147160007,5000.00,17-12-2026\n"
        "004147160007,2000.00,17-12-2026\n"
        "111122223333,1500.00,17-12-2026\n",
        encoding="utf-8",
    )
    xlsx_ledger = tmp_path / "ledger_2.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["UTR", "Amount", "Date"])
    ws.append(["000123456789", "3000.00", "18-12-2026"])
    ws.append(["999900001111", "800.00", "18-12-2026"])  # Missing in PDF
    wb.save(xlsx_ledger)
    wb.close()

    # Two bank statement PDFs with Particulars column ONLY (no explicit UTR column)
    pdf_1 = tmp_path / "bank_1.pdf"
    _build_bank_statement_pdf(
        pdf_1,
        [
            ("17-12-2026", "UPI-CR/854147160007/9966133755@ybl", "5000.00"),  # Matched
            ("17-12-2026", "IMPS/004147160007/Vendor/MOB 919876543210", "2250.00"),  # Amount Mismatch (+250)
            ("17-12-2026", "NEFT/111122223333/AC 998877665544/Split1", "750.00"),  # Duplicate/Partial 1
        ],
    )
    pdf_2 = tmp_path / "bank_2.pdf"
    _build_bank_statement_pdf(
        pdf_2,
        [
            ("17-12-2026", "RTGS/111122223333/Split2", "750.00"),  # Duplicate/Partial 2 -> Matched 1500
            ("18-12-2026", "UPI-DR/000123456789/Reference", "3000.00"),  # Matched
            ("18-12-2026", "UPI/777788889999/UnknownCustomer", "600.00"),  # Missing in Excel
            ("18-12-2026", "CASH DEPOSIT BRANCH", "400.00"),  # Missing RRN
            ("18-12-2026", "TXN 222233334444 / 555566667777 PAYMENT", "300.00"),  # Ambiguous -> Missing RRN / Review
        ],
    )

    ex1 = ExcelParser().parse(csv_ledger)
    ex2 = ExcelParser().parse(xlsx_ledger)
    p1 = BankPDFParser().parse(pdf_1)
    p2 = BankPDFParser().parse(pdf_2)

    assert p1.suggested_utr_column == "Particulars"
    assert p2.suggested_utr_column == "Particulars"
    assert detect_utr_column(p1.headers, rows=p1.rows) == "Particulars"

    for r in ex1.rows:
        r["_source_filename"] = csv_ledger.name
    for r in ex2.rows:
        r["_source_filename"] = xlsx_ledger.name
    for r in p1.rows:
        r["_source_filename"] = pdf_1.name
    for r in p2.rows:
        r["_source_filename"] = pdf_2.name

    rec = reconcile_transactions(
        excel_rows=ex1.rows + ex2.rows,
        pdf_rows=p1.rows + p2.rows,
        excel_utr_column=ex1.suggested_utr_column or "UTR",
        excel_amount_column=ex1.suggested_amount_column or "Amount",
        excel_date_column=ex1.suggested_date_column,
        pdf_utr_column=p1.suggested_utr_column or "Particulars",
        pdf_amount_column=p1.suggested_amount_column or "Amount",
        pdf_date_column=p1.suggested_date_column,
        options=ReconciliationOptions(aggregate_partial_payments=True),
    )

    s = rec.summary
    assert s.matched_count == 3  # 854147160007, 000123456789, 111122223333
    assert s.amount_mismatch_count == 1  # 004147160007 (+250.00)
    assert s.missing_in_excel_count == 1  # 777788889999
    assert s.missing_in_pdf_count == 1  # 999900001111
    assert s.missing_rrn_count == 2  # CASH DEPOSIT BRANCH + ambiguous row
    assert s.duplicate_utr_pdf_count == 1  # 111122223333 across bank_1.pdf & bank_2.pdf
    assert s.net_variance == Decimal("250.00")

    # Verify PDF report order & styling
    rep = generate_reconciliation_report(
        job_id="aaaa1111222233334444555566667777",
        result=rec,
        fmt=ReportFormat.PDF,
        scope=ReportScope.ALL,
        include_matched=True,
        include_discrepancies=True,
    )
    out_pdf = pymupdf.open(stream=rep.content, filetype="pdf")
    full_text = "\n".join(pg.get_text("text") for pg in out_pdf)
    out_pdf.close()

    idx_1 = full_text.index("SECTION 1 - AMOUNT MISMATCH RECORDS")
    idx_2 = full_text.index("SECTION 2 - MISSING TRANSACTION RECORDS")
    idx_3 = full_text.index("SECTION 3 - MATCHED TRANSACTIONS")
    idx_4 = full_text.index("SECTION 4 - DUPLICATE TRANSACTIONS")
    idx_5 = full_text.index("SECTION 5 - SUMMARY")
    assert idx_1 < idx_2 < idx_3 < idx_4 < idx_5
    assert "004147160007" in full_text[idx_1:idx_2]
    assert "777788889999" in full_text[idx_2:idx_3]
    assert "999900001111" in full_text[idx_2:idx_3]
    assert "854147160007" in full_text[idx_3:idx_4]
    assert "000123456789" in full_text[idx_3:idx_4]
    assert "Net Variance" in full_text[idx_5:]
