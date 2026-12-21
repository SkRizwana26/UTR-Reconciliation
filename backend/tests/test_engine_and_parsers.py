"""Unit tests for normalization, Excel/CSV/PDF parsers, OCR fallback, and reconciliation engine."""

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import openpyxl
import pymupdf
import pytest

from app.core.config import Settings
from app.core.exceptions import FileValidationError
from app.parsers.excel_parser import ExcelParser
from app.parsers.ocr_engine import OCRPageResult
from app.parsers.pdf_parser import BankPDFParser
from app.reconciliation.engine import ReconciliationOptions, reconcile_transactions
from app.utils.normalization import format_decimal, normalize_amount, normalize_utr


# ---------------------------------------------------------------------------
# Normalization tests
# ---------------------------------------------------------------------------

def test_amount_normalization_formats_and_decimal_precision():
    assert normalize_amount("₹ 1,25,000.50").value == Decimal("125000.50")
    assert normalize_amount("INR 1,250,000.00").value == Decimal("1250000.00")
    assert normalize_amount("Rs. 999.99").value == Decimal("999.99")
    assert normalize_amount("(2,500.75)").value == Decimal("-2500.75")
    assert normalize_amount("-1,500.25").value == Decimal("-1500.25")
    assert normalize_amount("500.00-").value == Decimal("-500.00")
    assert normalize_amount("1,200.50 DR").value == Decimal("-1200.50")
    assert normalize_amount("1,200.50 CR").value == Decimal("1200.50")

    # Zero float drift check requested explicitly
    a = normalize_amount("₹1000.10").value
    b = normalize_amount("₹2000.20").value
    assert a is not None and b is not None
    assert a + b == Decimal("3000.30")
    assert format_decimal(a + b) == "3000.30"

    # Invalid / missing values flagged explicitly
    assert normalize_amount("").valid is False
    assert normalize_amount("N/A").valid is False
    assert normalize_amount("abc").valid is False
    assert normalize_amount(None).valid is False
    assert normalize_amount(True).valid is False


def test_utr_normalization_preserves_leading_zeros_and_length():
    long_utr = "0001234567890123456789"
    res = normalize_utr(f"  {long_utr}  ")
    assert res.valid is True
    assert res.normalized == long_utr

    sep_res = normalize_utr("hdfc-2026 0012/3456")
    assert sep_res.valid is True
    assert sep_res.normalized == "HDFC202600123456"

    sci = normalize_utr("1.23E+15")
    assert sci.valid is True
    assert sci.warning is not None
    assert "scientific notation" in sci.warning.lower()

    assert normalize_utr("   ").valid is False
    assert normalize_utr("-").valid is False


# ---------------------------------------------------------------------------
# Excel & CSV parsing tests
# ---------------------------------------------------------------------------

