"""Structured JSON summary, formula-safe discrepancy CSV, and Markdown audit report renderers."""

from __future__ import annotations

import csv
import io
from typing import Any, Dict

from .engine import ReconciliationResult
from .money import format_cents
from .sanitizer import neutralize_csv_cell


def to_summary_dict(result: ReconciliationResult) -> Dict[str, Any]:
    by_category: Dict[str, int] = {}
    by_severity: Dict[str, int] = {}
    for d in result.discrepancies:
        by_category[d.category] = by_category.get(d.category, 0) + 1
        by_severity[d.severity] = by_severity.get(d.severity, 0) + 1

    sym = result.currency_symbol
    return {
        "currency_code": result.currency_code,
        "currency_symbol": sym,
        "report_tz_offset_hours": result.report_tz_offset_hours,
        "audit_sha256": result.audit_sha256,
        "counts": {
            "total_orders": result.total_orders,
            "active_orders": result.active_orders,
            "total_settlement_rows": result.total_settlement_rows,
            "total_refund_rows": result.total_refund_rows,
            "matched_clean_orders": result.matched_clean_orders,
            "discrepancy_count": len(result.discrepancies),
            "pii_masked_count": result.pii_masked_count,
            "formulas_neutralized_count": result.formulas_neutralized_count,
            "by_category": by_category,
            "by_severity": by_severity,
        },
        "totals_cents": {
            "expected_gross_cents": result.expected_gross_cents,
            "expected_fee_cents": result.expected_fee_cents,
            "total_refund_cents": result.total_refund_cents,
            "total_logistics_cents": result.total_logistics_cents,
            "expected_net_cents": result.expected_net_cents,
            "actual_settled_net_cents": result.actual_settled_net_cents,
            "actual_settled_fee_cents": result.actual_settled_fee_cents,
            "net_variance_cents": result.net_variance_cents,
        },
        "totals_formatted": {
            "expected_gross": format_cents(result.expected_gross_cents, sym),
            "expected_fee": format_cents(result.expected_fee_cents, sym),
            "total_refund": format_cents(result.total_refund_cents, sym),
            "total_logistics": format_cents(result.total_logistics_cents, sym),
            "expected_net": format_cents(result.expected_net_cents, sym),
            "actual_settled_net": format_cents(result.actual_settled_net_cents, sym),
            "net_variance": format_cents(result.net_variance_cents, sym, signed=True),
        },
        "discrepancies": [
            {
                "discrepancy_id": d.discrepancy_id,
                "order_id": d.order_id,
                "category": d.category,
                "severity": d.severity,
                "expected_cents": d.expected_cents,
                "actual_cents": d.actual_cents,
                "variance_cents": d.variance_cents,
                "variance_formatted": format_cents(d.variance_cents, sym, signed=True),
                "order_date_local": d.order_date_local,
                "settle_date_local": d.settle_date_local,
                "source_sheet": d.source_sheet,
                "detail_zh": d.detail_zh,
                "detail_en": d.detail_en,
                "sanitized_note": d.sanitized_note,
            }
            for d in result.discrepancies
        ],
    }


def render_discrepancy_csv(result: ReconciliationResult) -> str:
    """Render formula-safe, PII-masked discrepancy CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "discrepancy_id",
            "order_id",
            "category",
            "severity",
            "expected_amount",
            "actual_amount",
            "variance_amount",
            "order_date_local",
            "settle_date_local",
            "source_sheet",
            "detail_zh",
            "detail_en",
            "sanitized_note",
        ]
    )
    sym = result.currency_symbol
    for d in result.discrepancies:
        row_values = [
            neutralize_csv_cell(d.discrepancy_id)[0],
            neutralize_csv_cell(d.order_id)[0],
            neutralize_csv_cell(d.category)[0],
            neutralize_csv_cell(d.severity)[0],
            format_cents(d.expected_cents, sym),
            format_cents(d.actual_cents, sym),
            format_cents(d.variance_cents, sym, signed=True),
            neutralize_csv_cell(d.order_date_local)[0],
            neutralize_csv_cell(d.settle_date_local)[0],
            neutralize_csv_cell(d.source_sheet)[0],
            neutralize_csv_cell(d.detail_zh)[0],
            neutralize_csv_cell(d.detail_en)[0],
            neutralize_csv_cell(d.sanitized_note)[0],
        ]
        writer.writerow(row_values)
    return buf.getvalue()


def render_markdown_report(result: ReconciliationResult) -> str:
    sym = result.currency_symbol
    lines = [
        "# ReconPilot Multi-Sheet Reconciliation Audit Report",
        "",
        f"- **Currency / Timezone**: `{result.currency_code}` (`{sym}`) | `UTC+{result.report_tz_offset_hours}`",
        f"- **Audit SHA-256**: `{result.audit_sha256}`",
        f"- **Orders Audited**: `{result.active_orders}` active (`{result.matched_clean_orders}` clean matched) | `{result.total_settlement_rows}` settlement rows | `{result.total_refund_rows}` refund/logistics rows",
        f"- **Expected Net Payout**: `{format_cents(result.expected_net_cents, sym)}` | **Actual Settled Net**: `{format_cents(result.actual_settled_net_cents, sym)}` | **Net Variance**: `{format_cents(result.net_variance_cents, sym, signed=True)}`",
        f"- **Security & Privacy Hygiene**: `{result.pii_masked_count}` PII tokens masked | `{result.formulas_neutralized_count}` CSV formula payloads neutralized",
        "",
        "## Discrepancy Ledger",
        "",
        "| ID | Order ID | Category | Severity | Variance | Order / Settle Date | Summary |",
        "| :--- | :--- | :--- | :---: | ---: | :--- | :--- |",
    ]
    if not result.discrepancies:
        lines.append("| - | - | `NONE` | `OK` | `0.00` | - | Zero discrepancies detected |")
    else:
        for d in result.discrepancies:
            dates = f"{d.order_date_local or '-'} / {d.settle_date_local or '-'}"
            lines.append(
                f"| `{d.discrepancy_id}` | `{d.order_id}` | `{d.category}` | **{d.severity}** | "
                f"`{format_cents(d.variance_cents, sym, signed=True)}` | `{dates}` | {d.detail_zh} |"
            )
    lines.append("")
    return "\n".join(lines)
