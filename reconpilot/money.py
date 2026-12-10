"""Exact integer-cent monetary arithmetic (zero floating-point drift)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

CENTS_PER_UNIT = 100
_CURRENCY_STRIP_RE = re.compile(r"[\s,¥￥$€£]|(?i:\b(?:CNY|RMB|USD|EUR|HKD)\b)")
_DECIMAL_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")


def parse_money_to_cents(value: object) -> int:
    """Parse exact decimal string or integer currency amount into integer cents.

    Rejects binary floats, booleans, scientific notation, NaN/Infinity, and >2 decimal places.
    """
    if isinstance(value, bool):
        raise ValueError("Boolean is not a valid monetary value")
    if isinstance(value, int):
        return value * CENTS_PER_UNIT
    if not isinstance(value, str):
        raise ValueError(f"Unsupported monetary value type: {type(value).__name__}")

    cleaned = _CURRENCY_STRIP_RE.sub("", value.strip())
    if not cleaned or not _DECIMAL_RE.match(cleaned):
        raise ValueError(f"Invalid monetary string: {value!r}")

    if "." in cleaned:
        _, frac = cleaned.split(".", 1)
        if len(frac) > 2:
            raise ValueError(f"Monetary amount exceeds 2 decimal places: {value!r}")

    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid monetary decimal: {value!r}") from exc

    if not dec.is_finite():
        raise ValueError(f"Non-finite monetary value: {value!r}")

    scaled = dec * Decimal(CENTS_PER_UNIT)
    if scaled != scaled.to_integral_value():
        raise ValueError(f"Amount is not exact integer cents: {value!r}")
    return int(scaled)


def compute_fee_cents(gross_cents: int, fee_bps: int) -> int:
    """Compute exact integer half-up fee in cents from basis points (100 bps = 1.00%)."""
    if isinstance(gross_cents, bool) or not isinstance(gross_cents, int):
        raise ValueError("gross_cents must be an int")
    if isinstance(fee_bps, bool) or not isinstance(fee_bps, int):
        raise ValueError("fee_bps must be an int")
    if gross_cents < 0:
        raise ValueError("gross_cents must be non-negative")
    if fee_bps < 0 or fee_bps > 10_000:
        raise ValueError("fee_bps must be between 0 and 10000")
    return (gross_cents * fee_bps + 5_000) // 10_000


def format_cents(cents: int, currency_symbol: str = "¥", signed: bool = False) -> str:
    """Format exact integer cents with thousands grouping using pure integer math."""
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise ValueError("cents must be an int")
    sign = "-" if cents < 0 else ("+" if signed and cents > 0 else "")
    major, minor = divmod(abs(cents), CENTS_PER_UNIT)
    return f"{sign}{currency_symbol}{major:,}.{minor:02d}"
