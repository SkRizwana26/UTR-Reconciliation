"""Unified parsers for image (OCR) and plain-text (.txt) transaction statements."""

from __future__ import annotations

import csv
import io
from pathlib import Path
import re
from typing import Any

from PIL import Image, UnidentifiedImageError

from app.core.config import Settings
from app.core.exceptions import FileValidationError
from app.parsers.excel_parser import DetectedColumnInfo, ExcelExtractionResult
from app.parsers.ocr_engine import run_ocr_on_image
from app.parsers.pdf_parser import PDFExtractionResult, PDFPageMetadata
from app.utils.normalization import (
    detect_amount_column,
    detect_date_column,
    detect_description_column,
    detect_utr_column,
)

_DATE_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4}|\d{2}[-/]\d{2}[-/]\d{2})\b"
)
_AMOUNT_RE = re.compile(
    r"(?:₹|Rs\.?|INR)?\s*([+-]?\d{1,3}(?:,\d{2,3})*\.\d{2}|[+-]?\d+\.\d{2}|\d{1,3}(?:,\d{2,3})+)\b",
    re.IGNORECASE,
)
_UTR_RE = re.compile(r"\b([A-Za-z]{2,6}\d{5,22}|\d{12,22}|[A-Za-z0-9]{10,24})\b")


def _build_profiles(headers: list[str], rows: list[dict[str, Any]]) -> list[DetectedColumnInfo]:
    profiles: list[DetectedColumnInfo] = []
    for h in headers:
        values = [str(r.get(h, "")).strip() for r in rows]
        non_empty = [v for v in values if v]
        inferred = "string"
        if h.lower().find("amount") >= 0 or h.lower().find("credit") >= 0:
            inferred = "currency"
        elif h.lower().find("date") >= 0:
            inferred = "date"
        profiles.append(
            DetectedColumnInfo(
                name=h,
                inferred_type=inferred,
                sample_values=non_empty[:5],
                null_count=len(values) - len(non_empty),
            )
        )
    return profiles


def _parse_text_lines_to_rows(text: str) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    """Parse structured TXT/OCR text into normalized table rows (UTR, Date, Amount)."""
    warnings: list[str] = []
    raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not raw_lines:
        return [], [], ["No readable text lines were found in the file."]

    # 1. Try delimiter-separated table (comma, tab, pipe, semicolon)
    sample = "\n".join(raw_lines[:10])
    for delim in (",", "\t", "|", ";"):
        if delim in raw_lines[0]:
            reader = list(csv.reader(io.StringIO("\n".join(raw_lines)), delimiter=delim))
            if len(reader) >= 2 and len(reader[0]) >= 2:
                headers = [c.strip() or f"col_{i+1}" for i, c in enumerate(reader[0])]
                rows: list[dict[str, Any]] = []
                for idx, vals in enumerate(reader[1:], start=2):
                    if not any(v.strip() for v in vals):
                        continue
                    row: dict[str, Any] = {"_row_number": idx}
                    for i, h in enumerate(headers):
                        row[h] = vals[i].strip() if i < len(vals) else ""
                    rows.append(row)
                if rows:
                    return headers, rows, warnings

    # 2. Fallback: extract UTR Number, Transaction Date, and Amount from each line
    headers = ["UTR Number", "Transaction Date", "Amount"]
    rows = []
    for idx, line in enumerate(raw_lines, start=1):
        low = line.lower()
        # Skip obvious header lines
        if ("utr" in low and "amount" in low) or ("date" in low and "amount" in low and not _AMOUNT_RE.search(line)):
            continue
        amt_matches = _AMOUNT_RE.findall(line)
        utr_matches = [
            m for m in _UTR_RE.findall(line)
            if not re.fullmatch(r"\d{2}[-/]\d{2}[-/]\d{2,4}", m)
            and any(ch.isdigit() for ch in m)
        ]
        if not utr_matches or not amt_matches:
            continue
        date_match = _DATE_RE.search(line)
        utr_val = utr_matches[0]
        # Prefer the last amount token on the line (credit/amount column usually trails)
        amt_val = amt_matches[-1].replace(",", "")
        rows.append(
            {
                "_row_number": idx,
                "UTR Number": utr_val,
                "Transaction Date": date_match.group(1) if date_match else "",
                "Amount": amt_val,
            }
        )

    if not rows:
        warnings.append("Could not automatically detect UTR/Amount rows in the extracted text.")
        return [], [], warnings
    return headers, rows, warnings


