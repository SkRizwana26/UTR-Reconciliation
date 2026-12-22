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
GREEN_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")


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
    # Format financial rows in Summary column B
    for r_idx in range(24, 30):
        cell = ws_sum.cell(row=r_idx, column=2)
        if isinstance(cell.value, (int, float)):
            cell.number_format = CURRENCY_FMT
            cell.alignment = Alignment(horizontal="right")
    ws_sum.cell(row=28, column=2).fill = GREEN_FILL if s.net_variance == 0 else RED_FILL

    # Sheet 2: Matched
    ws_match = wb.create_sheet("Matched")
    ws_match.append(["UTR Number", "Excel Amount", "PDF Amount", "Difference (PDF - Excel)", "Notes"])
    for g in result.transactions:
        if g.status == "MATCHED":
            ws_match.append([
                g.utr_number,
                _to_excel_num(g.excel_amount),
                _to_excel_num(g.pdf_amount),
                _to_excel_num(g.difference),
                " | ".join(g.notes),
            ])
    _finalize_sheet(ws_match, header_row=1, currency_cols=(2, 3, 4))

    # Sheet 3: Mismatches
    ws_mis = wb.create_sheet("Mismatches")
    ws_mis.append([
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
                g.utr_number,
                _to_excel_num(g.excel_amount),
                _to_excel_num(g.pdf_amount),
                _to_excel_num(g.difference),
                _to_excel_num(g.absolute_difference),
                " | ".join(g.notes),
            ])
    _finalize_sheet(ws_mis, header_row=1, currency_cols=(2, 3, 4, 5))
    if ws_mis.max_row >= 2:
        ws_mis.conditional_formatting.add(
            f"D2:D{ws_mis.max_row}",
            CellIsRule(operator="notEqual", formula=["0"], fill=RED_FILL, font=RED_FONT),
        )

    # Sheet 4: Missing
    ws_miss = wb.create_sheet("Missing")
    ws_miss.append(["UTR Number", "Source File", "Amount", "Missing Status", "Notes"])
    for g in result.transactions:
        if g.status == "MISSING_IN_EXCEL":
            src = ", ".join(sorted({r.source_filename for r in g.pdf_transactions if r.source_filename}))
            ws_miss.append([
                g.utr_number,
                src or pdf_filename or "Bank PDF",
                _to_excel_num(g.pdf_amount),
                "MISSING_IN_EXCEL",
                " | ".join(g.notes),
            ])
        elif g.status == "MISSING_IN_PDF":
            src = ", ".join(sorted({r.source_filename for r in g.excel_transactions if r.source_filename}))
            ws_miss.append([
                g.utr_number,
                src or excel_filename or "Excel Ledger",
                _to_excel_num(g.excel_amount),
                "MISSING_IN_PDF",
                " | ".join(g.notes),
            ])
    _finalize_sheet(ws_miss, header_row=1, currency_cols=(3,))
    if ws_miss.max_row >= 2:
        ws_miss.conditional_formatting.add(
            f"D2:D{ws_miss.max_row}",
            CellIsRule(operator="notEqual", formula=['""'], fill=AMBER_FILL),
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
        "UTR Number",
        "Excel Payments",
        "PDF Payments",
        "Aggregated Excel Amount",
        "Aggregated PDF Amount",
        "Difference (PDF - Excel)",
        "Status",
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
                g.utr_number,
                ex_detail or "None",
                pd_detail or "None",
                _to_excel_num(g.excel_amount),
                _to_excel_num(g.pdf_amount),
                _to_excel_num(g.difference),
                g.status,
            ])
    _finalize_sheet(ws_part, header_row=1, currency_cols=(4, 5, 6))

    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def _build_pdf(
    *,
    job_id: str,
    result: ReconciliationEngineResult,
    title: str,
    excel_filename: str | None,
    pdf_filename: str | None,
    reconciliation_date: str,
) -> bytes:
    """Generate a clean PDF report showing only Matched, Mismatched, and Missing UTRs."""
    _ = (excel_filename, pdf_filename)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    y = 66
    timestamp_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def new_page() -> None:
        nonlocal page, y
        page = doc.new_page(width=595, height=842)
        y = 66

    def write_line(
        text: str,
        size: float = 9.5,
        color=(0.06, 0.09, 0.16),
        bold: bool = False,
        extra_gap: float = 4.0,
    ) -> None:
        nonlocal y
        if y > 780:
            new_page()
        page.insert_text(
            (40, y),
            text[:108],
            fontsize=size,
            color=color,
            fontname="hebo" if bold else "helv",
        )
        y += size + extra_gap

    write_line(title, size=15, bold=True, extra_gap=4)
    write_line(f"Date: {reconciliation_date}", size=8.5, color=(0.35, 0.4, 0.48), extra_gap=14)

    matched = [g for g in result.transactions if g.status == "MATCHED"]
    mismatched = [g for g in result.transactions if g.status == "AMOUNT_MISMATCH"]
    missing = [
        g for g in result.transactions if g.status in {"MISSING_IN_EXCEL", "MISSING_IN_PDF"}
    ]
    missing_rrn = [g for g in result.transactions if g.status == "MISSING_RRN"]

    def write_two_col(heading: str, rows: list[tuple[str, str]]) -> None:
        write_line(f"{heading} ({len(rows)})", size=11, bold=True, extra_gap=5)
        if not rows:
            write_line("None", size=9, color=(0.45, 0.5, 0.58), extra_gap=10)
            return
        write_line(f"{'UTR Number':<36} {'Amount':>16}", size=8.5, bold=True, color=(0.2, 0.25, 0.35))
        for utr, amt in rows:
            write_line(f"{utr[:34]:<36} {amt:>16}", size=8.5, extra_gap=3)
        write_line("", size=4, extra_gap=6)

    write_two_col(
        "Matched UTRs",
        [
            (
                g.utr_number,
                format_decimal(g.excel_amount if g.excel_amount is not None else g.pdf_amount) or "-",
            )
            for g in matched
        ],
    )

    write_line(f"Mismatched UTRs ({len(mismatched)})", size=11, bold=True, extra_gap=5)
    if not mismatched:
        write_line("None", size=9, color=(0.45, 0.5, 0.58), extra_gap=10)
    else:
        write_line(
            f"{'UTR Number':<32} {'Excel Amount':>16} {'PDF Amount':>16}",
            size=8.5,
            bold=True,
            color=(0.2, 0.25, 0.35),
        )
        for g in mismatched:
            write_line(
                f"{g.utr_number[:30]:<32} "
                f"{(format_decimal(g.excel_amount) or '-'):>16} "
                f"{(format_decimal(g.pdf_amount) or '-'):>16}",
                size=8.5,
                color=(0.65, 0.1, 0.1),
                extra_gap=3,
            )
        write_line("", size=4, extra_gap=6)

    write_two_col(
        "Missing UTRs",
        [
            (
                g.utr_number,
                format_decimal(g.pdf_amount if g.status == "MISSING_IN_EXCEL" else g.excel_amount) or "-",
            )
            for g in missing
        ],
    )

    if missing_rrn:
        write_two_col(
            "Missing RRN",
            [
                (
                    g.notes[0][:34] if g.notes else "(Empty RRN)",
                    format_decimal(g.pdf_amount if g.pdf_amount is not None else g.excel_amount) or "-",
                )
                for g in missing_rrn
            ],
        )

    # Stamp clean header and footer on every page
    total_pages = doc.page_count
    for idx in range(total_pages):
        p = doc[idx]
        p.draw_line((40, 42), (555, 42), color=(0.8, 0.84, 0.88), width=0.6)
        p.insert_text((40, 34), "UTR RECONCILIATION REPORT", fontsize=7.5, color=(0.4, 0.45, 0.52), fontname="hebo")
        p.insert_text((455, 34), f"ID: {job_id[:8]}", fontsize=7.5, color=(0.4, 0.45, 0.52))
        p.draw_line((40, 800), (555, 800), color=(0.8, 0.84, 0.88), width=0.6)
        p.insert_text((40, 814), f"Generated: {timestamp_str}", fontsize=7.5, color=(0.4, 0.45, 0.52))
        p.insert_text((495, 814), f"Page {idx + 1} of {total_pages}", fontsize=7.5, color=(0.4, 0.45, 0.52))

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
