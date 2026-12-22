"""Decimal-safe UTR reconciliation, duplicate detection, and partial payment engine.

Complexity: O(N + M) via hash-indexed grouping on normalized UTR strings.
Arithmetic: Python ``Decimal`` exclusively — zero floating-point math.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
import time
from typing import Any

from app.utils.normalization import (
    format_decimal,
    normalize_amount,
    normalize_utr,
)

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class ReconciliationOptions:
    """Configurable rules controlling UTR matching and partial payment handling."""

    amount_tolerance: Decimal = ZERO
    case_sensitive_utr: bool = False
    strip_separators: bool = True
    detect_duplicates: bool = True
    aggregate_partial_payments: bool = True


@dataclass
class NormalizedTransactionRow:
    """Single normalized source record retaining original audit fields."""

    source: str  # "excel" | "pdf"
    row_number: int
    page_number: int | None
    raw_utr: str
    normalized_utr: str | None
    raw_amount: str
    amount: Decimal | None
    date: str | None
    description: str | None
    valid: bool
    source_filename: str | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    original_data: dict[str, Any] = field(default_factory=dict)


@dataclass
class ReconciledTransactionGroup:
    """Reconciliation outcome for one distinct normalized UTR."""

    utr_number: str
    status: str  # MATCHED | AMOUNT_MISMATCH | MISSING_IN_EXCEL | MISSING_IN_PDF
    excel_amount: Decimal | None
    pdf_amount: Decimal | None
    difference: Decimal | None  # PDF Amount - Excel Amount
    absolute_difference: Decimal | None
    excel_count: int
    pdf_count: int
    is_duplicate_in_excel: bool
    is_duplicate_in_pdf: bool
    is_aggregated: bool
    is_partial_payment: bool
    needs_manual_review: bool
    notes: list[str] = field(default_factory=list)
    excel_transactions: list[NormalizedTransactionRow] = field(default_factory=list)
    pdf_transactions: list[NormalizedTransactionRow] = field(default_factory=list)


@dataclass
class DuplicateGroup:
    """Audit entry for any UTR appearing more than once in Excel and/or PDF."""

    utr_number: str
    excel_count: int
    pdf_count: int
    duplicate_in_excel: bool
    duplicate_in_pdf: bool
    excel_total: Decimal
    pdf_total: Decimal
    aggregated_in_reconciliation: bool
    needs_manual_review: bool
    excel_transactions: list[NormalizedTransactionRow] = field(default_factory=list)
    pdf_transactions: list[NormalizedTransactionRow] = field(default_factory=list)


@dataclass
class ReconciliationSummaryMetrics:
    """Exact, non-double-counted financial reconciliation summary."""

    total_excel_records: int
    total_pdf_records: int
    invalid_excel_records: int
    invalid_pdf_records: int
    unique_excel_utr_count: int
    unique_pdf_utr_count: int
    total_reconciled_groups: int
    matched_count: int
    amount_mismatch_count: int
    missing_in_excel_count: int
    missing_in_pdf_count: int
    missing_rrn_count: int
    duplicate_utr_excel_count: int
    duplicate_utr_pdf_count: int
    duplicate_extra_excel_rows: int
    duplicate_extra_pdf_rows: int
    partial_payment_match_count: int
    manual_review_count: int
    total_excel_amount: Decimal
    total_pdf_amount: Decimal
    total_matched_excel_amount: Decimal
    total_matched_pdf_amount: Decimal
    total_absolute_discrepancy: Decimal
    net_variance: Decimal  # total_pdf_amount - total_excel_amount
    match_rate_percent: float
    execution_time_ms: float


@dataclass
class ReconciliationEngineResult:
    """Complete output returned by the reconciliation engine."""

    summary: ReconciliationSummaryMetrics
    transactions: list[ReconciledTransactionGroup]
    duplicates: list[DuplicateGroup]
    invalid_excel_rows: list[NormalizedTransactionRow]
    invalid_pdf_rows: list[NormalizedTransactionRow]
    options: ReconciliationOptions


def normalize_source_rows(
    raw_rows: list[dict[str, Any]],
    *,
    source: str,
    utr_column: str,
    amount_column: str,
    date_column: str | None = None,
    description_column: str | None = None,
    options: ReconciliationOptions,
) -> tuple[list[NormalizedTransactionRow], list[NormalizedTransactionRow]]:
    """Normalize raw dict rows into valid and invalid ``NormalizedTransactionRow`` lists."""
    valid_rows: list[NormalizedTransactionRow] = []
    invalid_rows: list[NormalizedTransactionRow] = []

    for idx, row in enumerate(raw_rows, start=1):
        row_num = int(row.get("_row_number", idx))
        page_num = row.get("_page_number")
        raw_utr_val = row.get(utr_column)
        raw_amt_val = row.get(amount_column)

        utr_res = normalize_utr(
            raw_utr_val,
            strip_separators=options.strip_separators,
            case_sensitive=options.case_sensitive_utr,
        )
        amt_res = normalize_amount(raw_amt_val)

        warnings: list[str] = []
        errors: list[str] = []
        if utr_res.warning:
            warnings.append(utr_res.warning)
        if not utr_res.valid and utr_res.error:
            errors.append(utr_res.error)
        if not amt_res.valid and amt_res.error:
            errors.append(amt_res.error)

        date_val = str(row.get(date_column, "") or "").strip() or None if date_column else None
        desc_val = (
            str(row.get(description_column, "") or "").strip() or None
            if description_column
            else None
        )
        if not desc_val and utr_res.raw and utr_res.normalized and utr_res.raw.strip() != utr_res.normalized:
            desc_val = utr_res.raw.strip()

        # Retain original row excluding internal underscore keys
        original_clean = {k: v for k, v in row.items() if not k.startswith("_")}
        raw_source_filename = row.get("_source_filename")
        source_filename = str(raw_source_filename).strip() if raw_source_filename else None

        record = NormalizedTransactionRow(
            source=source,
            row_number=row_num,
            page_number=int(page_num) if page_num is not None else None,
            raw_utr=utr_res.raw,
            normalized_utr=utr_res.normalized,
            raw_amount=amt_res.raw,
            amount=amt_res.value,
            date=date_val,
            description=desc_val,
            valid=utr_res.valid and amt_res.valid and amt_res.value is not None,
            source_filename=source_filename,
            warnings=warnings,
            errors=errors,
            original_data=original_clean,
        )
        if record.valid:
            valid_rows.append(record)
        else:
            invalid_rows.append(record)

    return valid_rows, invalid_rows


def _sum_decimals(rows: list[NormalizedTransactionRow]) -> Decimal:
    total = Decimal("0")
    for row in rows:
        if row.amount is not None:
            total += row.amount
    return total


def reconcile_transactions(
    *,
    excel_rows: list[dict[str, Any]],
    pdf_rows: list[dict[str, Any]],
    excel_utr_column: str,
    excel_amount_column: str,
    pdf_utr_column: str,
    pdf_amount_column: str,
    excel_date_column: str | None = None,
    excel_description_column: str | None = None,
    pdf_date_column: str | None = None,
    pdf_description_column: str | None = None,
    options: ReconciliationOptions | None = None,
) -> ReconciliationEngineResult:
    """Execute exact normalized UTR reconciliation across Excel and PDF datasets."""
    start = time.perf_counter()
    opts = options or ReconciliationOptions()

    excel_valid, excel_invalid = normalize_source_rows(
        excel_rows,
        source="excel",
        utr_column=excel_utr_column,
        amount_column=excel_amount_column,
        date_column=excel_date_column,
        description_column=excel_description_column,
        options=opts,
    )
    pdf_valid, pdf_invalid = normalize_source_rows(
        pdf_rows,
        source="pdf",
        utr_column=pdf_utr_column,
        amount_column=pdf_amount_column,
        date_column=pdf_date_column,
        description_column=pdf_description_column,
        options=opts,
    )

    return reconcile_normalized_rows(
        excel_valid=excel_valid,
        excel_invalid=excel_invalid,
        pdf_valid=pdf_valid,
        pdf_invalid=pdf_invalid,
        options=opts,
        start_time=start,
    )


def reconcile_normalized_rows(
    *,
    excel_valid: list[NormalizedTransactionRow],
    excel_invalid: list[NormalizedTransactionRow],
    pdf_valid: list[NormalizedTransactionRow],
    pdf_invalid: list[NormalizedTransactionRow],
    options: ReconciliationOptions | None = None,
    start_time: float | None = None,
) -> ReconciliationEngineResult:
    """Reconcile pre-normalized Ledger (Excel) and Bank (PDF) rows across all uploaded files."""
    start = start_time if start_time is not None else time.perf_counter()
    opts = options or ReconciliationOptions()

    # Index by normalized UTR: O(N + M)
    excel_by_utr: dict[str, list[NormalizedTransactionRow]] = defaultdict(list)
    for row in excel_valid:
        assert row.normalized_utr is not None
        excel_by_utr[row.normalized_utr].append(row)

    pdf_by_utr: dict[str, list[NormalizedTransactionRow]] = defaultdict(list)
    for row in pdf_valid:
        assert row.normalized_utr is not None
        pdf_by_utr[row.normalized_utr].append(row)

    all_utrs = sorted(set(excel_by_utr.keys()) | set(pdf_by_utr.keys()))

    results: list[ReconciledTransactionGroup] = []
    duplicates: list[DuplicateGroup] = []

    matched_count = 0
    mismatch_count = 0
    missing_excel_count = 0
    missing_pdf_count = 0
    missing_rrn_count = 0
    dup_utr_excel_count = 0
    dup_utr_pdf_count = 0
    dup_extra_excel_rows = 0
    dup_extra_pdf_rows = 0
    partial_payment_match_count = 0
    manual_review_count = 0
    matched_utr_net_variance = Decimal("0")

    total_excel_amount = _sum_decimals(excel_valid)
    total_pdf_amount = _sum_decimals(pdf_valid)
    total_matched_excel_amount = Decimal("0")
    total_matched_pdf_amount = Decimal("0")
    total_abs_discrepancy = Decimal("0")

    tolerance = max(Decimal("0"), opts.amount_tolerance)

    for utr in all_utrs:
        ex_list = excel_by_utr.get(utr, [])
        pd_list = pdf_by_utr.get(utr, [])
        ex_count = len(ex_list)
        pd_count = len(pd_list)

        dup_ex = ex_count > 1
        dup_pd = pd_count > 1
        has_dup = dup_ex or dup_pd

        ex_sum = _sum_decimals(ex_list) if ex_count else None
        pd_sum = _sum_decimals(pd_list) if pd_count else None

        if dup_ex:
            dup_utr_excel_count += 1
            dup_extra_excel_rows += ex_count - 1
        if dup_pd:
            dup_utr_pdf_count += 1
            dup_extra_pdf_rows += pd_count - 1

        if opts.detect_duplicates and has_dup:
            duplicates.append(
                DuplicateGroup(
                    utr_number=utr,
                    excel_count=ex_count,
                    pdf_count=pd_count,
                    duplicate_in_excel=dup_ex,
                    duplicate_in_pdf=dup_pd,
                    excel_total=ex_sum if ex_sum is not None else Decimal("0"),
                    pdf_total=pd_sum if pd_sum is not None else Decimal("0"),
                    aggregated_in_reconciliation=opts.aggregate_partial_payments,
                    needs_manual_review=True,
                    excel_transactions=ex_list,
                    pdf_transactions=pd_list,
                )
            )

        notes: list[str] = []
        needs_review = False
        is_aggregated = False
        is_partial_payment = False

        # Carry forward normalization warnings (e.g. scientific notation risk)
        for src_row in ex_list + pd_list:
            for warn in src_row.warnings:
                if warn not in notes:
                    notes.append(warn)
                    needs_review = True

        if ex_count > 0 and pd_count > 0:
            assert ex_sum is not None and pd_sum is not None
            diff = pd_sum - ex_sum
            abs_diff = abs(diff)
            matched_utr_net_variance += diff

            if has_dup:
                needs_review = True
                if opts.aggregate_partial_payments:
                    is_aggregated = True
                    notes.append(
                        f"Aggregated by UTR (Excel: {ex_count} row(s), PDF: {pd_count} row(s))."
                    )
                    if ex_count != pd_count:
                        is_partial_payment = True
                else:
                    notes.append(
                        f"Duplicate UTR detected (Excel: {ex_count}, PDF: {pd_count}); "
                        "automatic aggregation is disabled — manual review required."
                    )

            # Determine reconciliation status
            if abs_diff <= tolerance and (not has_dup or opts.aggregate_partial_payments):
                status = "MATCHED"
                matched_count += 1
                total_matched_excel_amount += ex_sum
                total_matched_pdf_amount += pd_sum
                if is_partial_payment:
                    partial_payment_match_count += 1
                    notes.append(
                        f"Partial/split payment matched via aggregated total ({format_decimal(ex_sum)})."
                    )
                elif abs_diff > 0:
                    notes.append(
                        f"Matched within configured tolerance (±{format_decimal(tolerance)})."
                    )
            elif has_dup and not opts.aggregate_partial_payments:
                status = "AMOUNT_MISMATCH"
                mismatch_count += 1
                total_abs_discrepancy += abs_diff
                notes.append("Flagged as mismatch pending duplicate resolution.")
            else:
                status = "AMOUNT_MISMATCH"
                mismatch_count += 1
                total_abs_discrepancy += abs_diff
                notes.append(
                    f"Amount differs by {format_decimal(diff)} (PDF - Excel)."
                )

            out_ex_amt = ex_sum
            out_pd_amt = pd_sum
            out_diff = diff
            out_abs_diff = abs_diff

            ex_dates = {r.date.strip() for r in ex_list if r.date and r.date.strip()}
            pd_dates = {r.date.strip() for r in pd_list if r.date and r.date.strip()}
            if ex_dates and pd_dates and ex_dates.isdisjoint(pd_dates):
                notes.append(
                    f"Date differs (Ledger: {', '.join(sorted(ex_dates))}, Bank: {', '.join(sorted(pd_dates))})."
                )

        elif pd_count > 0 and ex_count == 0:
            assert pd_sum is not None
            status = "MISSING_IN_EXCEL"
            missing_excel_count += 1
            out_ex_amt = None
            out_pd_amt = pd_sum
            out_diff = pd_sum  # PDF - 0
            out_abs_diff = abs(pd_sum)
            total_abs_discrepancy += out_abs_diff
            if dup_pd:
                needs_review = True
                is_aggregated = opts.aggregate_partial_payments
                notes.append(f"Duplicate UTR in Bank PDF ({pd_count} occurrences).")
            notes.append("Present in Bank PDF statement, missing from Excel ledger.")

        else:
            assert ex_sum is not None
            status = "MISSING_IN_PDF"
            missing_pdf_count += 1
            out_ex_amt = ex_sum
            out_pd_amt = None
            out_diff = -ex_sum  # 0 - Excel
            out_abs_diff = abs(ex_sum)
            total_abs_discrepancy += out_abs_diff
            if dup_ex:
                needs_review = True
                is_aggregated = opts.aggregate_partial_payments
                notes.append(f"Duplicate UTR in Excel ({ex_count} occurrences).")
            notes.append("Present in Excel ledger, missing from Bank PDF statement.")

        if needs_review:
            manual_review_count += 1

        results.append(
            ReconciledTransactionGroup(
                utr_number=utr,
                status=status,
                excel_amount=out_ex_amt,
                pdf_amount=out_pd_amt,
                difference=out_diff,
                absolute_difference=out_abs_diff,
                excel_count=ex_count,
                pdf_count=pd_count,
                is_duplicate_in_excel=dup_ex,
                is_duplicate_in_pdf=dup_pd,
                is_aggregated=is_aggregated,
                is_partial_payment=is_partial_payment,
                needs_manual_review=needs_review,
                notes=notes,
                excel_transactions=ex_list,
                pdf_transactions=pd_list,
            )
        )

    # Retain valid-amount/valid-date rows with missing/unextracted/ambiguous RRN without merging or matching
    for invalid_row in pdf_invalid + excel_invalid:
        if invalid_row.normalized_utr:
            continue
        if invalid_row.amount is None or not (invalid_row.date and invalid_row.date.strip()):
            continue
        missing_rrn_count += 1
        manual_review_count += 1
        is_pdf = invalid_row.source == "pdf"
        page_label = f"page {invalid_row.page_number}" if invalid_row.page_number else "unknown page"
        src_label = invalid_row.source_filename or ("Bank PDF" if is_pdf else "Excel")
        extra_reason = ""
        if invalid_row.warnings:
            extra_reason = f" ({'; '.join(invalid_row.warnings)})"
        elif invalid_row.errors and invalid_row.raw_utr.strip():
            extra_reason = f" ({'; '.join(invalid_row.errors)})"
        results.append(
            ReconciledTransactionGroup(
                utr_number="",
                status="MISSING_RRN",
                excel_amount=None if is_pdf else invalid_row.amount,
                pdf_amount=invalid_row.amount if is_pdf else None,
                difference=None,
                absolute_difference=None,
                excel_count=0 if is_pdf else 1,
                pdf_count=1 if is_pdf else 0,
                is_duplicate_in_excel=False,
                is_duplicate_in_pdf=False,
                is_aggregated=False,
                is_partial_payment=False,
                needs_manual_review=True,
                notes=[
                    f"Missing RRN in {src_label} ({page_label}): retained with valid date and amount without matching.{extra_reason}"
                ],
                excel_transactions=[] if is_pdf else [invalid_row],
                pdf_transactions=[invalid_row] if is_pdf else [],
            )
        )

    total_groups = len(all_utrs)
    match_rate = round((matched_count / total_groups) * 100.0, 2) if total_groups else 0.0
    net_variance = matched_utr_net_variance
    elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)

    summary = ReconciliationSummaryMetrics(
        total_excel_records=len(excel_valid) + len(excel_invalid),
        total_pdf_records=len(pdf_valid) + len(pdf_invalid),
        invalid_excel_records=len(excel_invalid),
        invalid_pdf_records=len(pdf_invalid),
        unique_excel_utr_count=len(excel_by_utr),
        unique_pdf_utr_count=len(pdf_by_utr),
        total_reconciled_groups=len(results),
        matched_count=matched_count,
        amount_mismatch_count=mismatch_count,
        missing_in_excel_count=missing_excel_count,
        missing_in_pdf_count=missing_pdf_count,
        missing_rrn_count=missing_rrn_count,
        duplicate_utr_excel_count=dup_utr_excel_count,
        duplicate_utr_pdf_count=dup_utr_pdf_count,
        duplicate_extra_excel_rows=dup_extra_excel_rows,
        duplicate_extra_pdf_rows=dup_extra_pdf_rows,
        partial_payment_match_count=partial_payment_match_count,
        manual_review_count=manual_review_count,
        total_excel_amount=total_excel_amount,
        total_pdf_amount=total_pdf_amount,
        total_matched_excel_amount=total_matched_excel_amount,
        total_matched_pdf_amount=total_matched_pdf_amount,
        total_absolute_discrepancy=total_abs_discrepancy,
        net_variance=net_variance,
        match_rate_percent=match_rate,
        execution_time_ms=elapsed_ms,
    )

    return ReconciliationEngineResult(
        summary=summary,
        transactions=results,
        duplicates=duplicates,
        invalid_excel_rows=excel_invalid,
        invalid_pdf_rows=pdf_invalid,
        options=opts,
    )
