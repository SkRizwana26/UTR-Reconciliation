"""Production Excel (6-sheet XLSX), CSV, and multi-page PDF reconciliation report builders."""

import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import io
import threading
from uuid import uuid4

import openpyxl
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pymupdf
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.neon import EphemeralReportRow, ensure_ephemeral_schema, get_engine
from app.reconciliation.engine import ReconciledTransactionGroup, ReconciliationEngineResult
from app.schemas.reports import ReportFormat, ReportScope
from app.services.session_store import should_use_neon_ephemeral
from app.utils.normalization import format_decimal

CURRENCY_FMT = "#,##0.00"
HEADER_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
TITLE_FONT = Font(color="0F172A", bold=True, size=14)
SUBTITLE_FONT = Font(color="475569", italic=True, size=9)
RED_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
RED_FONT = Font(color="991B1B", bold=True)
AMBER_FILL = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
AMBER_FONT = Font(color="92400E", bold=True)
GREEN_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
GREEN_FONT = Font(color="166534", bold=True)


def _status_style(status_value: str) -> tuple[PatternFill, Font] | None:
    """Return (fill, font) for Column A status cells only."""
    norm = " ".join(str(status_value or "").upper().replace("_", " ").split())
    if norm in {"MISMATCHED", "AMOUNT MISMATCH"}:
        return RED_FILL, RED_FONT
    if (
        norm in {
            "ONLY IN FILE A",
            "ONLY IN FILE B",
            "MISSING IN EXCEL",
            "MISSING IN PDF",
            "MISSING RRN",
        }
        or norm.startswith("MISSING")
        or norm.startswith("ONLY IN FILE")
    ):
        return AMBER_FILL, AMBER_FONT
    if norm == "MATCHED":
        return GREEN_FILL, GREEN_FONT
    return None


def _apply_status_style_col_a(ws, row_idx: int, status_value: str) -> None:
    """Apply status background and text color exclusively to Column A."""
    style = _status_style(status_value)
    if style is not None:
        fill, font = style
        cell = ws.cell(row=row_idx, column=1)
        cell.fill = fill
        cell.font = font


@dataclass
class GeneratedReport:
    """In-memory generated report artifact."""

    report_id: str
    job_id: str
    format: ReportFormat
    scope: ReportScope
    filename: str
    content_type: str
    content: bytes
    generated_at: datetime


