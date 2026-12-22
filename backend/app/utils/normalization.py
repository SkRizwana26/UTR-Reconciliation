"""Reusable, precision-safe normalization utilities for UTRs, amounts, and headers.

Financial invariants enforced here:
- UTR identifiers are NEVER converted to floating-point numbers or truncated.
- Leading zeros in UTR identifiers are strictly preserved.
- Financial amounts use Python ``Decimal`` exclusively (zero float arithmetic).
- Invalid, blank, and sentinel values are reported explicitly.
"""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
import re
from typing import Any

# Common sentinel tokens treated as missing/empty values
_MISSING_TOKENS: frozenset[str] = frozenset(
    {"", "-", "--", "n/a", "na", "null", "none", "nil", "nan", "#n/a", "#value!"}
)

# Separators stripped from UTR values only when safe (keeps alphanumeric intact)
_UTR_SEPARATORS_RE = re.compile(r"[\s\-_/\\|.,:;]+")
_SCIENTIFIC_NOTATION_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?[eE][+-]?\d+$")

# Currency symbols & prefixes stripped during amount normalization
_CURRENCY_RE = re.compile(r"(?i)(?:\bINR\b|\bRS(?:\.|\b)|\bUSD\b|\bEUR\b|\bGBP\b|[₹$€£\u20b9])")
_WHITESPACE_RE = re.compile(r"[\s\u00a0\u202f]+")
_CR_DR_SUFFIX_RE = re.compile(r"(?i)\s*(CR\.?|DR\.?)\s*$")
_VALID_NUMERIC_RE = re.compile(r"^[+-]?(?:\d+|\d{1,3}(?:,\d{2,3})*)(?:\.\d+)?$")
_HEADER_CLEAN_RE = re.compile(r"[^a-z0-9]+")

# Canonical column name aliases for automatic detection
UTR_COLUMN_ALIASES: tuple[str, ...] = (
    "utr number",
    "utr no",
    "utr",
    "utr id",
    "utr ref",
    "utr reference",
    "bank reference",
    "bank reference number",
    "bank ref no",
    "bank ref",
    "reference number",
    "reference no",
    "reference",
    "ref no",
    "ref number",
    "transaction id",
    "transaction reference",
    "txn id",
    "txn ref",
    "rrn",
    "neft ref",
    "rtgs ref",
    "imps ref",
)

AMOUNT_COLUMN_ALIASES: tuple[str, ...] = (
    "settlement amount",
    "transaction amount",
    "paid amount",
    "credit amount",
    "amount",
    "credit",
    "txn amount",
    "txn amt",
    "net amount",
    "net amt",
    "payout amount",
    "deposit",
)

DATE_COLUMN_ALIASES: tuple[str, ...] = (
    "transaction date",
    "value date",
    "settlement date",
    "posting date",
    "txn date",
    "txn dt",
    "payment date",
    "date",
)

DESCRIPTION_COLUMN_ALIASES: tuple[str, ...] = (
    "description",
    "narration",
    "particulars",
    "remarks",
    "details",
    "narrative",
    "payer",
)


@dataclass(frozen=True)
class NormalizedUTR:
    """Result of normalizing or extracting a raw UTR value."""

    raw: str
    normalized: str | None
    valid: bool
    ambiguous: bool = False
    candidates: tuple[str, ...] = ()
    warning: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class NormalizedAmount:
    """Result of normalizing a raw monetary amount into a Decimal."""

    raw: str
    value: Decimal | None
    valid: bool
    indicator: str | None = None  # "CR" | "DR" | None
    error: str | None = None


