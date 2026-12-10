"""Zero-dependency ReconPilot CLI."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import List, Optional

from .engine import ReconciliationConfig, reconcile_csv_texts
from .presets import PRESETS, get_preset
from .reporting import render_discrepancy_csv, render_markdown_report, to_summary_dict


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="reconpilot.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_rec = sub.add_parser("reconcile", help="Reconcile Orders, Settlements, and optional Refunds CSVs")
    p_rec.add_argument("--orders", required=True, help="Path to Orders/Invoices CSV")
    p_rec.add_argument("--settlements", required=True, help="Path to Payment Gateway/Bank Settlement CSV")
    p_rec.add_argument("--refunds", default="", help="Optional path to Logistics/Refund CSV")
    p_rec.add_argument("--currency-symbol", default="¥")
    p_rec.add_argument("--currency-code", default="CNY")
    p_rec.add_argument("--tz-offset", type=int, default=8)
    p_rec.add_argument("--out-json", default="", help="Optional path for structured JSON summary")
    p_rec.add_argument("--out-csv", default="", help="Optional path for formula-safe discrepancy CSV")
    p_rec.add_argument("--out-md", default="", help="Optional path for Markdown audit report")

    p_pre = sub.add_parser("run-preset", help="Run a built-in realistic business preset")
    p_pre.add_argument("--preset", required=True, choices=sorted(PRESETS.keys()))
    p_pre.add_argument("--out-dir", default="", help="Optional directory to write summary.json, discrepancies.csv, report.md")

    sub.add_parser("list-presets", help="List built-in presets")

    args = parser.parse_args(argv)

    if args.command == "list-presets":
        items = [
            {"id": k, "title_zh": v["title_zh"], "title_en": v["title_en"]}
            for k, v in PRESETS.items()
        ]
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0

    if args.command == "run-preset":
        preset = get_preset(args.preset)
        result = reconcile_csv_texts(
            orders_csv=str(preset["orders_csv"]),
            settlements_csv=str(preset["settlements_csv"]),
            refunds_csv=str(preset["refunds_csv"]),
            config=preset["config"],  # type: ignore[arg-type]
        )
        summary = to_summary_dict(result)
        if args.out_dir:
            out = Path(args.out_dir)
            out.mkdir(parents=True, exist_ok=True)
            (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (out / "discrepancies.csv").write_text(render_discrepancy_csv(result), encoding="utf-8")
            (out / "report.md").write_text(render_markdown_report(result), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.command == "reconcile":
        orders_csv = Path(args.orders).read_text(encoding="utf-8")
        settlements_csv = Path(args.settlements).read_text(encoding="utf-8")
        refunds_csv = Path(args.refunds).read_text(encoding="utf-8") if args.refunds else ""
        cfg = ReconciliationConfig(
            currency_symbol=args.currency_symbol,
            currency_code=args.currency_code,
            report_tz_offset_hours=args.tz_offset,
        )
        result = reconcile_csv_texts(orders_csv, settlements_csv, refunds_csv, config=cfg)
        summary = to_summary_dict(result)
        if args.out_json:
            Path(args.out_json).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.out_csv:
            Path(args.out_csv).write_text(render_discrepancy_csv(result), encoding="utf-8")
        if args.out_md:
            Path(args.out_md).write_text(render_markdown_report(result), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