class ReportStore:
    """Ephemeral store for generated report downloads (Neon TTL on serverless, in-memory locally)."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._reports: dict[str, GeneratedReport] = {}

    @staticmethod
    def _resolve_settings(settings: Settings | None) -> Settings:
        return settings if settings is not None else get_settings()

    @staticmethod
    def _ensure_aware(dt: datetime) -> datetime:
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt

    def save(self, report: GeneratedReport, settings: Settings | None = None) -> GeneratedReport:
        cfg = self._resolve_settings(settings)
        if should_use_neon_ephemeral(cfg):
            engine = get_engine(cfg.database_url)
            ensure_ephemeral_schema(engine)
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=cfg.retention_minutes)
            with Session(engine) as db:
                db.add(
                    EphemeralReportRow(
                        report_id=report.report_id,
                        job_id=report.job_id,
                        format=report.format.value,
                        scope=report.scope.value,
                        filename=report.filename,
                        content_type=report.content_type,
                        content=report.content,
                        generated_at=report.generated_at,
                        expires_at=expires_at,
                    )
                )
                db.commit()
            return report

        with self._lock:
            self._reports[report.report_id] = report
            return report

    def get(self, report_id: str, settings: Settings | None = None) -> GeneratedReport | None:
        cfg = self._resolve_settings(settings)
        if should_use_neon_ephemeral(cfg):
            engine = get_engine(cfg.database_url)
            ensure_ephemeral_schema(engine)
            now = datetime.now(timezone.utc)
            with Session(engine) as db:
                row = db.get(EphemeralReportRow, report_id)
                if row is None or self._ensure_aware(row.expires_at) < now:
                    return None
                return GeneratedReport(
                    report_id=row.report_id,
                    job_id=row.job_id,
                    format=ReportFormat(row.format),
                    scope=ReportScope(row.scope),
                    filename=row.filename,
                    content_type=row.content_type,
                    content=row.content,
                    generated_at=self._ensure_aware(row.generated_at),
                )

        with self._lock:
            return self._reports.get(report_id)

    def list_all(self, settings: Settings | None = None) -> list[GeneratedReport]:
        cfg = self._resolve_settings(settings)
        if should_use_neon_ephemeral(cfg):
            engine = get_engine(cfg.database_url)
            ensure_ephemeral_schema(engine)
            now = datetime.now(timezone.utc)
            with Session(engine) as db:
                rows = db.execute(
                    select(EphemeralReportRow)
                    .where(EphemeralReportRow.expires_at >= now)
                    .order_by(EphemeralReportRow.generated_at.desc())
                ).scalars().all()
                return [
                    GeneratedReport(
                        report_id=row.report_id,
                        job_id=row.job_id,
                        format=ReportFormat(row.format),
                        scope=ReportScope(row.scope),
                        filename=row.filename,
                        content_type=row.content_type,
                        content=row.content,
                        generated_at=self._ensure_aware(row.generated_at),
                    )
                    for row in rows
                ]

        with self._lock:
            return sorted(self._reports.values(), key=lambda r: r.generated_at, reverse=True)

    def delete_for_job(self, job_id: str, settings: Settings | None = None) -> None:
        cfg = self._resolve_settings(settings)
        if should_use_neon_ephemeral(cfg):
            engine = get_engine(cfg.database_url)
            ensure_ephemeral_schema(engine)
            with Session(engine) as db:
                db.execute(delete(EphemeralReportRow).where(EphemeralReportRow.job_id == job_id))
                db.commit()
            return

        with self._lock:
            to_delete = [rid for rid, r in self._reports.items() if r.job_id == job_id]
            for rid in to_delete:
                self._reports.pop(rid, None)

    def clear_all(self) -> None:
        with self._lock:
            self._reports.clear()


report_store = ReportStore()


def _filter_groups(
    result: ReconciliationEngineResult,
    scope: ReportScope,
    include_matched: bool,
    include_discrepancies: bool,
) -> list[ReconciledTransactionGroup]:
    groups = result.transactions
    if scope == ReportScope.DISCREPANCIES:
        return [g for g in groups if g.status != "MATCHED"]
    if scope == ReportScope.MISSING:
        return [g for g in groups if g.status in {"MISSING_IN_EXCEL", "MISSING_IN_PDF"}]
    if scope == ReportScope.DUPLICATES:
        return [g for g in groups if g.is_duplicate_in_excel or g.is_duplicate_in_pdf]
    if scope == ReportScope.SUMMARY:
        return []

    filtered: list[ReconciledTransactionGroup] = []
    for g in groups:
        if g.status == "MATCHED" and not include_matched:
            continue
        if g.status != "MATCHED" and not include_discrepancies:
            continue
        filtered.append(g)
    return filtered


def _to_excel_num(val) -> float | str:
    """Convert Decimal to numeric value for Excel formatting (display only; calculations remain Decimal)."""
    if val is None:
        return ""
    return float(val)


def _finalize_sheet(ws, *, header_row: int = 1, currency_cols: tuple[int, ...] = ()) -> None:
    """Apply header styling, freeze panes, auto-filter, currency formatting, and auto column widths."""
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    max_col = ws.max_column or 1
    max_row = ws.max_row or header_row

    for cell in ws[header_row]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", horizontal="left")
    ws.row_dimensions[header_row].height = 22

    if max_row >= header_row and max_col >= 1:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(max_col)}{max_row}"

    for col_idx in currency_cols:
        for r_idx in range(header_row + 1, max_row + 1):
            cell = ws.cell(row=r_idx, column=col_idx)
            if isinstance(cell.value, (int, float)):
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal="right")

    for col_idx in range(1, max_col + 1):
        letter = get_column_letter(col_idx)
        longest = 10
        for r_idx in range(1, min(max_row, 200) + 1):
            val = ws.cell(row=r_idx, column=col_idx).value
            if val is not None:
                longest = max(longest, len(str(val)))
        ws.column_dimensions[letter].width = min(longest + 4, 52)


def _build_csv(
    result: ReconciliationEngineResult,
    scope: ReportScope,
    include_matched: bool,
    include_discrepancies: bool,
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)

    if scope == ReportScope.SUMMARY:
        s = result.summary
        writer.writerow(["Metric", "Value"])
        writer.writerow(["Total Excel Records", s.total_excel_records])
        writer.writerow(["Total PDF Records", s.total_pdf_records])
        writer.writerow(["Unique Excel UTRs", s.unique_excel_utr_count])
        writer.writerow(["Unique PDF UTRs", s.unique_pdf_utr_count])
        writer.writerow(["Matched", s.matched_count])
        writer.writerow(["Amount Mismatch", s.amount_mismatch_count])
        writer.writerow(["Missing in Excel", s.missing_in_excel_count])
        writer.writerow(["Missing in PDF", s.missing_in_pdf_count])
        writer.writerow(["Missing RRN", s.missing_rrn_count])
        writer.writerow(["Duplicate UTRs (Excel)", s.duplicate_utr_excel_count])
        writer.writerow(["Duplicate UTRs (PDF)", s.duplicate_utr_pdf_count])
        writer.writerow(["Partial Payment Matches", s.partial_payment_match_count])
        writer.writerow(["Total Excel Amount", format_decimal(s.total_excel_amount) or "0.00"])
        writer.writerow(["Total PDF Amount", format_decimal(s.total_pdf_amount) or "0.00"])
        writer.writerow(["Total Absolute Discrepancy", format_decimal(s.total_absolute_discrepancy) or "0.00"])
        writer.writerow(["Net Variance (PDF - Excel)", format_decimal(s.net_variance) or "0.00"])
        return buf.getvalue().encode("utf-8-sig")

    writer.writerow([
        "UTR Number",
        "Status",
        "Excel Amount",
        "PDF Amount",
        "Difference (PDF - Excel)",
        "Absolute Difference",
        "Excel Occurrences",
        "PDF Occurrences",
        "Duplicate in Excel",
        "Duplicate in PDF",
        "Partial Payment",
        "Needs Manual Review",
        "Ledger Source Files",
        "Bank Source Files",
        "Notes",
    ])
    for g in _filter_groups(result, scope, include_matched, include_discrepancies):
        ex_files = ", ".join(sorted({r.source_filename for r in g.excel_transactions if r.source_filename}))
        pd_files = ", ".join(sorted({r.source_filename for r in g.pdf_transactions if r.source_filename}))
        writer.writerow([
            g.utr_number,
            g.status,
            format_decimal(g.excel_amount) or "",
            format_decimal(g.pdf_amount) or "",
            format_decimal(g.difference) or "",
            format_decimal(g.absolute_difference) or "",
            g.excel_count,
            g.pdf_count,
            "Yes" if g.is_duplicate_in_excel else "No",
            "Yes" if g.is_duplicate_in_pdf else "No",
            "Yes" if g.is_partial_payment else "No",
            "Yes" if g.needs_manual_review else "No",
            ex_files,
            pd_files,
            " | ".join(g.notes),
        ])
    return buf.getvalue().encode("utf-8-sig")


def _build_xlsx(
    *,
    job_id: str,
    result: ReconciliationEngineResult,
    title: str,
    excel_filename: str | None,
    pdf_filename: str | None,
    reconciliation_date: str,
) -> bytes:
    """Generate a professionally formatted 6-sheet Excel audit workbook."""
    wb = openpyxl.Workbook()
    s = result.summary

    # Sheet 1: Summary
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.append([title, ""])
    ws_sum["A1"].font = TITLE_FONT
    ws_sum.append([f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}", ""])
    ws_sum["A2"].font = SUBTITLE_FONT
    ws_sum.append(["Metric", "Value"])
    summary_rows = [
        ("Reconciliation ID", job_id),
        ("Reconciliation Date", reconciliation_date),
        ("Excel Source File", excel_filename or "N/A"),
        ("PDF Source File", pdf_filename or "N/A"),
        ("Total Excel Records", s.total_excel_records),
        ("Total PDF Records", s.total_pdf_records),
        ("Invalid Excel Records", s.invalid_excel_records),
        ("Invalid PDF Records", s.invalid_pdf_records),
        ("Unique Excel UTRs", s.unique_excel_utr_count),
        ("Unique PDF UTRs", s.unique_pdf_utr_count),
        ("Total Reconciled Groups", s.total_reconciled_groups),
        ("Matched Count", s.matched_count),
        ("Amount Mismatch Count", s.amount_mismatch_count),
        ("Missing in Excel Count", s.missing_in_excel_count),
        ("Missing in PDF Count", s.missing_in_pdf_count),
        ("Missing RRN Count", s.missing_rrn_count),
        ("Duplicate UTRs (Excel)", s.duplicate_utr_excel_count),
        ("Duplicate UTRs (PDF)", s.duplicate_utr_pdf_count),
        ("Partial Payment Matches", s.partial_payment_match_count),
        ("Manual Review Flagged", s.manual_review_count),
        ("Total Excel Amount", _to_excel_num(s.total_excel_amount)),
        ("Total PDF Amount", _to_excel_num(s.total_pdf_amount)),
        ("Total Matched Excel Amount", _to_excel_num(s.total_matched_excel_amount)),
        ("Total Matched PDF Amount", _to_excel_num(s.total_matched_pdf_amount)),
        ("Total Absolute Discrepancy", _to_excel_num(s.total_absolute_discrepancy)),
        ("Net Variance (PDF - Excel)", _to_excel_num(s.net_variance)),
        ("Match Rate (%)", s.match_rate_percent),
    ]
    for label, val in summary_rows:
        ws_sum.append([label, val])
    _finalize_sheet(ws_sum, header_row=3, currency_cols=())
    # Format financial rows in Summary column B (no status fill on columns B+)
    for r_idx in range(24, 30):
        cell = ws_sum.cell(row=r_idx, column=2)
        if isinstance(cell.value, (int, float)):
            cell.number_format = CURRENCY_FMT
            cell.alignment = Alignment(horizontal="right")

    # Sheet 2: Matched
    ws_match = wb.create_sheet("Matched")
    ws_match.append(["Status", "UTR Number", "Excel Amount", "PDF Amount", "Difference (PDF - Excel)", "Notes"])
    for g in result.transactions:
        if g.status == "MATCHED":
            ws_match.append([
                g.status,
                g.utr_number,
                _to_excel_num(g.excel_amount),
                _to_excel_num(g.pdf_amount),
                _to_excel_num(g.difference),
                " | ".join(g.notes),
            ])
            _apply_status_style_col_a(ws_match, ws_match.max_row, g.status)
    _finalize_sheet(ws_match, header_row=1, currency_cols=(3, 4, 5))

    # Sheet 3: Mismatches
    ws_mis = wb.create_sheet("Mismatches")
    ws_mis.append([
        "Status",
        "UTR Number",
        "Excel Amount",
        "PDF Amount",
        "Difference (PDF - Excel)",
        "Absolute Difference",
        "Notes",
    ])
    for g in result.transactions:
        if g.status == "AMOUNT_MISMATCH":
            ws_mis.append([
                g.status,
                g.utr_number,
                _to_excel_num(g.excel_amount),
                _to_excel_num(g.pdf_amount),
                _to_excel_num(g.difference),
                _to_excel_num(g.absolute_difference),
                " | ".join(g.notes),
            ])
            _apply_status_style_col_a(ws_mis, ws_mis.max_row, g.status)
    _finalize_sheet(ws_mis, header_row=1, currency_cols=(3, 4, 5, 6))
    if ws_mis.max_row >= 2:
        ws_mis.conditional_formatting.add(
            f"A2:A{ws_mis.max_row}",
            CellIsRule(operator="notEqual", formula=['""'], fill=RED_FILL, font=RED_FONT),
        )

    # Sheet 4: Missing
    ws_miss = wb.create_sheet("Missing")
    ws_miss.append(["Status", "UTR Number", "Source File", "Amount", "Notes"])
    for g in result.transactions:
        if g.status == "MISSING_IN_EXCEL":
            src = ", ".join(sorted({r.source_filename for r in g.pdf_transactions if r.source_filename}))
            ws_miss.append([
                "MISSING_IN_EXCEL",
                g.utr_number,
                src or pdf_filename or "Bank PDF",
                _to_excel_num(g.pdf_amount),
                " | ".join(g.notes),
            ])
            _apply_status_style_col_a(ws_miss, ws_miss.max_row, "MISSING_IN_EXCEL")
        elif g.status == "MISSING_IN_PDF":
            src = ", ".join(sorted({r.source_filename for r in g.excel_transactions if r.source_filename}))
            ws_miss.append([
                "MISSING_IN_PDF",
                g.utr_number,
                src or excel_filename or "Excel Ledger",
                _to_excel_num(g.excel_amount),
                " | ".join(g.notes),
            ])
            _apply_status_style_col_a(ws_miss, ws_miss.max_row, "MISSING_IN_PDF")
    _finalize_sheet(ws_miss, header_row=1, currency_cols=(4,))
    if ws_miss.max_row >= 2:
        ws_miss.conditional_formatting.add(
            f"A2:A{ws_miss.max_row}",
            CellIsRule(operator="notEqual", formula=['""'], fill=AMBER_FILL, font=AMBER_FONT),
        )

    # Sheet 5: Duplicates
    ws_dup = wb.create_sheet("Duplicates")
    ws_dup.append([
        "UTR Number",
        "Source",
        "Occurrence Count",
        "Row #",
        "Page #",
        "Raw UTR",
        "Amount",
        "Date",
        "Description",
    ])
    for d in result.duplicates:
        for row in d.excel_transactions:
            ws_dup.append([
                d.utr_number,
                "Excel",
                d.excel_count,
                row.row_number,
                "",
                row.raw_utr,
                _to_excel_num(row.amount),
                row.date or "",
                row.description or "",
            ])
        for row in d.pdf_transactions:
            ws_dup.append([
                d.utr_number,
                "Bank PDF",
                d.pdf_count,
                row.row_number,
                row.page_number or "",
                row.raw_utr,
                _to_excel_num(row.amount),
                row.date or "",
                row.description or "",
            ])
    _finalize_sheet(ws_dup, header_row=1, currency_cols=(7,))

    # Sheet 6: Partial Payments
    ws_part = wb.create_sheet("Partial Payments")
    ws_part.append([
        "Status",
        "UTR Number",
        "Excel Payments",
        "PDF Payments",
        "Aggregated Excel Amount",
        "Aggregated PDF Amount",
        "Difference (PDF - Excel)",
    ])
    for g in result.transactions:
        if g.is_partial_payment or g.is_aggregated:
            ex_detail = "; ".join(
                f"R{r.row_number}: {format_decimal(r.amount)}" for r in g.excel_transactions
            )
            pd_detail = "; ".join(
                f"P{r.page_number or 1}R{r.row_number}: {format_decimal(r.amount)}"
                for r in g.pdf_transactions
            )
            ws_part.append([
                g.status,
                g.utr_number,
                ex_detail or "None",
                pd_detail or "None",
                _to_excel_num(g.excel_amount),
                _to_excel_num(g.pdf_amount),
                _to_excel_num(g.difference),
            ])
            _apply_status_style_col_a(ws_part, ws_part.max_row, g.status)
    _finalize_sheet(ws_part, header_row=1, currency_cols=(5, 6, 7))

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _group_dates(g: ReconciledTransactionGroup) -> str:
    dates: list[str] = []
    for r in g.excel_transactions + g.pdf_transactions:
        if r.date and r.date.strip() and r.date.strip() not in dates:
            dates.append(r.date.strip())
    return ", ".join(dates) if dates else "-"


def _group_sources(g: ReconciledTransactionGroup) -> str:
    files: list[str] = []
    for r in g.excel_transactions + g.pdf_transactions:
        if r.source_filename and r.source_filename.strip() and r.source_filename.strip() not in files:
            files.append(r.source_filename.strip())
    return ", ".join(files) if files else "-"


def _fit_text(text: str, max_width: float, fontsize: float, fontname: str = "helv") -> str:
    """Truncate text smoothly with an ellipsis so it never overflows its PDF column."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return ""
    if pymupdf.get_text_length(cleaned, fontname=fontname, fontsize=fontsize) <= max_width:
        return cleaned
    ellipsis = "..."
    lo, hi = 0, len(cleaned)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        cand = cleaned[:mid] + ellipsis
        if pymupdf.get_text_length(cand, fontname=fontname, fontsize=fontsize) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return (cleaned[:lo] + ellipsis) if lo > 0 else ""