def raw_cell_to_str(value: Any) -> tuple[str, str | None]:
    """Convert a spreadsheet cell value to string safely without float drift.

    Returns ``(string_value, optional_warning)``.
    """
    if value is None:
        return "", None
    if isinstance(value, bool):
        return str(value), None
    if isinstance(value, str):
        return value.strip(), None
    if isinstance(value, int):
        return str(value), None
    if isinstance(value, Decimal):
        if value.is_nan() or value.is_infinite():
            return "", "Non-finite decimal encountered."
        text = format(value, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text, None
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return "", None
        if value.is_integer():
            warning = None
            if abs(value) >= 10**15:
                warning = (
                    "Numeric value has 16+ digits and was stored as floating-point; "
                    "source Excel file may have already rounded trailing UTR digits."
                )
            return str(int(value)), warning
        return format(Decimal(str(value)), "f"), None
    return str(value).strip(), None


_TWELVE_DIGIT_RE = re.compile(r"(?<!\d)(\d{12})(?!\d)")
_DIRECT_MODE_UTR_RE = re.compile(
    r"(?:^|[\s/\\|,:;*_-])"
    r"(?:UPI(?:[-_ ]?(?:CR|DR))?|IMPS|NEFT|RTGS|BBPS|NACH|AEPS|UTR|RRN)"
    r"\s*(?:[-/:|\\*.\s]+|(?:CR|DR|P2A|P2M|IN|OUT|[A-Z]{4}0[A-Z0-9]{6})\s*[-/:|\\*.\s]+)+"
    r"(\d{12})(?=$|[\s/\\|,:;*_-])",
    re.IGNORECASE,
)
_VPA_TOKEN_RE = re.compile(r"[^\s/\\|,:;*]*@[^\s/\\|,:;*]*")
_EXCLUDED_CONTEXT_RE = re.compile(
    r"(?:"
    r"\b(?:mob(?:ile)?|ph(?:one)?|tel|contact|whatsapp|a/?c(?:\s*no\.?)?|ac|acct(?:\s*no\.?)?|account(?:\s*no\.?)?|card(?:\s*no\.?)?|dt|date)\s*[:#\-/.*\s]*$"
    r"|\+91\s*[- ]?$"
    r"|(?:₹|INR|Rs\.?)\s*$"
    r")",
    re.IGNORECASE,
)
_NARRATION_MARKER_RE = re.compile(r"[\s/\\|*@#$;:,]")
_DATE_ONLY_RE = re.compile(r"^(?:\d{2}[-/]\d{2}[-/]\d{2,4}|\d{4}[-/]\d{2}[-/]\d{2})$")
_GROUPED_12_DIGIT_RE = re.compile(r"^\d+(?:[\s-]+\d+)+$")


def _is_excluded_utr_span(text: str, start: int, end: int) -> bool:
    """Return True if a 12-digit match sits inside a VPA, mobile, account, date, or amount."""
    for m in _VPA_TOKEN_RE.finditer(text):
        if start >= m.start() and end <= m.end():
            return True
    prefix_window = text[max(0, start - 28) : start]
    if _EXCLUDED_CONTEXT_RE.search(prefix_window):
        return True
    # Exclude decimal amounts like 123456789012.00 or 123456789012.50
    if end < len(text) and text[end] == "." and end + 1 < len(text) and text[end + 1].isdigit():
        return True
    return False


def extract_universal_utr(
    value: Any,
    *,
    strip_separators: bool = True,
    case_sensitive: bool = False,
) -> NormalizedUTR:
    """Extract a valid 12-digit UTR/RRN from any bank narration or normalize a standalone UTR.

    Handles UPI-CR/UPI-DR/UPI/IMPS/NEFT/RTGS/UTR/RRN narrations, preserves leading zeros,
    excludes mobile/account/VPA/date/amount numbers, and flags ambiguous or missing UTRs.
    """
    raw_str, conversion_warning = raw_cell_to_str(value)
    trimmed = _WHITESPACE_RE.sub(" ", raw_str).strip()

    if trimmed.lower() in _MISSING_TOKENS:
        return NormalizedUTR(
            raw=raw_str,
            normalized=None,
            valid=False,
            error="UTR is missing or empty.",
        )

    warning = conversion_warning
    if _SCIENTIFIC_NOTATION_RE.match(trimmed):
        warning = (
            "UTR appears to be formatted in scientific notation; original digits may "
            "be corrupted in the source file. Verify manually."
        )
        return NormalizedUTR(
            raw=raw_str,
            normalized=trimmed if case_sensitive else trimmed.upper(),
            valid=True,
            warning=warning,
        )

    # Grouped 12-digit standalone cell like "8541 4716 0007" or "8541-4716-0007"
    if _GROUPED_12_DIGIT_RE.match(trimmed):
        digits_only = re.sub(r"[\s-]+", "", trimmed)
        if len(digits_only) == 12 and digits_only.isdigit():
            return NormalizedUTR(
                raw=raw_str,
                normalized=digits_only,
                valid=True,
                warning=warning,
            )

    # Context-matched 12-digit UTRs (UPI-CR, IMPS, NEFT, RTGS, RRN, UTR, etc.)
    context_candidates: list[str] = []
    for m in _DIRECT_MODE_UTR_RE.finditer(trimmed):
        s, e = m.span(1)
        if not _is_excluded_utr_span(trimmed, s, e):
            context_candidates.append(m.group(1))
    unique_context = tuple(dict.fromkeys(context_candidates))
    if len(unique_context) == 1:
        return NormalizedUTR(
            raw=raw_str,
            normalized=unique_context[0],
            valid=True,
            candidates=unique_context,
            warning=warning,
        )
    if len(unique_context) > 1:
        return NormalizedUTR(
            raw=raw_str,
            normalized=None,
            valid=False,
            ambiguous=True,
            candidates=unique_context,
            warning=f"Ambiguous UTR: multiple 12-digit transaction references found ({', '.join(unique_context)}).",
            error=f"Ambiguous UTR: multiple 12-digit candidates ({', '.join(unique_context)}).",
        )

    # All non-excluded standalone 12-digit sequences in the text
    all_candidates: list[str] = []
    for m in _TWELVE_DIGIT_RE.finditer(trimmed):
        s, e = m.span(1)
        if not _is_excluded_utr_span(trimmed, s, e):
            all_candidates.append(m.group(1))
    unique_all = tuple(dict.fromkeys(all_candidates))
    if len(unique_all) == 1:
        return NormalizedUTR(
            raw=raw_str,
            normalized=unique_all[0],
            valid=True,
            candidates=unique_all,
            warning=warning,
        )
    if len(unique_all) > 1:
        return NormalizedUTR(
            raw=raw_str,
            normalized=None,
            valid=False,
            ambiguous=True,
            candidates=unique_all,
            warning=f"Ambiguous UTR: multiple 12-digit candidates found ({', '.join(unique_all)}).",
            error=f"Ambiguous UTR: multiple 12-digit candidates ({', '.join(unique_all)}).",
        )

    # If the input is a narration/particulars string with no valid UTR (zero digits, excluded
    # mobile/account/VPA numbers, or date-only), classify as Missing RRN rather than inventing a UTR.
    has_excluded_digits = bool(_VPA_TOKEN_RE.search(trimmed)) or bool(
        re.search(
            r"\b(?:mob(?:ile)?|ph(?:one)?|tel|contact|whatsapp|a/?c(?:\s*no\.?)?|acct(?:\s*no\.?)?|account(?:\s*no\.?)?|card(?:\s*no\.?)?)\b|\+91",
            trimmed,
            re.IGNORECASE,
        )
    )
    if _DATE_ONLY_RE.match(trimmed) or (
        _NARRATION_MARKER_RE.search(trimmed)
        and (has_excluded_digits or not any(ch.isdigit() for ch in trimmed))
    ):
        return NormalizedUTR(
            raw=raw_str,
            normalized=None,
            valid=False,
            error="No valid 12-digit UTR/RRN found in transaction narration.",
        )

    # Standalone compact identifier (e.g. "UTR001", "HDFC20260002", "utr-match-01", "CASE_A_EXACT")
    normalized = _UTR_SEPARATORS_RE.sub("", trimmed) if strip_separators else _WHITESPACE_RE.sub("", trimmed)
    if not case_sensitive:
        normalized = normalized.upper()

    if not normalized:
        return NormalizedUTR(
            raw=raw_str,
            normalized=None,
            valid=False,
            error="UTR contained only separators or whitespace.",
        )

    return NormalizedUTR(
        raw=raw_str,
        normalized=normalized,
        valid=True,
        warning=warning,
    )


def normalize_utr(
    value: Any,
    *,
    strip_separators: bool = True,
    case_sensitive: bool = False,
) -> NormalizedUTR:
    """Normalize or extract a UTR identifier while preserving leading zeros and full length."""
    return extract_universal_utr(
        value,
        strip_separators=strip_separators,
        case_sensitive=case_sensitive,
    )


def normalize_amount(
    value: Any,
    *,
    quantize_min_scale: bool = False,
) -> NormalizedAmount:
    """Parse a raw financial amount into an exact Python ``Decimal``.

    Supports:
    - Currency symbols: ``₹``, ``INR``, ``Rs.``, ``$``, ``€``, ``£``
    - Indian and Western comma grouping: ``1,25,000.50``, ``1,250,000.50``
    - Negative formats: ``-1,250.50``, ``(1,250.50)``, ``1,250.50-``
    - Trailing CR/DR indicators (captured in ``indicator``; ``DR`` negates if unsigned)
    """
    if isinstance(value, bool):
        return NormalizedAmount(
            raw=str(value),
            value=None,
            valid=False,
            error="Boolean value is not a valid amount.",
        )

    if isinstance(value, Decimal):
        if value.is_nan() or value.is_infinite():
            return NormalizedAmount(
                raw=str(value),
                value=None,
                valid=False,
                error="Amount is non-finite.",
            )
        final = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if quantize_min_scale else value
        return NormalizedAmount(raw=str(value), value=final, valid=True)

    if isinstance(value, int):
        dec = Decimal(value)
        final = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if quantize_min_scale else dec
        return NormalizedAmount(raw=str(value), value=final, valid=True)

    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return NormalizedAmount(raw="", value=None, valid=False, error="Amount is missing or non-finite.")
        dec = Decimal(str(value))
        final = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if quantize_min_scale else dec
        return NormalizedAmount(raw=str(value), value=final, valid=True)

    raw_str = "" if value is None else str(value).strip()
    if raw_str.lower() in _MISSING_TOKENS:
        return NormalizedAmount(
            raw=raw_str,
            value=None,
            valid=False,
            error="Amount is missing or empty.",
        )

    cleaned = _WHITESPACE_RE.sub(" ", raw_str).strip()

    # Check CR / DR suffix
    indicator: str | None = None
    cr_dr_match = _CR_DR_SUFFIX_RE.search(cleaned)
    if cr_dr_match:
        token = cr_dr_match.group(1).upper().rstrip(".")
        indicator = token
        cleaned = cleaned[: cr_dr_match.start()].strip()

    # Strip currency tokens
    cleaned = _CURRENCY_RE.sub("", cleaned).strip()

    # Handle parentheses representing negative numbers, e.g. "(1,250.50)"
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1].strip()

    # Handle trailing minus, e.g. "1,250.50-"
    if cleaned.endswith("-") and not cleaned.startswith("-"):
        negative = True
        cleaned = cleaned[:-1].strip()

    # Remove internal whitespace between sign/symbol and digits
    cleaned = _WHITESPACE_RE.sub("", cleaned)

    if not cleaned or not _VALID_NUMERIC_RE.match(cleaned):
        return NormalizedAmount(
            raw=raw_str,
            value=None,
            valid=False,
            indicator=indicator,
            error=f"Invalid monetary amount format: '{raw_str}'.",
        )

    # Remove commas after structural validation
    numeric_str = cleaned.replace(",", "")
    try:
        dec_val = Decimal(numeric_str)
    except InvalidOperation:
        return NormalizedAmount(
            raw=raw_str,
            value=None,
            valid=False,
            indicator=indicator,
            error=f"Could not parse monetary amount: '{raw_str}'.",
        )

    if dec_val.is_nan() or dec_val.is_infinite():
        return NormalizedAmount(
            raw=raw_str,
            value=None,
            valid=False,
            indicator=indicator,
            error="Amount is non-finite.",
        )

    if negative and dec_val > 0:
        dec_val = -dec_val
    elif indicator == "DR" and not negative and dec_val > 0 and not cleaned.startswith("-"):
        dec_val = -dec_val

    if quantize_min_scale:
        dec_val = dec_val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return NormalizedAmount(
        raw=raw_str,
        value=dec_val,
        valid=True,
        indicator=indicator,
    )


