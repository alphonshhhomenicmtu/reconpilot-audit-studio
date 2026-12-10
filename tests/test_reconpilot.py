"""Comprehensive pytest suite for ReconPilot (>=20 deterministic tests)."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import subprocess
import sys

import pytest

from reconpilot import (
    PRESETS,
    ReconciliationConfig,
    compute_fee_cents,
    format_cents,
    get_preset,
    mask_pii,
    neutralize_csv_cell,
    parse_money_to_cents,
    reconcile_csv_texts,
    render_discrepancy_csv,
    render_markdown_report,
    to_summary_dict,
)


# 1. Exact integer-cent money tests
def test_parse_money_to_cents_valid_strings_and_ints() -> None:
    assert parse_money_to_cents("1,299.50") == 129_950
    assert parse_money_to_cents("¥358.40") == 35_840
    assert parse_money_to_cents("$49.99") == 4_999
    assert parse_money_to_cents("-12.05") == -1_205
    assert parse_money_to_cents("USD 0.1") == 10
    assert parse_money_to_cents(42) == 4_200


@pytest.mark.parametrize("bad", [12.34, True, False, "", "   ", "NaN", "Infinity", "1e4", "1.234", "abc", None])
def test_parse_money_to_cents_rejects_invalid_inputs(bad: object) -> None:
    with pytest.raises(ValueError):
        parse_money_to_cents(bad)


def test_compute_fee_cents_exact_integer_half_up() -> None:
    # Exact half-up boundaries where float truncation/banker's rounding drifts
    assert compute_fee_cents(1, 5_000) == 1
    assert compute_fee_cents(3, 5_000) == 2
    assert compute_fee_cents(8_995, 290) == 261
    assert compute_fee_cents(7_500, 290) == 218
    assert compute_fee_cents(10**16 + 1, 5_000) == 5 * 10**15 + 1
    with pytest.raises(ValueError):
        compute_fee_cents(-1, 100)
    with pytest.raises(ValueError):
        compute_fee_cents(100, 10_001)


def test_format_cents_large_integers_zero_float_drift() -> None:
    assert format_cents(129_950, "¥") == "¥1,299.50"
    assert format_cents(-1_205, "$") == "-$12.05"
    assert format_cents(500, "$", signed=True) == "+$5.00"
    assert format_cents(10**18 + 7, "¥") == "¥10,000,000,000,000,000.07"


# 2. Sanitizer & PII masking tests
@pytest.mark.parametrize(
    "payload",
    [
        '=HYPERLINK("http://evil.invalid","Click")',
        "+cmd|' /C calc'!A0",
        "-2+3+cmd|' /C calc'!A0",
        "@SUM(1+1)",
        "\t=1+1",
        "\r=1+1",
        "  =1+1",
    ],
)
def test_neutralize_csv_formula_injection_all_triggers(payload: str) -> None:
    safe, triggered = neutralize_csv_cell(payload)
    assert triggered is True
    assert safe.startswith("'")


def test_neutralize_csv_preserves_plain_text_and_signed_numbers_when_allowed() -> None:
    safe_txt, trig_txt = neutralize_csv_cell("Normal order note")
    assert trig_txt is False and safe_txt == "Normal order note"

    safe_num, trig_num = neutralize_csv_cell("-12.50", allow_signed_number=True)
    assert trig_num is False and safe_num == "-12.50"

    safe_strict, trig_strict = neutralize_csv_cell("-12.50", allow_signed_number=False)
    assert trig_strict is True and safe_strict == "'-12.50"


def test_mask_pii_covers_cn_mobile_id_card_email_and_intl_phone() -> None:
    raw = "客户手机 13812345678 身份证 11010119900307123X 邮箱 alice.wu@corp.cn 卡号 6222021001123456789 电话 +1-415-555-0192"
    masked, hits = mask_pii(raw)
    assert hits == 5
    assert "13812345678" not in masked and "138****5678" in masked
    assert "11010119900307123X" not in masked and "110101********123X" in masked
    assert "alice.wu@corp.cn" not in masked and "a***@corp.cn" in masked
    assert "6222021001123456789" not in masked and "****-****-****-6789" in masked
    assert "415-555-0192" not in masked and "+1-***-***-0192" in masked


# 3. Core 5 discrepancy detectors
def test_detects_unmatched_order_and_orphan_settlement() -> None:
    orders = "order_id,order_time,gross_amount,expected_fee_bps,status\nO1,2026-12-01T10:00:00+08:00,100.00,100,paid\n"
    settlements = "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout\nS9,O9,2026-12-01T10:05:00+08:00,50.00,0.50,49.50\n"
    res = reconcile_csv_texts(orders, settlements)
    cats = {d.category for d in res.discrepancies}
    assert cats == {"UNMATCHED_ORDER", "ORPHAN_SETTLEMENT"}
    assert res.matched_clean_orders == 0
    assert res.expected_net_cents == 9_900
    assert res.actual_settled_net_cents == 4_950
    assert res.net_variance_cents == -4_950


def test_detects_orphan_refund() -> None:
    orders = "order_id,order_time,gross_amount,expected_fee_bps,status\nO1,2026-12-01T10:00:00+08:00,100.00,0,paid\n"
    settlements = "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout\nS1,O1,2026-12-01T10:05:00+08:00,100.00,0.00,100.00\n"
    refunds = "order_id,refund_amount,logistics_fee\nO_GHOST,15.00,2.50\n"
    res = reconcile_csv_texts(orders, settlements, refunds)
    assert [d.category for d in res.discrepancies] == ["ORPHAN_REFUND"]
    assert res.discrepancies[0].variance_cents == -1_750


def test_detects_fee_overcharge_separately_from_penny_drift() -> None:
    orders = "\n".join(
        [
            "order_id,order_time,gross_amount,expected_fee_bps,status",
            "O1,2026-12-01T10:00:00+08:00,200.00,100,paid",
            "O2,2026-12-01T10:00:00+08:00,100.00,100,paid",
        ]
    )
    settlements = "\n".join(
        [
            "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout",
            "S1,O1,2026-12-01T10:05:00+08:00,200.00,4.00,196.00",
            "S2,O2,2026-12-01T10:05:00+08:00,100.00,1.00,98.98",
        ]
    )
    res = reconcile_csv_texts(orders, settlements)
    by_order = {d.order_id: d for d in res.discrepancies}
    assert by_order["O1"].category == "FEE_OVERCHARGE"
    assert by_order["O1"].variance_cents == -200
    assert by_order["O2"].category == "PENNY_DRIFT"
    assert by_order["O2"].variance_cents == -2


def test_detects_duplicate_settlement_payouts_critical() -> None:
    orders = "order_id,order_time,gross_amount,expected_fee_bps,status\nO1,2026-12-01T10:00:00+08:00,100.00,100,paid\n"
    settlements = "\n".join(
        [
            "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout",
            "S1A,O1,2026-12-01T10:01:00+08:00,100.00,1.00,99.00",
            "S1B,O1,2026-12-01T10:02:00+08:00,100.00,1.00,99.00",
        ]
    )
    res = reconcile_csv_texts(orders, settlements)
    assert len(res.discrepancies) == 1
    d = res.discrepancies[0]
    assert d.category == "DUPLICATE_SETTLEMENT"
    assert d.severity == "CRITICAL"
    assert d.variance_cents == 9_900


def test_detects_timezone_and_month_end_cutoff_mismatch() -> None:
    # 2026-11-30T15:50:00Z == 2026-11-30T23:50:00+08:00 vs 2026-11-30T16:05:00Z == 2026-12-01T00:05:00+08:00
    orders = "order_id,order_time,gross_amount,expected_fee_bps,status\nO1,2026-11-30T15:50:00Z,100.00,0,paid\n"
    settlements = "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout\nS1,O1,2026-11-30T16:05:00Z,100.00,0.00,100.00\n"
    res = reconcile_csv_texts(orders, settlements, config=ReconciliationConfig(report_tz_offset_hours=8))
    assert len(res.discrepancies) == 1
    d = res.discrepancies[0]
    assert d.category == "CUTOFF_DATE_MISMATCH"
    assert d.severity == "MEDIUM"
    assert d.order_date_local == "2026-11-30"
    assert d.settle_date_local == "2026-12-01"
    assert d.variance_cents == 0


def test_detects_cancelled_order_paid_as_orphan_settlement() -> None:
    orders = "order_id,order_time,gross_amount,expected_fee_bps,status\nO1,2026-12-01T10:00:00+08:00,100.00,0,cancelled\n"
    settlements = "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout\nS1,O1,2026-12-01T10:10:00+08:00,100.00,0.00,100.00\n"
    res = reconcile_csv_texts(orders, settlements)
    assert res.active_orders == 0
    assert [d.category for d in res.discrepancies] == ["ORPHAN_SETTLEMENT"]


def test_refund_and_logistics_deduction_clean_match() -> None:
    orders = "order_id,order_time,gross_amount,expected_fee_bps,status\nO1,2026-12-01T10:00:00+08:00,200.00,250,paid\n"
    settlements = "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout\nS1,O1,2026-12-01T11:00:00+08:00,200.00,5.00,165.00\n"
    refunds = "order_id,refund_amount,logistics_fee\nO1,25.00,5.00\n"
    res = reconcile_csv_texts(orders, settlements, refunds)
    assert res.discrepancies == []
    assert res.matched_clean_orders == 1
    assert res.net_variance_cents == 0


def test_chinese_column_headers_and_utf8_bom_supported() -> None:
    orders = "\ufeff订单号,下单时间,订单金额,费率bps,状态,备注\nCN-01,2026-12-01 10:00:00,100.00,60,paid,手机13900001111\n"
    settlements = "\ufeff流水号,订单号,结算时间,结算总额,通道手续费,实收金额\nW-01,CN-01,2026-12-01 10:05:00,100.00,0.60,99.40\n"
    res = reconcile_csv_texts(orders, settlements)
    assert res.discrepancies == []
    assert res.matched_clean_orders == 1
    assert res.pii_masked_count == 1


def test_formula_injection_flagged_and_neutralized_in_discrepancy_csv() -> None:
    orders = 'order_id,order_time,gross_amount,expected_fee_bps,status,note\nO1,2026-12-01T10:00:00+08:00,100.00,0,paid,"=HYPERLINK(""http://x.test"",""pay"")"\n'
    settlements = "settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout\nS1,O1,2026-12-01T10:05:00+08:00,100.00,0.00,100.00\n"
    res = reconcile_csv_texts(orders, settlements)
    assert res.formulas_neutralized_count == 1
    assert any(d.category == "FORMULA_INJECTION_SANITIZED" for d in res.discrepancies)
    csv_out = render_discrepancy_csv(res)
    rows = list(csv.DictReader(io.StringIO(csv_out)))
    assert len(rows) == 1
    assert rows[0]["sanitized_note"].startswith("'=")


# 4. Built-in presets & deterministic audit SHA-256 tests
@pytest.mark.parametrize("preset_id", sorted(PRESETS.keys()))
def test_all_three_presets_detect_all_five_core_anomaly_families(preset_id: str) -> None:
    preset = get_preset(preset_id)
    res1 = reconcile_csv_texts(
        str(preset["orders_csv"]),
        str(preset["settlements_csv"]),
        str(preset["refunds_csv"]),
        config=preset["config"],  # type: ignore[arg-type]
    )
    res2 = reconcile_csv_texts(
        str(preset["orders_csv"]),
        str(preset["settlements_csv"]),
        str(preset["refunds_csv"]),
        config=preset["config"],  # type: ignore[arg-type]
    )
    assert res1.audit_sha256 == res2.audit_sha256
    cats = {d.category for d in res1.discrepancies}
    for required_cat in (
        "UNMATCHED_ORDER",
        "FEE_OVERCHARGE",
        "PENNY_DRIFT",
        "DUPLICATE_SETTLEMENT",
        "CUTOFF_DATE_MISMATCH",
        "FORMULA_INJECTION_SANITIZED",
    ):
        assert required_cat in cats, f"{preset_id} missing {required_cat}"
    assert res1.pii_masked_count >= 1
    assert res1.formulas_neutralized_count >= 1

    # Verify zero raw PII leaks into JSON, CSV, or Markdown outputs
    summary_text = json.dumps(to_summary_dict(res1), ensure_ascii=False)
    csv_text = render_discrepancy_csv(res1)
    md_text = render_markdown_report(res1)
    for raw_pii in ("13912345678", "11010119900307123X", "6222021001123456789", "alice.wu@shopper.example"):
        assert raw_pii not in summary_text
        assert raw_pii not in csv_text
        assert raw_pii not in md_text


def test_markdown_report_contains_sha256_and_variance() -> None:
    preset = get_preset("cross_border")
    res = reconcile_csv_texts(
        str(preset["orders_csv"]),
        str(preset["settlements_csv"]),
        str(preset["refunds_csv"]),
        config=preset["config"],  # type: ignore[arg-type]
    )
    md = render_markdown_report(res)
    assert res.audit_sha256 in md
    assert "DUPLICATE_SETTLEMENT" in md
    assert "FORMULA_INJECTION_SANITIZED" in md


# 5. CLI End-to-End tests
def test_cli_reconcile_e2e_outputs_json_csv_and_md(tmp_path: Path) -> None:
    preset = get_preset("domestic_pos")
    o_file = tmp_path / "orders.csv"
    s_file = tmp_path / "settlements.csv"
    r_file = tmp_path / "refunds.csv"
    o_file.write_text(str(preset["orders_csv"]), encoding="utf-8")
    s_file.write_text(str(preset["settlements_csv"]), encoding="utf-8")
    r_file.write_text(str(preset["refunds_csv"]), encoding="utf-8")

    out_json = tmp_path / "summary.json"
    out_csv = tmp_path / "discrepancies.csv"
    out_md = tmp_path / "report.md"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "reconpilot.cli",
            "reconcile",
            "--orders",
            str(o_file),
            "--settlements",
            str(s_file),
            "--refunds",
            str(r_file),
            "--currency-symbol",
            "¥",
            "--currency-code",
            "CNY",
            "--out-json",
            str(out_json),
            "--out-csv",
            str(out_csv),
            "--out-md",
            str(out_md),
        ],
        cwd=str(Path(__file__).resolve().parent.parent),
        capture_output=True,
        text=True,
        check=True,
    )
    summary = json.loads(out_json.read_text(encoding="utf-8"))
    assert json.loads(proc.stdout) == summary
    assert summary["counts"]["discrepancy_count"] >= 6
    assert out_csv.exists() and "FORMULA_INJECTION_SANITIZED" in out_csv.read_text(encoding="utf-8")
    assert out_md.exists() and summary["audit_sha256"] in out_md.read_text(encoding="utf-8")


def test_cli_run_preset_and_list_presets(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parent.parent
    list_proc = subprocess.run(
        [sys.executable, "-m", "reconpilot.cli", "list-presets"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=True,
    )
    items = json.loads(list_proc.stdout)
    assert {x["id"] for x in items} == {"cross_border", "domestic_pos", "enterprise_invoice"}

    out_dir = tmp_path / "preset_out"
    run_proc = subprocess.run(
        [sys.executable, "-m", "reconpilot.cli", "run-preset", "--preset", "enterprise_invoice", "--out-dir", str(out_dir)],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=True,
    )
    summary = json.loads(run_proc.stdout)
    assert summary["currency_code"] == "CNY"
    assert (out_dir / "summary.json").exists()
    assert (out_dir / "discrepancies.csv").exists()
    assert (out_dir / "report.md").exists()


def test_python_and_browser_js_engine_exact_parity_across_all_presets() -> None:
    """Verify web/recon_engine.js (BigInt) matches Python engine 1:1 on all 3 presets."""
    root = Path(__file__).resolve().parent.parent
    js_probe = """