def parse_text_file(path: Path) -> tuple[list[str], list[dict[str, Any]], str, list[str]]:
    """Read and parse a plain-text (.txt) transaction file."""
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise FileValidationError(f"Unable to read text file: {exc}") from exc

    if not raw_bytes.strip():
        raise FileValidationError("Text file is empty.", code="EMPTY_FILE")

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1", errors="replace")

    headers, rows, warnings = _parse_text_lines_to_rows(text)
    return headers, rows, text, warnings


def parse_image_file(
    path: Path,
    settings: Settings,
    *,
    confidence_threshold: float = 75.0,
) -> tuple[list[str], list[dict[str, Any]], str, float | None, bool, bool, list[str]]:
    """Open an image file and run Tesseract OCR to extract UTR, Date, and Amount rows."""
    try:
        with Image.open(path) as img:
            img.load()
            ocr_res = run_ocr_on_image(
                img.copy(),
                settings,
                confidence_threshold=confidence_threshold,
            )
    except (UnidentifiedImageError, OSError) as exc:
        raise FileValidationError(
            "Unable to decode uploaded image file. Ensure it is a valid PNG, JPG, or TIFF image.",
            code="UNREADABLE_IMAGE",
        ) from exc

    warnings: list[str] = []
    if ocr_res.warning:
        warnings.append(ocr_res.warning)

    if not ocr_res.available:
        return [], [], "", None, False, True, warnings

    headers, rows, parse_warnings = _parse_text_lines_to_rows(ocr_res.text)
    warnings.extend(parse_warnings)
    return (
        headers,
        rows,
        ocr_res.text,
        ocr_res.mean_confidence,
        True,
        ocr_res.needs_manual_verification or not rows,
        warnings,
    )


def as_excel_result(
    *,
    file_type: str,
    headers: list[str],
    rows: list[dict[str, Any]],
    warnings: list[str],
) -> ExcelExtractionResult:
    """Wrap parsed text/image/pdf rows in `ExcelExtractionResult` for the first upload slot."""
    return ExcelExtractionResult(
        file_type=file_type,
        sheet_names=[file_type.upper()],
        selected_sheet=file_type.upper(),
        header_row_index=1,
        headers=headers,
        columns=_build_profiles(headers, rows),
        rows=rows,
        total_rows=len(rows),
        suggested_utr_column=detect_utr_column(headers, rows=rows),
        suggested_amount_column=detect_amount_column(headers),
        suggested_date_column=detect_date_column(headers),
        suggested_description_column=detect_description_column(headers),
        warnings=warnings,
    )


def as_pdf_result(
    *,
    extraction_method: str,
    headers: list[str],
    rows: list[dict[str, Any]],
    extracted_text: str,
    warnings: list[str],
    ocr_used: bool = False,
    ocr_available: bool = True,
    mean_ocr_confidence: float | None = None,
    needs_manual_verification: bool = False,
) -> PDFExtractionResult:
    """Wrap parsed image/text/excel rows in `PDFExtractionResult` for the second upload slot."""
    utr_col = detect_utr_column(headers, rows=rows)
    amt_col = detect_amount_column(headers)
    return PDFExtractionResult(
        page_count=1,
        extraction_method=extraction_method,
        ocr_used=ocr_used,
        ocr_available=ocr_available,
        requires_manual_mapping=not (utr_col and amt_col),
        needs_manual_verification=needs_manual_verification,
        mean_ocr_confidence=mean_ocr_confidence,
        headers=headers,
        columns=_build_profiles(headers, rows),
        rows=rows,
        total_rows=len(rows),
        suggested_utr_column=utr_col,
        suggested_amount_column=amt_col,
        suggested_date_column=detect_date_column(headers),
        suggested_description_column=detect_description_column(headers),
        removed_headers_footers=[],
        pages=[
            PDFPageMetadata(
                page_number=1,
                method=extraction_method,
                char_count=len(extracted_text),
                tables_found=1 if rows else 0,
                ocr_confidence=mean_ocr_confidence,
                needs_manual_verification=needs_manual_verification,
                warning=warnings[0] if warnings else None,
            )
        ],
        extracted_text=extracted_text,
        warnings=warnings,
    )