def _create_multisheet_xlsx(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Summary"
    ws1.append(["Report Title", "December 2026"])
    ws1.append(["Total Count", 4])

    ws2 = wb.create_sheet("Transactions")
    ws2.append(["Settlement Batch Export"])  # Title banner row
    ws2.append([])  # Empty row before header
    ws2.append(["Bank Reference", "Transaction Amount", "Amount", "Date", ""])  # Duplicate + blank header
    ws2.append(["0001234567890123456789", "₹1,000.10", "", "2026-12-01", ""])
    ws2.append([])  # Empty data row
    ws2.append(["HDFC-2026-0002", "₹2,000.20", "", "2026-12-02", ""])
    ws2.append(["0098765432101234", "500.00", "", "2026-12-03", ""])
    wb.save(path)
    wb.close()


def test_excel_multisheet_long_utr_duplicate_headers_and_empty_rows(tmp_path: Path):
    xlsx_path = tmp_path / "ledger.xlsx"
    _create_multisheet_xlsx(xlsx_path)

    parser = ExcelParser()
    sheets = parser.list_sheets(xlsx_path)
    assert sheets == ["Summary", "Transactions"]

    res = parser.parse(xlsx_path, sheet_name="Transactions")
    assert res.selected_sheet == "Transactions"
    assert res.total_rows == 3
    assert res.suggested_utr_column == "Bank Reference"
    assert res.suggested_amount_column == "Amount" or res.suggested_amount_column == "Transaction Amount"
    assert res.rows[0]["Bank Reference"] == "0001234567890123456789"
    assert len(res.headers) == len(set(res.headers))  # Deduplicated


def test_excel_missing_sheet_raises(tmp_path: Path):
    xlsx_path = tmp_path / "ledger.xlsx"
    _create_multisheet_xlsx(xlsx_path)
    with pytest.raises(FileValidationError) as exc:
        ExcelParser().parse(xlsx_path, sheet_name="NonExistent")
    assert exc.value.code == "SHEET_NOT_FOUND"


def test_csv_preserves_leading_zeros_and_handles_empty(tmp_path: Path):
    csv_path = tmp_path / "payouts.csv"
    csv_path.write_text(
        "UTR Number,Settlement Amount,Narration\n"
        "00001122334455667788,\"₹ 1,25,000.50\",Vendor A\n"
        "SBIN20260000999,2500.00,Vendor B\n",
        encoding="utf-8-sig",
    )
    res = ExcelParser().parse(csv_path)
    assert res.total_rows == 2
    assert res.suggested_utr_column == "UTR Number"
    assert res.suggested_amount_column == "Settlement Amount"
    assert res.rows[0]["UTR Number"] == "00001122334455667788"

    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("", encoding="utf-8")
    with pytest.raises(FileValidationError):
        ExcelParser().parse(empty_csv)


# ---------------------------------------------------------------------------
# PDF extraction & OCR fallback tests
# ---------------------------------------------------------------------------

def _create_multipage_table_pdf(path: Path) -> None:
    """Create a realistic 2-page digital PDF with bordered tables and repeated header/footer."""
    doc = pymupdf.open()
    rows_by_page = [
        [
            ["Date", "UTR No", "Credit", "Particulars"],
            ["2026-12-01", "HDFC202600001", "1000.10", "NEFT Vendor A"],
            ["2026-12-02", "HDFC202600002", "2000.20", "RTGS Vendor B"],
        ],
        [
            ["Date", "UTR No", "Credit", "Particulars"],
            ["2026-12-03", "0009876543210987", "5000.00", "IMPS Vendor C"],
            ["2026-12-04", "ICIC202600004", "750.00", "UPI Settlement"],
        ],
    ]

    for page_idx, table_rows in enumerate(rows_by_page, start=1):
        page = doc.new_page(width=612, height=792)
        # Repeated header & footer across both pages
        page.insert_text((40, 36), "ACME CORPORATE BANK STATEMENT", fontsize=11)
        page.insert_text((40, 760), "CONFIDENTIAL BANK RECORD - DO NOT DISTRIBUTE", fontsize=8)

        # Draw grid and insert cell text so pdfplumber detects structured tables reliably
        col_x = [40, 120, 290, 390, 560]
        row_y_top = 80
        row_h = 28
        for r_idx, row in enumerate(table_rows):
            y0 = row_y_top + r_idx * row_h
            y1 = y0 + row_h
            for c_idx, cell_text in enumerate(row):
                x0 = col_x[c_idx]
                x1 = col_x[c_idx + 1]
                page.draw_rect(pymupdf.Rect(x0, y0, x1, y1), color=(0, 0, 0), width=0.8)
                page.insert_text((x0 + 5, y0 + 18), cell_text, fontsize=9)
        page.insert_text((520, 760), f"Pg {page_idx}", fontsize=8)

    doc.save(path)
    doc.close()


def _create_scanned_like_pdf(path: Path) -> None:
    """Create a blank/image-only PDF page with <40 extractable text chars to trigger OCR fallback."""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=200)
    page.draw_rect(pymupdf.Rect(10, 10, 390, 190), color=(0, 0, 0), fill=(0.98, 0.98, 0.98))
    doc.save(path)
    doc.close()


def test_digital_multipage_pdf_table_extraction_and_hf_stripping(tmp_path: Path):
    pdf_path = tmp_path / "statement.pdf"
    _create_multipage_table_pdf(pdf_path)

    res = BankPDFParser(settings=Settings()).parse(pdf_path)
    assert res.page_count == 2
    assert res.extraction_method == "pymupdf+pdfplumber"
    assert res.total_rows == 4
    assert res.suggested_utr_column == "UTR No"
    assert res.suggested_amount_column == "Credit"
    assert any("ACME CORPORATE BANK STATEMENT" in h for h in res.removed_headers_footers)
    assert any(r["UTR No"] == "0009876543210987" for r in res.rows)


def test_scanned_pdf_triggers_ocr_fallback_and_captures_confidence(tmp_path: Path):
    pdf_path = tmp_path / "scanned.pdf"
    _create_scanned_like_pdf(pdf_path)

    fake_ocr = OCRPageResult(
        available=True,
        text="2026-12-01 HDFC202600999 4500.50 Settlement",
        mean_confidence=68.5,
        word_count=4,
        needs_manual_verification=True,
        warning="OCR confidence (68.5%) is below threshold (75%).",
    )

    with patch("app.parsers.pdf_parser.run_ocr_on_image", return_value=fake_ocr) as mock_ocr:
        res = BankPDFParser(settings=Settings()).parse(pdf_path)
        assert mock_ocr.called is True
        assert res.ocr_used is True
        assert res.ocr_available is True
        assert res.mean_ocr_confidence == 68.5
        assert res.needs_manual_verification is True
        assert res.total_rows == 1
        assert res.rows[0]["UTR"] == "HDFC202600999"


