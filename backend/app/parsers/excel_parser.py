"""Excel (.xlsx, .xls) and CSV parser preserving exact UTR strings and precision."""

import csv
from dataclasses import dataclass, field
import io
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

from app.core.exceptions import FileValidationError
from app.parsers.base import BaseDocumentParser
from app.utils.normalization import (
    AMOUNT_COLUMN_ALIASES,
    DATE_COLUMN_ALIASES,
    DESCRIPTION_COLUMN_ALIASES,
    UTR_COLUMN_ALIASES,
    deduplicate_headers,
    detect_amount_column,
    detect_date_column,
    detect_description_column,
    detect_utr_column,
    normalize_amount,
    normalize_header_key,
    raw_cell_to_str,
)


@dataclass
class DetectedColumnInfo:
    """Metadata describing a parsed column."""

    name: str
    inferred_type: str  # "string" | "currency" | "date" | "number" | "unknown"
    sample_values: list[str] = field(default_factory=list)
    null_count: int = 0


@dataclass
class ExcelExtractionResult:
    """Complete structured output from parsing an Excel or CSV file."""

    file_type: str  # "xlsx" | "xls" | "csv"
    sheet_names: list[str]
    selected_sheet: str
    header_row_index: int  # 1-based row index in source sheet
    headers: list[str]
    columns: list[DetectedColumnInfo]
    rows: list[dict[str, Any]]  # Each row includes "_row_number" for audit
    total_rows: int
    suggested_utr_column: str | None
    suggested_amount_column: str | None
    suggested_date_column: str | None
    suggested_description_column: str | None
    warnings: list[str] = field(default_factory=list)


def _score_header_row(row_values: list[str]) -> int:
    """Score a candidate row based on recognizable financial header tokens."""
    all_aliases = (
        set(UTR_COLUMN_ALIASES)
        | set(AMOUNT_COLUMN_ALIASES)
        | set(DATE_COLUMN_ALIASES)
        | set(DESCRIPTION_COLUMN_ALIASES)
    )
    score = 0
    non_empty = 0
    for val in row_values:
        cleaned = normalize_header_key(val)
        if not cleaned:
            continue
        non_empty += 1
        if cleaned in all_aliases:
            score += 5
        elif any(alias in cleaned for alias in UTR_COLUMN_ALIASES + AMOUNT_COLUMN_ALIASES):
            score += 3
    # Require at least 2 non-empty cells to consider as header
    if non_empty < 2:
        return 0
    return score + non_empty


def _pick_header_row_index(raw_rows: list[list[str]], max_scan: int = 10) -> int:
    """Return 0-based index of the most likely header row."""
    best_idx = 0
    best_score = -1
    limit = min(len(raw_rows), max_scan)
    for idx in range(limit):
        row = raw_rows[idx]
        if not any(cell.strip() for cell in row):
            continue
        score = _score_header_row(row)
        # Prefer first high-scoring row if tied with alias hits
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


def _infer_column_type(values: list[str]) -> str:
    """Lightweight type inference for UI column previews."""
    non_empty = [v for v in values if v.strip()]
    if not non_empty:
        return "unknown"
    sample = non_empty[:25]
    amount_hits = sum(1 for v in sample if normalize_amount(v).valid)
    if amount_hits == len(sample):
        if any(any(ch in v for ch in ("₹", "$", "€", "£", ",", ".")) for v in sample):
            return "currency"
        return "number"
    return "string"


def _build_column_metadata(headers: list[str], rows: list[dict[str, Any]]) -> list[DetectedColumnInfo]:
    metadata: list[DetectedColumnInfo] = []
    for header in headers:
        values = [str(r.get(header, "") or "") for r in rows]
        null_count = sum(1 for v in values if not v.strip())
        samples = [v for v in values if v.strip()][:3]
        metadata.append(
            DetectedColumnInfo(
                name=header,
                inferred_type=_infer_column_type(values),
                sample_values=samples,
                null_count=null_count,
            )
        )
    return metadata


