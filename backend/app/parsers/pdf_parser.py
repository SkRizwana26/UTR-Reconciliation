"""Digital and scanned Bank PDF statement parser using PyMuPDF, pdfplumber, and OCR."""

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

from PIL import Image
import pdfplumber
import pymupdf

from app.core.config import Settings, get_settings
from app.core.exceptions import FileValidationError
from app.parsers.base import BaseDocumentParser
from app.parsers.excel_parser import DetectedColumnInfo, _build_column_metadata
from app.parsers.ocr_engine import run_ocr_on_image
from app.utils.normalization import (
    AMOUNT_COLUMN_ALIASES,
    UTR_COLUMN_ALIASES,
    deduplicate_headers,
    detect_amount_column,
    detect_date_column,
    detect_description_column,
    detect_utr_column,
    normalize_amount,
    normalize_header_key,
)

# Minimum non-whitespace characters before a PDF page is considered scanned/image-only
MIN_DIGITAL_TEXT_CHARS = 40

# Conservative regexes for unstructured bank statement lines (fallback when no table exists)
_DATE_TOKEN_RE = re.compile(r"\b(\d{2}[/-]\d{2}[/-]\d{2,4}|\d{4}[/-]\d{2}[/-]\d{2})\b")
_AMOUNT_TOKEN_RE = re.compile(
    r"(?:₹|INR|Rs\.?)?\s*\(?[+-]?\d{1,3}(?:,\d{2,3})*\.\d{2}\)?(?:\s*(?:CR|DR)\.?)?"
    r"|(?:₹|INR|Rs\.?)\s*[+-]?\d+(?:\.\d{1,2})?",
    re.IGNORECASE,
)
_UTR_LINE_TOKEN_RE = re.compile(r"\b([A-Za-z0-9]{10,24})\b")


@dataclass
class PDFPageMetadata:
    """Extraction diagnostics for an individual PDF page."""

    page_number: int
    method: str  # "digital" | "ocr" | "ocr_unavailable"
    char_count: int
    tables_found: int
    ocr_confidence: float | None = None
    needs_manual_verification: bool = False
    warning: str | None = None


@dataclass
class PDFExtractionResult:
    """Structured output from digital and/or OCR PDF extraction."""

    page_count: int
    extraction_method: str  # "pymupdf+pdfplumber" | "pymupdf+ocr" | "hybrid" | "text_only"
    ocr_used: bool
    ocr_available: bool
    requires_manual_mapping: bool
    needs_manual_verification: bool
    mean_ocr_confidence: float | None
    headers: list[str]
    columns: list[DetectedColumnInfo]
    rows: list[dict[str, Any]]  # Each row preserves "_page_number", "_row_number", "_source"
    total_rows: int
    suggested_utr_column: str | None
    suggested_amount_column: str | None
    suggested_date_column: str | None
    suggested_description_column: str | None
    removed_headers_footers: list[str] = field(default_factory=list)
    pages: list[PDFPageMetadata] = field(default_factory=list)
    extracted_text: str = ""
    warnings: list[str] = field(default_factory=list)