import { reconcileCsvTexts, renderDiscrepancyCsv } from './web/recon_engine.js';
import { PRESETS } from './web/presets.js';

const out = {};
for (const [id, p] of Object.entries(PRESETS)) {
  const r = reconcileCsvTexts(p.orders_csv, p.settlements_csv, p.refunds_csv, p.config);
  out[id] = {
    expected_net_cents: r.expectedNetCents.toString(),
    actual_settled_net_cents: r.actualSettledNetCents.toString(),
    net_variance_cents: r.netVarianceCents.toString(),
    matched_clean_orders: r.matchedCleanOrders,
    pii_masked_count: r.piiMaskedCount,
    formulas_neutralized_count: r.formulasNeutralizedCount,
    discrepancies: r.discrepancies.map((d) => ({
      order_id: d.order_id,
      category: d.category,
      severity: d.severity,
      variance_cents: d.variance_cents.toString(),
    })),
    csv_preview_safe: renderDiscrepancyCsv(r).includes("'")
  };
}
console.log(JSON.stringify(out));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", js_probe],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=True,
    )
    js_results = json.loads(proc.stdout)

    for preset_id in sorted(PRESETS.keys()):
        p = get_preset(preset_id)
        py_res = reconcile_csv_texts(
            str(p["orders_csv"]),
            str(p["settlements_csv"]),
            str(p["refunds_csv"]),
            config=p["config"],  # type: ignore[arg-type]
        )
        js_res = js_results[preset_id]
        assert int(js_res["expected_net_cents"]) == py_res.expected_net_cents
        assert int(js_res["actual_settled_net_cents"]) == py_res.actual_settled_net_cents
        assert int(js_res["net_variance_cents"]) == py_res.net_variance_cents
        assert js_res["matched_clean_orders"] == py_res.matched_clean_orders
        assert js_res["pii_masked_count"] == py_res.pii_masked_count
        assert js_res["formulas_neutralized_count"] == py_res.formulas_neutralized_count
        assert js_res["csv_preview_safe"] is True
        py_discs = [
            {
                "order_id": d.order_id,
                "category": d.category,
                "severity": d.severity,
                "variance_cents": str(d.variance_cents),
            }
            for d in py_res.discrepancies
        ]
        assert js_res["discrepancies"] == py_discs