def format_decimal(value: Decimal | None, *, min_places: int = 2) -> str | None:
    """Format a Decimal cleanly as a fixed-point string with zero scientific notation."""
    if value is None:
        return None
    normalized = format(value, "f")
    if "." not in normalized:
        return f"{normalized}.{'0' * min_places}"
    int_part, frac_part = normalized.split(".", 1)
    if len(frac_part) < min_places:
        frac_part = frac_part.ljust(min_places, "0")
    return f"{int_part}.{frac_part}"


def normalize_header_key(header: str) -> str:
    """Normalize a column header string for alias matching."""
    return _HEADER_CLEAN_RE.sub(" ", header.strip().lower()).strip()


def deduplicate_headers(raw_headers: list[Any]) -> list[str]:
    """Ensure every header is a unique, non-empty string while keeping readable names."""
    seen: dict[str, int] = {}
    result: list[str] = []
    for idx, item in enumerate(raw_headers, start=1):
        text = "" if item is None else str(item).strip()
        text = _WHITESPACE_RE.sub(" ", text)
        base = text if text else f"Column_{idx}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        if count == 1:
            result.append(base)
        else:
            result.append(f"{base}__{count}")
    return result


def detect_column_by_aliases(headers: list[str], aliases: tuple[str, ...]) -> str | None:
    """Pick the best matching column header for a list of canonical aliases."""
    normalized_headers = [(h, normalize_header_key(h)) for h in headers]

    # Pass 1: exact alias match in priority order
    for alias in aliases:
        for original, norm in normalized_headers:
            if norm == alias:
                return original

    # Pass 2: word-boundary / substring match
    for alias in aliases:
        pattern = re.compile(rf"(?:^|\s){re.escape(alias)}(?:\s|$)")
        for original, norm in normalized_headers:
            if pattern.search(norm):
                return original

    return None