def _process_raw_matrix(
    *,
    raw_rows: list[list[str]],
    file_type: str,
    sheet_names: list[str],
    selected_sheet: str,
    initial_warnings: list[str],
) -> ExcelExtractionResult:
    warnings = list(initial_warnings)

    if not raw_rows or not any(any(cell.strip() for cell in row) for row in raw_rows):
        raise FileValidationError(
            "The selected file or worksheet contains no readable data.",
            code="EMPTY_DATASET",
        )

    # Normalize rectangular width
    max_cols = max((len(r) for r in raw_rows), default=0)
    padded = [r + [""] * (max_cols - len(r)) for r in raw_rows]

    header_idx = _pick_header_row_index(padded)
    raw_header_row = padded[header_idx]
    data_matrix = padded[header_idx + 1 :]

    # Filter out columns that have both blank header and zero non-empty data cells
    keep_col_indices: list[int] = []
    for col_idx in range(max_cols):
        header_text = raw_header_row[col_idx].strip()
        has_data = any(row[col_idx].strip() for row in data_matrix)
        if header_text or has_data:
            keep_col_indices.append(col_idx)

    if not keep_col_indices:
        raise FileValidationError(
            "No populated columns were detected in the selected worksheet.",
            code="EMPTY_COLUMNS",
        )

    trimmed_headers = [raw_header_row[i] for i in keep_col_indices]
    headers = deduplicate_headers(trimmed_headers)

    if len(set(h.strip() for h in trimmed_headers if h.strip())) < len(
        [h for h in trimmed_headers if h.strip()]
    ):
        warnings.append("Duplicate column headers were detected and disambiguated with numeric suffixes.")

    rows: list[dict[str, Any]] = []
    for offset, raw_row in enumerate(data_matrix):
        values = [raw_row[i].strip() for i in keep_col_indices]
        if not any(values):
            continue  # Skip completely empty row
        record: dict[str, Any] = {"_row_number": header_idx + offset + 2}  # 1-based Excel row number
        for header, val in zip(headers, values):
            record[header] = val
        rows.append(record)

    suggested_utr = detect_utr_column(headers, rows=rows)
    suggested_amount = detect_amount_column(headers)
    suggested_date = detect_date_column(headers)
    suggested_desc = detect_description_column(headers)

    if not rows:
        warnings.append("Headers were detected, but no transaction data rows were found.")

    return ExcelExtractionResult(
        file_type=file_type,
        sheet_names=sheet_names,
        selected_sheet=selected_sheet,
        header_row_index=header_idx + 1,
        headers=headers,
        columns=_build_column_metadata(headers, rows),
        rows=rows,
        total_rows=len(rows),
        suggested_utr_column=suggested_utr,
        suggested_amount_column=suggested_amount,
        suggested_date_column=suggested_date,
        suggested_description_column=suggested_desc,
        warnings=warnings,
    )


