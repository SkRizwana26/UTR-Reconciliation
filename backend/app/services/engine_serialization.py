"""JSON serialization helpers for persisting ReconciliationEngineResult across serverless calls."""

from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal
import json
from typing import Any

from app.reconciliation.engine import (
    DuplicateGroup,
    NormalizedTransactionRow,
    ReconciledTransactionGroup,
    ReconciliationEngineResult,
    ReconciliationOptions,
    ReconciliationSummaryMetrics,
)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _dec(val: Any) -> Decimal | None:
    if val is None or val == "":
        return None
    return Decimal(str(val))


def _row_from_dict(data: dict[str, Any]) -> NormalizedTransactionRow:
    return NormalizedTransactionRow(
        source=data["source"],
        row_number=int(data["row_number"]),
        page_number=data.get("page_number"),
        raw_utr=data["raw_utr"],
        normalized_utr=data.get("normalized_utr"),
        raw_amount=data["raw_amount"],
        amount=_dec(data.get("amount")),
        date=data.get("date"),
        description=data.get("description"),
        valid=bool(data["valid"]),
        source_filename=data.get("source_filename"),
        warnings=list(data.get("warnings") or []),
        errors=list(data.get("errors") or []),
        original_data=dict(data.get("original_data") or {}),
    )


def serialize_engine_result(result: ReconciliationEngineResult) -> str:
    """Serialize ``ReconciliationEngineResult`` to JSON while preserving ``Decimal`` exactness."""
    return json.dumps(asdict(result), default=_json_default)


def deserialize_engine_result(payload: str) -> ReconciliationEngineResult:
    """Reconstruct ``ReconciliationEngineResult`` with exact ``Decimal`` fields from JSON."""
    raw = json.loads(payload)
    s = raw["summary"]
    summary = ReconciliationSummaryMetrics(
        total_excel_records=int(s["total_excel_records"]),
        total_pdf_records=int(s["total_pdf_records"]),
        invalid_excel_records=int(s["invalid_excel_records"]),
        invalid_pdf_records=int(s["invalid_pdf_records"]),
        unique_excel_utr_count=int(s["unique_excel_utr_count"]),
        unique_pdf_utr_count=int(s["unique_pdf_utr_count"]),
        total_reconciled_groups=int(s["total_reconciled_groups"]),
        matched_count=int(s["matched_count"]),
        amount_mismatch_count=int(s["amount_mismatch_count"]),
        missing_in_excel_count=int(s["missing_in_excel_count"]),
        missing_in_pdf_count=int(s["missing_in_pdf_count"]),
        missing_rrn_count=int(s.get("missing_rrn_count", 0)),
        duplicate_utr_excel_count=int(s["duplicate_utr_excel_count"]),
        duplicate_utr_pdf_count=int(s["duplicate_utr_pdf_count"]),
        duplicate_extra_excel_rows=int(s["duplicate_extra_excel_rows"]),
        duplicate_extra_pdf_rows=int(s["duplicate_extra_pdf_rows"]),
        partial_payment_match_count=int(s["partial_payment_match_count"]),
        manual_review_count=int(s["manual_review_count"]),
        total_excel_amount=Decimal(str(s["total_excel_amount"])),
        total_pdf_amount=Decimal(str(s["total_pdf_amount"])),
        total_matched_excel_amount=Decimal(str(s["total_matched_excel_amount"])),
        total_matched_pdf_amount=Decimal(str(s["total_matched_pdf_amount"])),
        total_absolute_discrepancy=Decimal(str(s["total_absolute_discrepancy"])),
        net_variance=Decimal(str(s["net_variance"])),
        match_rate_percent=float(s["match_rate_percent"]),
        execution_time_ms=float(s["execution_time_ms"]),
    )

    transactions = [
        ReconciledTransactionGroup(
            utr_number=g["utr_number"],
            status=g["status"],
            excel_amount=_dec(g.get("excel_amount")),
            pdf_amount=_dec(g.get("pdf_amount")),
            difference=_dec(g.get("difference")),
            absolute_difference=_dec(g.get("absolute_difference")),
            excel_count=int(g["excel_count"]),
            pdf_count=int(g["pdf_count"]),
            is_duplicate_in_excel=bool(g["is_duplicate_in_excel"]),
            is_duplicate_in_pdf=bool(g["is_duplicate_in_pdf"]),
            is_aggregated=bool(g["is_aggregated"]),
            is_partial_payment=bool(g["is_partial_payment"]),
            needs_manual_review=bool(g["needs_manual_review"]),
            notes=list(g.get("notes") or []),
            excel_transactions=[_row_from_dict(r) for r in g.get("excel_transactions") or []],
            pdf_transactions=[_row_from_dict(r) for r in g.get("pdf_transactions") or []],
        )
        for g in raw.get("transactions") or []
    ]

    duplicates = [
        DuplicateGroup(
            utr_number=d["utr_number"],
            excel_count=int(d["excel_count"]),
            pdf_count=int(d["pdf_count"]),
            duplicate_in_excel=bool(d["duplicate_in_excel"]),
            duplicate_in_pdf=bool(d["duplicate_in_pdf"]),
            excel_total=Decimal(str(d["excel_total"])),
            pdf_total=Decimal(str(d["pdf_total"])),
            aggregated_in_reconciliation=bool(d["aggregated_in_reconciliation"]),
            needs_manual_review=bool(d["needs_manual_review"]),
            excel_transactions=[_row_from_dict(r) for r in d.get("excel_transactions") or []],
            pdf_transactions=[_row_from_dict(r) for r in d.get("pdf_transactions") or []],
        )
        for d in raw.get("duplicates") or []
    ]

    opt = raw.get("options") or {}
    options = ReconciliationOptions(
        amount_tolerance=Decimal(str(opt.get("amount_tolerance", "0.00"))),
        case_sensitive_utr=bool(opt.get("case_sensitive_utr", False)),
        strip_separators=bool(opt.get("strip_separators", True)),
        detect_duplicates=bool(opt.get("detect_duplicates", True)),
        aggregate_partial_payments=bool(opt.get("aggregate_partial_payments", True)),
    )

    return ReconciliationEngineResult(
        summary=summary,
        transactions=transactions,
        duplicates=duplicates,
        invalid_excel_rows=[_row_from_dict(r) for r in raw.get("invalid_excel_rows") or []],
        invalid_pdf_rows=[_row_from_dict(r) for r in raw.get("invalid_pdf_rows") or []],
        options=options,
    )