def detect_utr_column(
    headers: list[str],
    rows: list[dict[str, Any]] | None = None,
) -> str | None:
    """Detect the most likely UTR column name from headers, or from narration content if needed."""
    by_alias = detect_column_by_aliases(headers, UTR_COLUMN_ALIASES)
    if by_alias is not None:
        return by_alias
    if not rows:
        return None

    # Fallback: scan text/particulars columns for embedded 12-digit UTR/RRN tokens
    amount_col = detect_amount_column(headers)
    date_col = detect_date_column(headers)
    desc_col = detect_description_column(headers)
    ordered_candidates = ([desc_col] if desc_col in headers else []) + [
        h for h in headers if h not in {amount_col, date_col, desc_col}
    ]
    sample = rows[:50]
    best_col: str | None = None
    best_hits = 0
    for col in ordered_candidates:
        hits = 0
        for row in sample:
            val = row.get(col)
            if val is None:
                continue
            res = extract_universal_utr(val)
            if res.valid and res.normalized and len(res.normalized) == 12 and res.normalized.isdigit():
                hits += 1
        if hits > best_hits:
            best_hits = hits
            best_col = col
    return best_col if best_hits > 0 else None


def detect_amount_column(headers: list[str]) -> str | None:
    """Detect the most likely Amount column name from a header list."""
    return detect_column_by_aliases(headers, AMOUNT_COLUMN_ALIASES)


def detect_date_column(headers: list[str]) -> str | None:
    """Detect the most likely Transaction Date column name."""
    return detect_column_by_aliases(headers, DATE_COLUMN_ALIASES)


def detect_description_column(headers: list[str]) -> str | None:
    """Detect the most likely Narration/Description column name."""
    return detect_column_by_aliases(headers, DESCRIPTION_COLUMN_ALIASES)