def _strip_repeated_headers_footers(
    page_texts: list[str],
    *,
    edge_lines: int = 3,
) -> tuple[list[str], list[str]]:
    """Identify and remove repeated header/footer lines appearing across >=2 pages."""
    if len(page_texts) < 2:
        return page_texts, []

    top_counter: Counter[str] = Counter()
    bottom_counter: Counter[str] = Counter()
    split_pages: list[list[str]] = []

    for text in page_texts:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        split_pages.append(lines)
        for line in set(lines[:edge_lines]):
            if len(line) >= 3:
                top_counter[line] += 1
        for line in set(lines[-edge_lines:]):
            if len(line) >= 3:
                bottom_counter[line] += 1

    min_pages = max(2, (len(page_texts) + 1) // 2)
    repeated = {
        line
        for line, count in (top_counter + bottom_counter).items()
        if count >= min_pages
    }

    if not repeated:
        return page_texts, []

    cleaned_pages: list[str] = []
    for lines in split_pages:
        kept = [line for line in lines if line not in repeated]
        cleaned_pages.append("\n".join(kept))

    return cleaned_pages, sorted(repeated)


def _looks_like_header_row(row: list[str]) -> bool:
    """Heuristic check whether a PDF table row contains header keywords."""
    known = set(UTR_COLUMN_ALIASES) | set(AMOUNT_COLUMN_ALIASES) | {"date", "narration", "description", "particulars", "debit", "credit"}
    hits = 0
    for cell in row:
        norm = normalize_header_key(cell)
        if not norm:
            continue
        if norm in known or any(alias in norm for alias in UTR_COLUMN_ALIASES + AMOUNT_COLUMN_ALIASES):
            hits += 1
    return hits >= 2


def _clean_table_row(row: list[Any]) -> list[str]:
    cleaned: list[str] = []
    for cell in row:
        if cell is None:
            cleaned.append("")
        else:
            # Collapse internal newlines inside wrapped table cells
            cleaned.append(re.sub(r"\s+", " ", str(cell)).strip())
    return cleaned


def _extract_tables_with_pdfplumber(
    file_path: Path,
) -> tuple[list[str], list[dict[str, Any]], dict[int, int]]:
    """Extract and merge compatible multi-page tables from digital PDF pages."""
    primary_headers: list[str] | None = None
    merged_rows: list[dict[str, Any]] = []
    tables_per_page: dict[int, int] = {}
    row_counter = 0

    with pdfplumber.open(file_path) as pdf:
        for page_idx, page in enumerate(pdf.pages, start=1):
            tables = page.extract_tables() or []
            tables_per_page[page_idx] = len(tables)

            for table in tables:
                if not table:
                    continue
                cleaned_rows = [_clean_table_row(r) for r in table if r and any(c for c in r)]
                if not cleaned_rows:
                    continue

                if primary_headers is None:
                    # Pick header row within first 3 rows if detectable
                    header_pos = 0
                    for idx in range(min(3, len(cleaned_rows))):
                        if _looks_like_header_row(cleaned_rows[idx]):
                            header_pos = idx
                            break
                    primary_headers = deduplicate_headers(cleaned_rows[header_pos])
                    data_rows = cleaned_rows[header_pos + 1 :]
                else:
                    # Skip repeated table header rows on continuation pages
                    first = cleaned_rows[0]
                    first_dedup = deduplicate_headers(first)
                    if (
                        [normalize_header_key(h) for h in first_dedup]
                        == [normalize_header_key(h) for h in primary_headers]
                        or _looks_like_header_row(first)
                    ):
                        data_rows = cleaned_rows[1:]
                    elif len(first) == len(primary_headers):
                        data_rows = cleaned_rows
                    else:
                        # Different table layout on this page; ignore to avoid misaligned columns
                        continue

                for raw_row in data_rows:
                    if not any(raw_row):
                        continue
                    # Skip summary rows whose cell count does not match
                    padded = raw_row + [""] * max(0, len(primary_headers) - len(raw_row))
                    padded = padded[: len(primary_headers)]
                    row_counter += 1
                    record: dict[str, Any] = {
                        "_row_number": row_counter,
                        "_page_number": page_idx,
                        "_source": "pdf_table",
                    }
                    for h, v in zip(primary_headers, padded):
                        record[h] = v
                    merged_rows.append(record)

    return primary_headers or [], merged_rows, tables_per_page


def _extract_semi_structured_lines(
    page_texts: list[str],
    source_tags: list[str],
) -> list[dict[str, Any]]:
    """Conservative line-based fallback identifying rows with both a UTR-like token and amount."""
    records: list[dict[str, Any]] = []
    row_num = 0
    for page_idx, text in enumerate(page_texts, start=1):
        source = source_tags[page_idx - 1]
        for line in text.splitlines():
            stripped = line.strip()
            if len(stripped) < 12:
                continue
            amount_matches = _AMOUNT_TOKEN_RE.findall(stripped)
            if not amount_matches:
                continue
            # Prefer a token containing both letters & digits or >=12 digits
            candidates = _UTR_LINE_TOKEN_RE.findall(stripped)
            utr_candidate: str | None = None
            for tok in candidates:
                has_alpha = any(c.isalpha() for c in tok)
                has_digit = any(c.isdigit() for c in tok)
                if (has_alpha and has_digit) or (tok.isdigit() and len(tok) >= 12):
                    utr_candidate = tok
                    break
            if not utr_candidate:
                continue

            raw_amt = amount_matches[-1].strip()
            if not normalize_amount(raw_amt).valid:
                continue

            date_match = _DATE_TOKEN_RE.search(stripped)
            row_num += 1
            records.append(
                {
                    "_row_number": row_num,
                    "_page_number": page_idx,
                    "_source": source,
                    "Date": date_match.group(1) if date_match else "",
                    "UTR": utr_candidate,
                    "Amount": raw_amt,
                    "Raw Line": stripped,
                }
            )
    return records


class BankPDFParser(BaseDocumentParser):
    """Production parser for digital and scanned PDF bank statements."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def parse(
        self,
        file_path: Path,
        *,
        use_ocr: bool = False,
        ocr_confidence_threshold: float = 75.0,
    ) -> PDFExtractionResult:
        """Extract transactions and audit text from a digital or scanned PDF."""
        warnings: list[str] = []
        pages_meta: list[PDFPageMetadata] = []
        raw_page_texts: list[str] = []
        page_sources: list[str] = []
        ocr_confidences: list[float] = []
        ocr_used = False
        ocr_available = True
        any_manual_verify = False

        try:
            doc = pymupdf.open(file_path)
        except Exception as exc:
            raise FileValidationError(
                f"Unable to open PDF document: {exc.__class__.__name__}.",
                code="CORRUPT_PDF",
            ) from exc

        try:
            page_count = doc.page_count
            if page_count == 0:
                raise FileValidationError("PDF document contains no pages.", code="EMPTY_PDF")

            for idx in range(page_count):
                page = doc[idx]
                page_num = idx + 1
                digital_text = (page.get_text("text") or "").strip()
                non_ws_len = len(re.sub(r"\s+", "", digital_text))

                if use_ocr or non_ws_len < MIN_DIGITAL_TEXT_CHARS:
                    ocr_used = True
                    pix = page.get_pixmap(dpi=self.settings.ocr_dpi, colorspace=pymupdf.csGRAY)
                    img = Image.frombytes("L", [pix.width, pix.height], pix.samples)
                    ocr_res = run_ocr_on_image(
                        img,
                        self.settings,
                        confidence_threshold=ocr_confidence_threshold,
                    )
                    if not ocr_res.available:
                        ocr_available = False
                        any_manual_verify = True
                        if ocr_res.warning:
                            warnings.append(f"Page {page_num}: {ocr_res.warning}")
                        raw_page_texts.append(digital_text)
                        page_sources.append("ocr_unavailable")
                        pages_meta.append(
                            PDFPageMetadata(
                                page_number=page_num,
                                method="ocr_unavailable",
                                char_count=non_ws_len,
                                tables_found=0,
                                ocr_confidence=None,
                                needs_manual_verification=True,
                                warning=ocr_res.warning,
                            )
                        )
                    else:
                        if ocr_res.mean_confidence is not None:
                            ocr_confidences.append(ocr_res.mean_confidence)
                        if ocr_res.needs_manual_verification:
                            any_manual_verify = True
                        if ocr_res.warning:
                            warnings.append(f"Page {page_num}: {ocr_res.warning}")
                        raw_page_texts.append(ocr_res.text or digital_text)
                        page_sources.append("ocr_line")
                        pages_meta.append(
                            PDFPageMetadata(
                                page_number=page_num,
                                method="ocr",
                                char_count=len(re.sub(r"\s+", "", ocr_res.text)),
                                tables_found=0,
                                ocr_confidence=ocr_res.mean_confidence,
                                needs_manual_verification=ocr_res.needs_manual_verification,
                                warning=ocr_res.warning,
                            )
                        )
                else:
                    raw_page_texts.append(digital_text)
                    page_sources.append("pdf_text_line")
                    pages_meta.append(
                        PDFPageMetadata(
                            page_number=page_num,
                            method="digital",
                            char_count=non_ws_len,
                            tables_found=0,
                        )
                    )
        finally:
            doc.close()

        cleaned_page_texts, removed_hf = _strip_repeated_headers_footers(raw_page_texts)
        full_text = "\n\n".join(
            f"--- Page {i + 1} ---\n{txt}" for i, txt in enumerate(cleaned_page_texts)
        ).strip()

        # Attempt structured table extraction on digital PDFs when OCR wasn't forced
        table_headers: list[str] = []
        table_rows: list[dict[str, Any]] = []
        if not use_ocr and any(m.method == "digital" for m in pages_meta):
            try:
                table_headers, table_rows, tables_per_page = _extract_tables_with_pdfplumber(file_path)
                for pm in pages_meta:
                    pm.tables_found = tables_per_page.get(pm.page_number, 0)
            except Exception as exc:
                warnings.append(f"pdfplumber table extraction warning: {exc.__class__.__name__}")

        requires_manual_mapping = False
        final_headers: list[str]
        final_rows: list[dict[str, Any]]

        if table_headers and table_rows:
            final_headers = table_headers
            final_rows = table_rows
        else:
            # Conservative line fallback; never invents transactions
            line_rows = _extract_semi_structured_lines(cleaned_page_texts, page_sources)
            if line_rows:
                final_headers = ["Date", "UTR", "Amount", "Raw Line"]
                final_rows = line_rows
                warnings.append(
                    "No structured PDF table detected; transactions were extracted via line heuristics. "
                    "Verify UTR and Amount mapping manually."
                )
                requires_manual_mapping = True
            else:
                final_headers = []
                final_rows = []
                requires_manual_mapping = True
                if not warnings:
                    warnings.append(
                        "PDF layout could not be reliably parsed into transactions. "
                        "Review the extracted text and supply manual mapping."
                    )

        suggested_utr = detect_utr_column(final_headers) if final_headers else None
        suggested_amount = detect_amount_column(final_headers) if final_headers else None
        suggested_date = detect_date_column(final_headers) if final_headers else None
        suggested_desc = detect_description_column(final_headers) if final_headers else None

        if final_headers and (suggested_utr is None or suggested_amount is None):
            requires_manual_mapping = True

        digital_count = sum(1 for pm in pages_meta if pm.method == "digital")
        ocr_count = sum(1 for pm in pages_meta if pm.method == "ocr")
        if digital_count and ocr_count:
            method = "hybrid"
        elif ocr_count:
            method = "pymupdf+ocr"
        elif final_rows:
            method = "pymupdf+pdfplumber"
        else:
            method = "text_only"

        mean_ocr_conf = (
            round(sum(ocr_confidences) / len(ocr_confidences), 2)
            if ocr_confidences
            else None
        )

        # Deduplicate repeated warnings preserving order
        unique_warnings = list(dict.fromkeys(warnings))

        return PDFExtractionResult(
            page_count=page_count,
            extraction_method=method,
            ocr_used=ocr_used,
            ocr_available=ocr_available,
            requires_manual_mapping=requires_manual_mapping,
            needs_manual_verification=any_manual_verify or requires_manual_mapping,
            mean_ocr_confidence=mean_ocr_conf,
            headers=final_headers,
            columns=_build_column_metadata(final_headers, final_rows) if final_headers else [],
            rows=final_rows,
            total_rows=len(final_rows),
            suggested_utr_column=suggested_utr,
            suggested_amount_column=suggested_amount,
            suggested_date_column=suggested_date,
            suggested_description_column=suggested_desc,
            removed_headers_footers=removed_hf,
            pages=pages_meta,
            extracted_text=full_text,
            warnings=unique_warnings,
        )

    def detect_columns(self, file_path: Path, **options: Any) -> list[str]:
        result = self.parse(file_path, use_ocr=bool(options.get("use_ocr", False)))
        return result.headers

    def extract_preview(
        self,
        file_path: Path,
        limit: int = 25,
        offset: int = 0,
        **options: Any,
    ) -> list[dict[str, Any]]:
        result = self.parse(file_path, use_ocr=bool(options.get("use_ocr", False)))
        return result.rows[offset : offset + limit]
