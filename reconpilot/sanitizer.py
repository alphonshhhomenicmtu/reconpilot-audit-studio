"""CSV formula-injection neutralization and PII masking utilities."""

from __future__ import annotations

import re
from typing import Dict, Tuple

FORMULA_TRIGGER_CHARS = ("=", "+", "-", "@", "\t", "\r")
_PURE_NUMERIC_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")

# PII patterns (CN mobile, CN 18-digit Resident ID, Email, 16-19 digit bank/card, intl phone)
_CN_ID_RE = re.compile(r"(?<!\d)(\d{6})(?:19|20)(\d{6})(\d{3}[\dXx])(?!\d)")
_CARD_RE = re.compile(r"(?<!\d)(\d{4})[\s-]?(\d{4})[\s-]?(\d{4})[\s-]?(\d{4,7})(?!\d)")
_CN_MOBILE_RE = re.compile(r"(?<!\d)(1[3-9]\d)(\d{4})(\d{4})(?!\d)")
_INTL_PHONE_RE = re.compile(r"(\+\d{1,3}[\s-]?)(\d{2,4})[\s-]?(\d{3,4})[\s-]?(\d{4})(?!\d)")
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-])([A-Za-z0-9._%+-]*)(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def is_formula_injection(value: str, allow_signed_number: bool = False) -> bool:
    """Return True if a CSV cell starts with a spreadsheet formula trigger character."""
    if not value:
        return False
    stripped_leading_spaces = value.lstrip(" ")
    if not stripped_leading_spaces:
        return False
    if allow_signed_number and _PURE_NUMERIC_RE.match(stripped_leading_spaces):
        return False
    return stripped_leading_spaces[0] in FORMULA_TRIGGER_CHARS or value[0] in FORMULA_TRIGGER_CHARS


def neutralize_csv_cell(value: object, allow_signed_number: bool = False) -> Tuple[str, bool]:
    """Neutralize spreadsheet formula payloads by prefixing a safe apostrophe."""
    text = "" if value is None else str(value)
    if is_formula_injection(text, allow_signed_number=allow_signed_number):
        return "'" + text, True
    return text, False


def mask_pii(text: str) -> Tuple[str, int]:
    """Mask CN mobile numbers, 18-digit IDs, emails, bank cards, and international phones."""
    if not text:
        return text, 0

    masked = text
    hits = 0

    def _sub(pattern: re.Pattern[str], repl: object, current: str) -> Tuple[str, int]:
        count = 0

        def _cb(match: re.Match[str]) -> str:
            nonlocal count
            count += 1
            return repl(match) if callable(repl) else match.expand(str(repl))

        return pattern.sub(_cb, current), count

    masked, c = _sub(_CN_ID_RE, lambda m: f"{m.group(1)}********{m.group(3)}", masked)
    hits += c

    masked, c = _sub(
        _CARD_RE,
        lambda m: f"****-****-****-{m.group(4)[-4:]}",
        masked,
    )
    hits += c

    masked, c = _sub(_CN_MOBILE_RE, lambda m: f"{m.group(1)}****{m.group(3)}", masked)
    hits += c

    masked, c = _sub(_INTL_PHONE_RE, lambda m: f"{m.group(1)}***-***-{m.group(4)}", masked)
    hits += c

    masked, c = _sub(_EMAIL_RE, lambda m: f"{m.group(1)}***{m.group(3)}", masked)
    hits += c

    return masked, hits


def sanitize_record(
    record: Dict[str, str],
    numeric_fields: Tuple[str, ...] = (),
) -> Tuple[Dict[str, str], int, int]:
    """Sanitize a text row dictionary: mask PII and count/flag formula triggers."""
    clean: Dict[str, str] = {}
    pii_hits = 0
    formula_hits = 0
    num_set = set(numeric_fields)
    for k, v in record.items():
        raw = "" if v is None else str(v)
        if k not in num_set and is_formula_injection(raw, allow_signed_number=False):
            formula_hits += 1
        masked, m_hits = mask_pii(raw)
        pii_hits += m_hits
        clean[k] = masked
    return clean, pii_hits, formula_hits