def _build_pdf(
    *,
    job_id: str,
    result: ReconciliationEngineResult,
    title: str,
    excel_filename: str | None,
    pdf_filename: str | None,
    reconciliation_date: str,
) -> bytes:
    """Generate a multi-page Landscape PDF reconciliation report in exact audit order:

    1. Amount Mismatch Records (Red)
    2. Missing Transaction Records (Yellow/Amber: Missing in Excel, Missing in PDF, Missing RRN)
    3. Matched Transactions (Green)
    4. Duplicate Transactions (when present)
    5. Summary
    """
    _ = (excel_filename, pdf_filename)
    doc = pymupdf.open()
    page_w, page_h = 842.0, 595.0  # A4 Landscape
    margin_x = 36.0
    max_y = 542.0
    page = doc.new_page(width=page_w, height=page_h)
    y = 64.0
    timestamp_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    COLOR_NAVY = (0.06, 0.09, 0.16)
    COLOR_SLATE = (0.35, 0.40, 0.48)
    COLOR_HEADER_BG = (0.06, 0.09, 0.16)
    COLOR_WHITE = (1.0, 1.0, 1.0)
    COLOR_RED = (0.65, 0.10, 0.10)
    COLOR_RED_BG = (0.996, 0.918, 0.918)
    COLOR_AMBER = (0.58, 0.36, 0.02)
    COLOR_AMBER_BG = (0.996, 0.953, 0.780)
    COLOR_GREEN = (0.06, 0.45, 0.22)
    COLOR_GREEN_BG = (0.863, 0.988, 0.906)
    COLOR_DUP_BG = (0.945, 0.961, 0.976)

    def new_page() -> None:
        nonlocal page, y
        page = doc.new_page(width=page_w, height=page_h)
        y = 64.0

    def draw_section_heading(label: str, accent_color=COLOR_NAVY) -> None:
        nonlocal y
        if y + 36.0 > max_y:
            new_page()
        page.insert_text((margin_x, y), label, fontsize=11, color=accent_color, fontname="hebo")
        y += 5.0
        page.draw_line((margin_x, y), (page_w - margin_x, y), color=accent_color, width=0.9)
        y += 12.0

    def draw_table_header(cols: list[tuple[str, float, float, str]]) -> None:
        nonlocal y
        row_h = 16.0
        page.draw_rect(
            pymupdf.Rect(margin_x, y - 11.0, page_w - margin_x, y + row_h - 11.0),
            color=None,
            fill=COLOR_HEADER_BG,
        )
        for label, x_pos, width, align in cols:
            txt = _fit_text(label, width, 8.0, "hebo")
            if align == "right":
                tw = pymupdf.get_text_length(txt, fontname="hebo", fontsize=8.0)
                page.insert_text((x_pos + width - tw, y), txt, fontsize=8.0, color=COLOR_WHITE, fontname="hebo")
            else:
                page.insert_text((x_pos, y), txt, fontsize=8.0, color=COLOR_WHITE, fontname="hebo")
        y += row_h + 2.0

    def draw_table_row(
        cols: list[tuple[str, float, float, str]],
        values: list[str],
        *,
        text_color=COLOR_NAVY,
        fill_color=None,
        repeat_header_title: str | None = None,
    ) -> None:
        nonlocal y
        row_h = 14.5
        if y + row_h > max_y:
            new_page()
            if repeat_header_title:
                page.insert_text((margin_x, y), f"{repeat_header_title} (continued)", fontsize=9.5, color=COLOR_SLATE, fontname="hebo")
                y += 14.0
            draw_table_header(cols)

        if fill_color is not None:
            page.draw_rect(
                pymupdf.Rect(margin_x, y - 10.0, page_w - margin_x, y + row_h - 10.0),
                color=None,
                fill=fill_color,
            )
        for (_, x_pos, width, align), val in zip(cols, values):
            txt = _fit_text(val, width, 8.0, "helv")
            if align == "right":
                tw = pymupdf.get_text_length(txt, fontname="helv", fontsize=8.0)
                page.insert_text((x_pos + width - tw, y), txt, fontsize=8.0, color=text_color, fontname="helv")
            else:
                page.insert_text((x_pos, y), txt, fontsize=8.0, color=text_color, fontname="helv")
        y += row_h

    # Title Block
    page.insert_text((margin_x, y), title, fontsize=15, color=COLOR_NAVY, fontname="hebo")
    y += 16.0
    page.insert_text(
        (margin_x, y),
        f"Reconciliation Date: {reconciliation_date}   |   Generated: {timestamp_str}",
        fontsize=8.5,
        color=COLOR_SLATE,
        fontname="helv",
    )
    y += 20.0

    mismatched = [g for g in result.transactions if g.status == "AMOUNT_MISMATCH"]
    missing_all = [
        g for g in result.transactions if g.status in {"MISSING_IN_EXCEL", "MISSING_IN_PDF", "MISSING_RRN"}
    ]
    matched = [g for g in result.transactions if g.status == "MATCHED"]
    duplicates = list(result.duplicates)

    # SECTION 1 - AMOUNT MISMATCH RECORDS (Red)
    sec1_title = f"SECTION 1 - AMOUNT MISMATCH RECORDS ({len(mismatched)})"
    draw_section_heading(sec1_title, COLOR_RED)
    if not mismatched:
        page.insert_text((margin_x, y), "None — zero amount mismatches detected.", fontsize=9.0, color=COLOR_SLATE, fontname="helv")
        y += 18.0
    else:
        cols_sec1 = [
            ("UTR Number", 40.0, 120.0, "left"),
            ("Excel Amt", 166.0, 82.0, "right"),
            ("PDF Amt", 254.0, 82.0, "right"),
            ("Diff (PDF-Ex)", 342.0, 82.0, "right"),
            ("Date", 432.0, 84.0, "left"),
            ("Source File(s)", 522.0, 174.0, "left"),
            ("Status", 702.0, 96.0, "left"),
        ]
        draw_table_header(cols_sec1)
        for g in mismatched:
            draw_table_row(
                cols_sec1,
                [
                    g.utr_number,
                    format_decimal(g.excel_amount) or "-",
                    format_decimal(g.pdf_amount) or "-",
                    format_decimal(g.difference) or "-",
                    _group_dates(g),
                    _group_sources(g),
                    "AMOUNT MISMATCH",
                ],
                text_color=COLOR_RED,
                fill_color=COLOR_RED_BG,
                repeat_header_title=sec1_title,
            )
        y += 10.0

    # SECTION 2 - MISSING TRANSACTION RECORDS (Yellow / Amber)
    sec2_title = f"SECTION 2 - MISSING TRANSACTION RECORDS ({len(missing_all)})"
    draw_section_heading(sec2_title, COLOR_AMBER)
    if not missing_all:
        page.insert_text((margin_x, y), "None — no missing transactions detected.", fontsize=9.0, color=COLOR_SLATE, fontname="helv")
        y += 18.0
    else:
        cols_sec2 = [
            ("UTR / RRN", 40.0, 120.0, "left"),
            ("Missing Status & Source", 166.0, 185.0, "left"),
            ("Amount", 357.0, 86.0, "right"),
            ("Date", 451.0, 84.0, "left"),
            ("Source File(s)", 541.0, 150.0, "left"),
            ("Notes", 697.0, 102.0, "left"),
        ]
        draw_table_header(cols_sec2)
        for g in missing_all:
            if g.status == "MISSING_IN_EXCEL":
                status_label = "Missing in Excel (Bank Only)"
                amt_val = format_decimal(g.pdf_amount) or "-"
                utr_label = g.utr_number or "-"
            elif g.status == "MISSING_IN_PDF":
                status_label = "Missing in PDF (Ledger Only)"
                amt_val = format_decimal(g.excel_amount) or "-"
                utr_label = g.utr_number or "-"
            else:
                src_side = "Bank" if g.pdf_count > 0 else "Ledger"
                status_label = f"Missing RRN ({src_side})"
                amt_val = format_decimal(g.pdf_amount if g.pdf_amount is not None else g.excel_amount) or "-"
                utr_label = "(Missing RRN)"

            draw_table_row(
                cols_sec2,
                [
                    utr_label,
                    status_label,
                    amt_val,
                    _group_dates(g),
                    _group_sources(g),
                    " ".join(g.notes) if g.notes else "-",
                ],
                text_color=COLOR_AMBER,
                fill_color=COLOR_AMBER_BG,
                repeat_header_title=sec2_title,
            )
        y += 10.0

    # SECTION 3 - MATCHED TRANSACTIONS (Green)
    sec3_title = f"SECTION 3 - MATCHED TRANSACTIONS ({len(matched)})"
    draw_section_heading(sec3_title, COLOR_GREEN)
    if not matched:
        page.insert_text((margin_x, y), "None", fontsize=9.0, color=COLOR_SLATE, fontname="helv")
        y += 18.0
    else:
        cols_sec3 = [
            ("UTR Number", 40.0, 130.0, "left"),
            ("Excel Amt", 176.0, 90.0, "right"),
            ("PDF Amt", 272.0, 90.0, "right"),
            ("Date", 372.0, 92.0, "left"),
            ("Source File(s)", 470.0, 224.0, "left"),
            ("Status", 702.0, 96.0, "left"),
        ]
        draw_table_header(cols_sec3)
        for g in matched:
            draw_table_row(
                cols_sec3,
                [
                    g.utr_number,
                    format_decimal(g.excel_amount) or "-",
                    format_decimal(g.pdf_amount) or "-",
                    _group_dates(g),
                    _group_sources(g),
                    "MATCHED",
                ],
                text_color=COLOR_GREEN,
                fill_color=COLOR_GREEN_BG,
                repeat_header_title=sec3_title,
            )
        y += 10.0

    # SECTION 4 - DUPLICATE TRANSACTIONS (only if duplicates exist)
    if duplicates:
        sec4_title = f"SECTION 4 - DUPLICATE TRANSACTIONS ({len(duplicates)})"
        draw_section_heading(sec4_title, COLOR_NAVY)
        cols_sec4 = [
            ("UTR Number", 40.0, 140.0, "left"),
            ("Excel # / Total", 186.0, 120.0, "right"),
            ("PDF # / Total", 312.0, 120.0, "right"),
            ("Source File(s)", 442.0, 210.0, "left"),
            ("Review", 658.0, 140.0, "left"),
        ]
        draw_table_header(cols_sec4)
        for d in duplicates:
            files: list[str] = []
            for r in d.excel_transactions + d.pdf_transactions:
                if r.source_filename and r.source_filename not in files:
                    files.append(r.source_filename)
            draw_table_row(
                cols_sec4,
                [
                    d.utr_number,
                    f"{d.excel_count} / {format_decimal(d.excel_total) or '0.00'}",
                    f"{d.pdf_count} / {format_decimal(d.pdf_total) or '0.00'}",
                    ", ".join(files) if files else "-",
                    "Manual Review" if d.needs_manual_review else "Aggregated",
                ],
                text_color=COLOR_NAVY,
                fill_color=COLOR_DUP_BG,
                repeat_header_title=sec4_title,
            )
        y += 10.0

    # SECTION 5 - SUMMARY
    s = result.summary
    sec5_title = "SECTION 5 - SUMMARY"
    draw_section_heading(sec5_title, COLOR_NAVY)
    cols_sec5 = [
        ("Metric", 40.0, 360.0, "left"),
        ("Value", 408.0, 220.0, "right"),
    ]
    draw_table_header(cols_sec5)
    summary_items = [
        ("Total Excel Records", str(s.total_excel_records), COLOR_NAVY),
        ("Total Bank (PDF) Records", str(s.total_pdf_records), COLOR_NAVY),
        ("Total Matched Records", str(s.matched_count), COLOR_GREEN),
        ("Total Amount Mismatches", str(s.amount_mismatch_count), COLOR_RED if s.amount_mismatch_count > 0 else COLOR_NAVY),
        ("Total Missing in Excel", str(s.missing_in_excel_count), COLOR_AMBER if s.missing_in_excel_count > 0 else COLOR_NAVY),
        ("Total Missing in PDF", str(s.missing_in_pdf_count), COLOR_AMBER if s.missing_in_pdf_count > 0 else COLOR_NAVY),
        ("Total Missing RRN", str(s.missing_rrn_count), COLOR_AMBER if s.missing_rrn_count > 0 else COLOR_NAVY),
        (
            "Total Duplicate UTRs",
            f"{s.duplicate_utr_excel_count + s.duplicate_utr_pdf_count} (Excel: {s.duplicate_utr_excel_count}, PDF: {s.duplicate_utr_pdf_count})",
            COLOR_NAVY,
        ),
        ("Total Discrepancy Amount", format_decimal(s.total_absolute_discrepancy) or "0.00", COLOR_NAVY),
        (
            "Net Variance (Matched UTRs: PDF - Excel)",
            format_decimal(s.net_variance) or "0.00",
            COLOR_GREEN if s.net_variance == 0 else COLOR_RED,
        ),
    ]
    for label, val, txt_col in summary_items:
        draw_table_row(
            cols_sec5,
            [label, val],
            text_color=txt_col,
            repeat_header_title=sec5_title,
        )

    # Stamp clean header and footer on every page
    total_pages = doc.page_count
    for idx in range(total_pages):
        p = doc[idx]
        p.draw_line((margin_x, 42), (page_w - margin_x, 42), color=(0.8, 0.84, 0.88), width=0.6)
        p.insert_text((margin_x, 34), "UTR RECONCILIATION REPORT", fontsize=7.5, color=(0.4, 0.45, 0.52), fontname="hebo")
        p.insert_text((page_w - margin_x - 80, 34), f"ID: {job_id[:8]}", fontsize=7.5, color=(0.4, 0.45, 0.52))
        p.draw_line((margin_x, page_h - 36), (page_w - margin_x, page_h - 36), color=(0.8, 0.84, 0.88), width=0.6)
        p.insert_text((margin_x, page_h - 22), f"Generated: {timestamp_str}", fontsize=7.5, color=(0.4, 0.45, 0.52))
        p.insert_text((page_w - margin_x - 75, page_h - 22), f"Page {idx + 1} of {total_pages}", fontsize=7.5, color=(0.4, 0.45, 0.52))

    data = doc.tobytes()
    doc.close()
    return data