class ExcelParser(BaseDocumentParser):
    """Production parser for .xlsx, .xls, and .csv financial ledgers."""

    def list_sheets(self, file_path: Path) -> list[str]:
        """Return available worksheet names (or ['CSV'] for CSV files)."""
        ext = file_path.suffix.lower()
        if ext == ".csv":
            return ["CSV"]
        if ext == ".xlsx":
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            try:
                return list(wb.sheetnames)
            finally:
                wb.close()
        if ext == ".xls":
            excel_file = pd.ExcelFile(file_path, engine="xlrd")
            try:
                return [str(name) for name in excel_file.sheet_names]
            finally:
                excel_file.close()
        raise FileValidationError(f"Unsupported spreadsheet format: '{ext}'.")

    def parse(
        self,
        file_path: Path,
        *,
        sheet_name: str | None = None,
    ) -> ExcelExtractionResult:
        """Parse an Excel or CSV file preserving string UTRs and exact numeric digits."""
        ext = file_path.suffix.lower()
        if ext == ".xlsx":
            return self._parse_xlsx(file_path, sheet_name=sheet_name)
        if ext == ".xls":
            return self._parse_xls(file_path, sheet_name=sheet_name)
        if ext == ".csv":
            return self._parse_csv(file_path)
        raise FileValidationError(f"Unsupported spreadsheet extension '{ext}'.")

    def _parse_xlsx(self, file_path: Path, *, sheet_name: str | None = None) -> ExcelExtractionResult:
        warnings: list[str] = []
        precision_warning_added = False
        try:
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
        except Exception as exc:
            raise FileValidationError(
                f"Unable to read Excel (.xlsx) workbook: {exc.__class__.__name__}.",
                code="CORRUPT_EXCEL",
            ) from exc

        try:
            sheet_names = list(wb.sheetnames)
            if not sheet_names:
                raise FileValidationError("Workbook contains no worksheets.", code="EMPTY_DATASET")

            if sheet_name:
                if sheet_name not in sheet_names:
                    raise FileValidationError(
                        f"Worksheet '{sheet_name}' not found. Available sheets: {', '.join(sheet_names)}.",
                        code="SHEET_NOT_FOUND",
                        details={"available_sheets": sheet_names},
                    )
                selected = sheet_name
            else:
                selected = sheet_names[0]

            ws = wb[selected]
            raw_rows: list[list[str]] = []
            for row in ws.iter_rows(values_only=True):
                converted: list[str] = []
                for cell in row:
                    text, warn = raw_cell_to_str(cell)
                    if warn and not precision_warning_added:
                        warnings.append(warn)
                        precision_warning_added = True
                    converted.append(text)
                raw_rows.append(converted)
        finally:
            wb.close()

        return _process_raw_matrix(
            raw_rows=raw_rows,
            file_type="xlsx",
            sheet_names=sheet_names,
            selected_sheet=selected,
            initial_warnings=warnings,
        )

    def _parse_xls(self, file_path: Path, *, sheet_name: str | None = None) -> ExcelExtractionResult:
        warnings: list[str] = []
        try:
            excel_file = pd.ExcelFile(file_path, engine="xlrd")
        except Exception as exc:
            raise FileValidationError(
                f"Unable to read legacy Excel (.xls) file: {exc.__class__.__name__}.",
                code="CORRUPT_EXCEL",
            ) from exc

        try:
            sheet_names = [str(name) for name in excel_file.sheet_names]
            if not sheet_names:
                raise FileValidationError("Workbook contains no worksheets.", code="EMPTY_DATASET")

            if sheet_name:
                if sheet_name not in sheet_names:
                    raise FileValidationError(
                        f"Worksheet '{sheet_name}' not found. Available sheets: {', '.join(sheet_names)}.",
                        code="SHEET_NOT_FOUND",
                        details={"available_sheets": sheet_names},
                    )
                selected = sheet_name
            else:
                selected = sheet_names[0]

            df = pd.read_excel(
                excel_file,
                sheet_name=selected,
                header=None,
                dtype=str,
                keep_default_na=False,
            )
            raw_rows = [[str(cell).strip() for cell in row] for row in df.values.tolist()]
        finally:
            excel_file.close()

        return _process_raw_matrix(
            raw_rows=raw_rows,
            file_type="xls",
            sheet_names=sheet_names,
            selected_sheet=selected,
            initial_warnings=warnings,
        )

    def _parse_csv(self, file_path: Path) -> ExcelExtractionResult:
        warnings: list[str] = []
        raw_bytes = file_path.read_bytes()
        if not raw_bytes.strip():
            raise FileValidationError("Uploaded CSV file is empty.", code="EMPTY_DATASET")

        decoded: str | None = None
        used_encoding = "utf-8-sig"
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                decoded = raw_bytes.decode(enc)
                used_encoding = enc
                break
            except UnicodeDecodeError:
                continue

        if decoded is None:
            raise FileValidationError("Unable to decode CSV text encoding.", code="ENCODING_ERROR")

        if used_encoding not in {"utf-8-sig", "utf-8"}:
            warnings.append(f"CSV decoded using fallback encoding '{used_encoding}'.")

        reader = csv.reader(io.StringIO(decoded))
        raw_rows = [[cell.strip() for cell in row] for row in reader]

        return _process_raw_matrix(
            raw_rows=raw_rows,
            file_type="csv",
            sheet_names=["CSV"],
            selected_sheet="CSV",
            initial_warnings=warnings,
        )

    def detect_columns(self, file_path: Path, **options: Any) -> list[str]:
        result = self.parse(file_path, sheet_name=options.get("sheet_name"))
        return result.headers

    def extract_preview(
        self,
        file_path: Path,
        limit: int = 25,
        offset: int = 0,
        **options: Any,
    ) -> list[dict[str, Any]]:
        result = self.parse(file_path, sheet_name=options.get("sheet_name"))
        return result.rows[offset : offset + limit]
