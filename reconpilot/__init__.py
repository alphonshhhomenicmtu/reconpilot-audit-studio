"""ReconPilot: Zero-dependency exact integer-cent multi-sheet reconciliation engine."""

from .engine import ReconciliationConfig, ReconciliationResult, reconcile_csv_texts, reconcile_rows
from .money import compute_fee_cents, format_cents, parse_money_to_cents
from .presets import PRESETS, get_preset
from .reporting import render_discrepancy_csv, render_markdown_report, to_summary_dict
from .sanitizer import mask_pii, neutralize_csv_cell, sanitize_record

__all__ = [
    "PRESETS",
    "ReconciliationConfig",
    "ReconciliationResult",
    "compute_fee_cents",
    "format_cents",
    "get_preset",
    "mask_pii",
    "neutralize_csv_cell",
    "parse_money_to_cents",
    "reconcile_csv_texts",
    "reconcile_rows",
    "render_discrepancy_csv",
    "render_markdown_report",
    "sanitize_record",
    "to_summary_dict",
]