def generate_reconciliation_report(
    *,
    job_id: str,
    result: ReconciliationEngineResult,
    fmt: ReportFormat,
    scope: ReportScope,
    include_matched: bool,
    include_discrepancies: bool,
    include_summary_sheet: bool = True,  # Kept for API signature compatibility
    title: str | None = None,
    excel_filename: str | None = None,
    pdf_filename: str | None = None,
    reconciliation_date: str | None = None,
    settings: Settings | None = None,
) -> GeneratedReport:
    """Create a real XLSX (6-sheet), CSV, or multi-page PDF export artifact."""
    _ = include_summary_sheet
    report_title = title or f"UTR Reconciliation Report ({job_id[:8]})"
    recon_date = reconciliation_date or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"utr_reconciliation_{scope.value}_{job_id[:8]}_{stamp}.{fmt.value}"

    if fmt == ReportFormat.CSV:
        content = _build_csv(result, scope, include_matched, include_discrepancies)
        content_type = "text/csv; charset=utf-8"
    elif fmt == ReportFormat.PDF:
        content = _build_pdf(
            job_id=job_id,
            result=result,
            title=report_title,
            excel_filename=excel_filename,
            pdf_filename=pdf_filename,
            reconciliation_date=recon_date,
        )
        content_type = "application/pdf"
    else:
        content = _build_xlsx(
            job_id=job_id,
            result=result,
            title=report_title,
            excel_filename=excel_filename,
            pdf_filename=pdf_filename,
            reconciliation_date=recon_date,
        )
        content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    report = GeneratedReport(
        report_id=uuid4().hex,
        job_id=job_id,
        format=fmt,
        scope=scope,
        filename=filename,
        content_type=content_type,
        content=content,
        generated_at=datetime.now(timezone.utc),
    )
    return report_store.save(report, settings=settings)