def test_scanned_pdf_handles_missing_tesseract_gracefully(tmp_path: Path):
    pdf_path = tmp_path / "scanned_no_ocr.pdf"
    _create_scanned_like_pdf(pdf_path)

    missing_ocr = OCRPageResult(
        available=False,
        text="",
        mean_confidence=None,
        word_count=0,
        needs_manual_verification=True,
        warning="Tesseract OCR binary is not installed.",
    )
    with patch("app.parsers.pdf_parser.run_ocr_on_image", return_value=missing_ocr):
        res = BankPDFParser(settings=Settings()).parse(pdf_path)
        assert res.ocr_used is True
        assert res.ocr_available is False
        assert res.requires_manual_mapping is True
        assert res.total_rows == 0


# ---------------------------------------------------------------------------
# Reconciliation, duplicate detection & partial payment tests
# ---------------------------------------------------------------------------

def test_reconciliation_statuses_duplicates_partial_payments_and_decimals():
    excel_rows = [
        {"_row_number": 2, "UTR": "utr-match-01", "Amount": "₹1000.10"},
        {"_row_number": 3, "UTR": "UTR-MISMATCH-02", "Amount": "2000.00"},
        {"_row_number": 4, "UTR": "UTR-ONLY-EXCEL-03", "Amount": "500.25"},
        # Partial payment split in Excel (2000 + 3000 = 5000 in PDF)
        {"_row_number": 5, "UTR": "UTR001", "Amount": "2000.00"},
        {"_row_number": 6, "UTR": "UTR001", "Amount": "3000.00"},
        # Invalid row must be tracked explicitly
        {"_row_number": 7, "UTR": "", "Amount": "100.00"},
    ]
    pdf_rows = [
        {"_row_number": 1, "Ref": "UTRMATCH01", "Credit": "1000.10"},
        {"_row_number": 2, "Ref": "UTRMISMATCH02", "Credit": "2150.50"},
        {"_row_number": 3, "Ref": "UTR-ONLY-PDF-04", "Credit": "300.00"},
        {"_row_number": 4, "Ref": "UTR001", "Credit": "5000.00"},
        # Duplicate in PDF
        {"_row_number": 5, "Ref": "DUP-PDF-05", "Credit": "400.00"},
        {"_row_number": 6, "Ref": "DUP-PDF-05", "Credit": "400.00"},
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

    s = result.summary
    assert s.total_excel_records == 6
    assert s.total_pdf_records == 6
    assert s.invalid_excel_records == 1
    assert s.invalid_pdf_records == 0
    assert s.matched_count == 2  # UTRMATCH01 + UTR001
    assert s.amount_mismatch_count == 1  # UTRMISMATCH02
    assert s.missing_in_excel_count == 2  # UTRONLYPDF04 + DUPPDF05
    assert s.missing_in_pdf_count == 1  # UTRONLYEXCEL03
    assert s.duplicate_utr_excel_count == 1  # UTR001
    assert s.duplicate_utr_pdf_count == 1  # DUPPDF05
    assert s.partial_payment_match_count == 1  # UTR001
    assert s.total_excel_amount == Decimal("8500.35")
    assert s.total_pdf_amount == Decimal("9250.60")
    assert s.net_variance == Decimal("750.25")
    assert s.total_matched_excel_amount == Decimal("6000.10")
    assert s.total_matched_pdf_amount == Decimal("6000.10")

    by_utr = {g.utr_number: g for g in result.transactions}
    assert by_utr["UTRMISMATCH02"].difference == Decimal("150.50")
    assert by_utr["UTRMISMATCH02"].absolute_difference == Decimal("150.50")
    assert by_utr["UTR001"].is_partial_payment is True
    assert by_utr["UTR001"].is_aggregated is True
    assert by_utr["UTR001"].needs_manual_review is True
    assert len(by_utr["UTR001"].excel_transactions) == 2
    assert len(by_utr["DUPPDF05"].pdf_transactions) == 2


def test_duplicate_not_aggregated_when_disabled():
    excel_rows = [
        {"_row_number": 1, "UTR": "UTR001", "Amount": "2000.00"},
        {"_row_number": 2, "UTR": "UTR001", "Amount": "3000.00"},
    ]
    pdf_rows = [
        {"_row_number": 1, "UTR": "UTR001", "Amount": "5000.00"},
    ]
    res = reconcile_transactions(
        excel_rows=excel_rows,
        pdf_rows=pdf_rows,
        excel_utr_column="UTR",
        excel_amount_column="Amount",
        pdf_utr_column="UTR",
        pdf_amount_column="Amount",
        options=ReconciliationOptions(aggregate_partial_payments=False),
    )
    grp = res.transactions[0]
    assert grp.is_aggregated is False
    assert grp.needs_manual_review is True
    assert grp.status == "AMOUNT_MISMATCH"
    assert len(res.duplicates) == 1
    assert res.duplicates[0].aggregated_in_reconciliation is False
