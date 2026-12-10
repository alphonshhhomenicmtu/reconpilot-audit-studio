"""Three-way deterministic integer-cent reconciliation engine.

Reconciles:
  1) Orders CSV (authoritative merchant/invoice records)
  2) Payment Gateway Settlement CSV (payouts & gateway fees)
  3) Logistics / Refund CSV (refunds & shipping/return deductions)

Detects 5 real-world discrepancy classes:
  - Missing / unmatched order IDs (UNMATCHED_ORDER, ORPHAN_SETTLEMENT, ORPHAN_REFUND)
  - Fee/commission overcharges & penny-rounding drift (FEE_OVERCHARGE, PENNY_DRIFT, NET_AMOUNT_MISMATCH)
  - Duplicate settlement payouts (DUPLICATE_SETTLEMENT)
  - Date / timezone cutoff boundary mismatches (CUTOFF_DATE_MISMATCH)
  - CSV formula-injection payloads neutralized & PII masked (FORMULA_INJECTION_SANITIZED)
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from typing import Dict, List, Optional, Sequence, Tuple

from .money import compute_fee_cents, format_cents, parse_money_to_cents
from .sanitizer import is_formula_injection, mask_pii, neutralize_csv_cell


@dataclass(frozen=True)
class ReconciliationConfig:
    currency_symbol: str = "¥"
    currency_code: str = "CNY"
    report_tz_offset_hours: int = 8
    penny_drift_max_cents: int = 10
    fee_tolerance_cents: int = 0


@dataclass
class Discrepancy:
    discrepancy_id: str
    order_id: str
    category: str
    severity: str
    expected_cents: int
    actual_cents: int
    variance_cents: int
    order_date_local: str
    settle_date_local: str
    detail_zh: str
    detail_en: str
    source_sheet: str
    sanitized_note: str = ""


@dataclass
class ReconciliationResult:
    currency_symbol: str
    currency_code: str
    report_tz_offset_hours: int
    total_orders: int
    active_orders: int
    total_settlement_rows: int
    total_refund_rows: int
    matched_clean_orders: int
    expected_gross_cents: int
    expected_fee_cents: int
    total_refund_cents: int
    total_logistics_cents: int
    expected_net_cents: int
    actual_settled_net_cents: int
    actual_settled_fee_cents: int
    net_variance_cents: int
    pii_masked_count: int
    formulas_neutralized_count: int
    discrepancies: List[Discrepancy] = field(default_factory=list)
    audit_sha256: str = ""


def _parse_iso_to_local_date(ts_str: str, tz_offset_hours: int) -> Tuple[Optional[datetime], str]:
    raw = (ts_str or "").strip()
    if not raw:
        return None, ""
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        # Handle YYYY-MM-DD HH:MM:SS fallback
        try:
            dt = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            try:
                dt = datetime.strptime(raw[:10], "%Y-%m-%d")
            except ValueError:
                return None, raw[:10]
    target_tz = timezone(timedelta(hours=tz_offset_hours))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=target_tz)
    local_dt = dt.astimezone(target_tz)
    return local_dt, local_dt.strftime("%Y-%m-%d")


def _pick(row: Dict[str, str], keys: Sequence[str], default: str = "") -> str:
    for k in keys:
        if k in row and row[k] is not None and str(row[k]).strip() != "":
            return str(row[k]).strip()
    return default


def _parse_csv_text(text: str) -> List[Dict[str, str]]:
    cleaned = text.lstrip("\ufeff")
    if not cleaned.strip():
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    rows: List[Dict[str, str]] = []
    for raw_row in reader:
        if not raw_row:
            continue
        norm: Dict[str, str] = {}
        has_content = False
        for k, v in raw_row.items():
            if k is None:
                continue
            key = k.strip()
            val = "" if v is None else str(v).strip()
            if val:
                has_content = True
            norm[key] = val
        if has_content:
            rows.append(norm)
    return rows


def _parse_bps(raw: str) -> int:
    s = (raw or "0").strip()
    if not s:
        return 0
    if s.endswith("%"):
        # e.g. "2.9%" -> 290 bps using exact decimal cents helper
        pct_cents = parse_money_to_cents(s[:-1])
        return pct_cents
    val = int(s)
    if val < 0 or val > 10_000:
        raise ValueError(f"fee_bps out of range: {raw!r}")
    return val


def reconcile_csv_texts(
    orders_csv: str,
    settlements_csv: str,
    refunds_csv: str = "",
    config: Optional[ReconciliationConfig] = None,
) -> ReconciliationResult:
    return reconcile_rows(
        order_rows=_parse_csv_text(orders_csv),
        settlement_rows=_parse_csv_text(settlements_csv),
        refund_rows=_parse_csv_text(refunds_csv),
        config=config,
    )


def reconcile_rows(
    order_rows: Sequence[Dict[str, str]],
    settlement_rows: Sequence[Dict[str, str]],
    refund_rows: Sequence[Dict[str, str]] = (),
    config: Optional[ReconciliationConfig] = None,
) -> ReconciliationResult:
    cfg = config or ReconciliationConfig()
    discrepancies: List[Discrepancy] = []
    pii_masked_total = 0
    formulas_total = 0
    disc_seq = 0

    def _add_disc(
        *,
        order_id: str,
        category: str,
        severity: str,
        expected_cents: int,
        actual_cents: int,
        variance_cents: int,
        order_date_local: str,
        settle_date_local: str,
        detail_zh: str,
        detail_en: str,
        source_sheet: str,
        sanitized_note: str = "",
    ) -> None:
        nonlocal disc_seq
        disc_seq += 1
        discrepancies.append(
            Discrepancy(
                discrepancy_id=f"DISC-{disc_seq:04d}",
                order_id=order_id,
                category=category,
                severity=severity,
                expected_cents=expected_cents,
                actual_cents=actual_cents,
                variance_cents=variance_cents,
                order_date_local=order_date_local,
                settle_date_local=settle_date_local,
                detail_zh=detail_zh,
                detail_en=detail_en,
                source_sheet=source_sheet,
                sanitized_note=sanitized_note,
            )
        )

    def _scan_text_fields(sheet: str, order_id: str, row: Dict[str, str], numeric_keys: Sequence[str]) -> str:
        nonlocal pii_masked_total, formulas_total
        num_set = set(numeric_keys)
        sanitized_notes: List[str] = []
        for k, raw in row.items():
            if not raw:
                continue
            masked, m_hits = mask_pii(raw)
            pii_masked_total += m_hits
            if k not in num_set and is_formula_injection(raw, allow_signed_number=False):
                formulas_total += 1
                safe_cell, _ = neutralize_csv_cell(masked, allow_signed_number=False)
                sanitized_notes.append(f"{k}={safe_cell}")
                _add_disc(
                    order_id=order_id or "(unknown)",
                    category="FORMULA_INJECTION_SANITIZED",
                    severity="HIGH",
                    expected_cents=0,
                    actual_cents=0,
                    variance_cents=0,
                    order_date_local="",
                    settle_date_local="",
                    detail_zh=f"表格 {sheet} 字段 {k} 检测到潜在公式注入，导出时已安全转义前缀单引号",
                    detail_en=f"Neutralized spreadsheet formula payload in {sheet}.{k} with safe leading apostrophe",
                    source_sheet=sheet,
                    sanitized_note=safe_cell,
                )
            elif k in ("note", "memo", "customer_contact", "备注", "客户联系") and masked:
                sanitized_notes.append(masked)
        return " | ".join(sanitized_notes)

    # 1. Parse Orders
    orders: Dict[str, Dict[str, object]] = {}
    order_numeric_keys = ("gross_amount", "expected_fee_bps", "amount", "订单金额", "费率bps")
    active_orders = 0
    for row in order_rows:
        oid = _pick(row, ("order_id", "invoice_id", "订单号", "发票号"))
        if not oid:
            continue
        note = _scan_text_fields("orders", oid, row, order_numeric_keys)
        status = _pick(row, ("status", "状态"), "paid").lower()
        gross_cents = parse_money_to_cents(_pick(row, ("gross_amount", "amount", "订单金额", "发票金额"), "0"))
        fee_bps = _parse_bps(_pick(row, ("expected_fee_bps", "fee_bps", "费率bps"), "0"))
        expected_fee = compute_fee_cents(gross_cents, fee_bps)
        order_dt, order_date_local = _parse_iso_to_local_date(
            _pick(row, ("order_time", "invoice_date", "下单时间", "开票日期")),
            cfg.report_tz_offset_hours,
        )
        orders[oid] = {
            "order_id": oid,
            "status": status,
            "gross_cents": gross_cents,
            "fee_bps": fee_bps,
            "expected_fee_cents": expected_fee,
            "order_dt": order_dt,
            "order_date_local": order_date_local,
            "note": note,
        }
        if status not in ("cancelled", "void"):
            active_orders += 1

    # 2. Parse Logistics / Refunds
    refunds_by_order: Dict[str, Dict[str, int]] = {}
    refund_numeric_keys = ("refund_amount", "logistics_fee", "deduction_amount", "退款金额", "物流扣费")
    for row in refund_rows:
        oid = _pick(row, ("order_id", "invoice_id", "订单号", "发票号"))
        note = _scan_text_fields("refunds", oid, row, refund_numeric_keys)
        ref_cents = parse_money_to_cents(_pick(row, ("refund_amount", "退款金额"), "0"))
        log_cents = parse_money_to_cents(_pick(row, ("logistics_fee", "deduction_amount", "物流扣费"), "0"))
        if oid not in orders:
            _add_disc(
                order_id=oid or "(missing)",
                category="ORPHAN_REFUND",
                severity="MEDIUM",
                expected_cents=0,
                actual_cents=-(ref_cents + log_cents),
                variance_cents=-(ref_cents + log_cents),
                order_date_local="",
                settle_date_local="",
                detail_zh=f"退款/物流表出现订单表不存在的单号 {oid}，扣减合计 {format_cents(ref_cents + log_cents, cfg.currency_symbol)}",
                detail_en=f"Refund/logistics row references missing order {oid} totaling {format_cents(ref_cents + log_cents, cfg.currency_symbol)}",
                source_sheet="refunds",
                sanitized_note=note,
            )
            continue
        bucket = refunds_by_order.setdefault(oid, {"refund_cents": 0, "logistics_cents": 0})
        bucket["refund_cents"] += ref_cents
        bucket["logistics_cents"] += log_cents

    # 3. Parse Gateway Settlements
    settlements_by_order: Dict[str, List[Dict[str, object]]] = {}
    settle_numeric_keys = ("settled_gross", "gateway_fee", "net_payout", "结算总额", "通道手续费", "实收金额")
    actual_settled_net_total = 0
    actual_settled_fee_total = 0

    for row in settlement_rows:
        oid = _pick(row, ("order_id", "invoice_id", "订单号", "发票号"))
        sid = _pick(row, ("settlement_id", "payout_id", "回单号", "流水号"))
        note = _scan_text_fields("settlements", oid, row, settle_numeric_keys)
        settled_gross = parse_money_to_cents(_pick(row, ("settled_gross", "结算总额"), "0"))
        gateway_fee = parse_money_to_cents(_pick(row, ("gateway_fee", "通道手续费"), "0"))
        net_payout = parse_money_to_cents(_pick(row, ("net_payout", "实收金额"), "0"))
        settle_dt, settle_date_local = _parse_iso_to_local_date(
            _pick(row, ("settle_time", "payout_date", "结算时间", "到账日期")),
            cfg.report_tz_offset_hours,
        )
        actual_settled_net_total += net_payout
        actual_settled_fee_total += gateway_fee
        rec = {
            "settlement_id": sid,
            "order_id": oid,
            "settled_gross_cents": settled_gross,
            "gateway_fee_cents": gateway_fee,
            "net_payout_cents": net_payout,
            "settle_dt": settle_dt,
            "settle_date_local": settle_date_local,
            "note": note,
        }
        settlements_by_order.setdefault(oid, []).append(rec)

    # 4. Reconcile Orders vs Settlements & Refunds
    expected_gross_total = 0
    expected_fee_total = 0
    total_refund_cents = 0
    total_logistics_cents = 0
    expected_net_total = 0
    matched_clean = 0

    for oid in sorted(orders.keys()):
        o = orders[oid]
        status = str(o["status"])
        if status in ("cancelled", "void"):
            if oid in settlements_by_order:
                paid_sum = sum(int(s["net_payout_cents"]) for s in settlements_by_order[oid])
                _add_disc(
                    order_id=oid,
                    category="ORPHAN_SETTLEMENT",
                    severity="HIGH",
                    expected_cents=0,
                    actual_cents=paid_sum,
                    variance_cents=paid_sum,
                    order_date_local=str(o["order_date_local"]),
                    settle_date_local=str(settlements_by_order[oid][0]["settle_date_local"]),
                    detail_zh=f"已取消订单 {oid} 仍产生结算入账 {format_cents(paid_sum, cfg.currency_symbol)}",
                    detail_en=f"Cancelled order {oid} still received settlement payout {format_cents(paid_sum, cfg.currency_symbol)}",
                    source_sheet="settlements",
                )
            continue

        gross = int(o["gross_cents"])
        exp_fee = int(o["expected_fee_cents"])
        ref_info = refunds_by_order.get(oid, {"refund_cents": 0, "logistics_cents": 0})
        ref_cents = ref_info["refund_cents"]
        log_cents = ref_info["logistics_cents"]
        exp_net = gross - exp_fee - ref_cents - log_cents

        expected_gross_total += gross
        expected_fee_total += exp_fee
        total_refund_cents += ref_cents
        total_logistics_cents += log_cents
        expected_net_total += exp_net

        order_date_local = str(o["order_date_local"])
        s_rows = settlements_by_order.get(oid, [])

        if not s_rows:
            _add_disc(
                order_id=oid,
                category="UNMATCHED_ORDER",
                severity="HIGH",
                expected_cents=exp_net,
                actual_cents=0,
                variance_cents=-exp_net,
                order_date_local=order_date_local,
                settle_date_local="",
                detail_zh=f"订单 {oid} 缺失支付/回单结算记录，漏收预期净额 {format_cents(exp_net, cfg.currency_symbol)}",
                detail_en=f"Order {oid} missing settlement payout; expected net {format_cents(exp_net, cfg.currency_symbol)}",
                source_sheet="orders",
                sanitized_note=str(o["note"]),
            )
            continue

        order_has_issue = False
        first_s = s_rows[0]
        settle_date_local = str(first_s["settle_date_local"])

        # (C) Duplicate settlement payouts
        if len(s_rows) > 1:
            order_has_issue = True
            total_paid = sum(int(s["net_payout_cents"]) for s in s_rows)
            dup_excess = total_paid - exp_net
            sids = ", ".join(str(s["settlement_id"] or f"row#{i+1}") for i, s in enumerate(s_rows))
            _add_disc(
                order_id=oid,
                category="DUPLICATE_SETTLEMENT",
                severity="CRITICAL",
                expected_cents=exp_net,
                actual_cents=total_paid,
                variance_cents=dup_excess,
                order_date_local=order_date_local,
                settle_date_local=settle_date_local,
                detail_zh=f"订单 {oid} 出现 {len(s_rows)} 笔重复结算（{sids}），实收合计 {format_cents(total_paid, cfg.currency_symbol)}，偏差 {format_cents(dup_excess, cfg.currency_symbol, signed=True)}",
                detail_en=f"Order {oid} settled {len(s_rows)} times ({sids}); paid {format_cents(total_paid, cfg.currency_symbol)} vs expected {format_cents(exp_net, cfg.currency_symbol)}",
                source_sheet="settlements",
                sanitized_note=str(first_s["note"]),
            )
        else:
            actual_fee = int(first_s["gateway_fee_cents"])
            actual_net = int(first_s["net_payout_cents"])
            fee_excess = actual_fee - exp_fee

            # (B1) Fee / commission overcharge
            if fee_excess > cfg.fee_tolerance_cents:
                order_has_issue = True
                sev = "HIGH" if fee_excess >= 100 else "MEDIUM"
                _add_disc(
                    order_id=oid,
                    category="FEE_OVERCHARGE",
                    severity=sev,
                    expected_cents=exp_fee,
                    actual_cents=actual_fee,
                    variance_cents=-fee_excess,
                    order_date_local=order_date_local,
                    settle_date_local=settle_date_local,
                    detail_zh=f"订单 {oid} 通道手续费多扣：合同应扣 {format_cents(exp_fee, cfg.currency_symbol)}（{o['fee_bps']} bps），实扣 {format_cents(actual_fee, cfg.currency_symbol)}，多扣 {format_cents(fee_excess, cfg.currency_symbol)}",
                    detail_en=f"Gateway fee overcharge on {oid}: expected {format_cents(exp_fee, cfg.currency_symbol)} ({o['fee_bps']} bps), charged {format_cents(actual_fee, cfg.currency_symbol)}",
                    source_sheet="settlements",
                    sanitized_note=str(first_s["note"]),
                )

            # (B2) Penny-rounding drift or unexplained net mismatch (net of fee overcharge)
            residual_net_diff = (actual_net - exp_net) + max(0, fee_excess)
            if residual_net_diff != 0:
                order_has_issue = True
                is_penny = abs(residual_net_diff) <= cfg.penny_drift_max_cents
                cat = "PENNY_DRIFT" if is_penny else "NET_AMOUNT_MISMATCH"
                sev = "LOW" if is_penny else "HIGH"
                _add_disc(
                    order_id=oid,
                    category=cat,
                    severity=sev,
                    expected_cents=exp_net,
                    actual_cents=actual_net,
                    variance_cents=actual_net - exp_net,
                    order_date_local=order_date_local,
                    settle_date_local=settle_date_local,
                    detail_zh=(
                        f"订单 {oid} 存在 {format_cents(residual_net_diff, cfg.currency_symbol, signed=True)} 尾差/分币精度漂移"
                        if is_penny
                        else f"订单 {oid} 实收净额不符：预期 {format_cents(exp_net, cfg.currency_symbol)}，实收 {format_cents(actual_net, cfg.currency_symbol)}"
                    ),
                    detail_en=(
                        f"Penny-rounding drift of {format_cents(residual_net_diff, cfg.currency_symbol, signed=True)} on {oid}"
                        if is_penny
                        else f"Net payout mismatch on {oid}: expected {format_cents(exp_net, cfg.currency_symbol)}, actual {format_cents(actual_net, cfg.currency_symbol)}"
                    ),
                    source_sheet="settlements",
                    sanitized_note=str(first_s["note"]),
                )

        # (D) Date / timezone cutoff boundary mismatch
        if order_date_local and settle_date_local and order_date_local != settle_date_local:
            order_has_issue = True
            month_cross = order_date_local[:7] != settle_date_local[:7]
            sev = "MEDIUM" if month_cross else "LOW"
            boundary_zh = "跨月截点" if month_cross else "跨日/时区截点"
            boundary_en = "month-end cutoff" if month_cross else "day/timezone cutoff"
            _add_disc(
                order_id=oid,
                category="CUTOFF_DATE_MISMATCH",
                severity=sev,
                expected_cents=exp_net,
                actual_cents=sum(int(s["net_payout_cents"]) for s in s_rows),
                variance_cents=0,
                order_date_local=order_date_local,
                settle_date_local=settle_date_local,
                detail_zh=f"订单 {oid} 命中{boundary_zh}（下单 UTC+{cfg.report_tz_offset_hours} 日期 {order_date_local} vs 结算日期 {settle_date_local}），请核对账期归属避免重复入账",
                detail_en=f"Order {oid} crosses {boundary_en} (order date {order_date_local} vs settle date {settle_date_local} in UTC+{cfg.report_tz_offset_hours})",
                source_sheet="settlements",
                sanitized_note=str(first_s["note"]),
            )

        if not order_has_issue:
            matched_clean += 1

    # Orphan settlements (order_id absent from Orders CSV)
    for oid in sorted(settlements_by_order.keys()):
        if oid not in orders:
            for s in settlements_by_order[oid]:
                paid = int(s["net_payout_cents"])
                _add_disc(
                    order_id=oid or "(missing)",
                    category="ORPHAN_SETTLEMENT",
                    severity="HIGH",
                    expected_cents=0,
                    actual_cents=paid,
                    variance_cents=paid,
                    order_date_local="",
                    settle_date_local=str(s["settle_date_local"]),
                    detail_zh=f"结算流水 {s['settlement_id']} 对应的订单号 {oid} 在订单表中缺失，孤立入账 {format_cents(paid, cfg.currency_symbol)}",
                    detail_en=f"Orphan settlement {s['settlement_id']} for unknown order {oid} ({format_cents(paid, cfg.currency_symbol)})",
                    source_sheet="settlements",
                    sanitized_note=str(s["note"]),
                )

    result = ReconciliationResult(
        currency_symbol=cfg.currency_symbol,
        currency_code=cfg.currency_code,
        report_tz_offset_hours=cfg.report_tz_offset_hours,
        total_orders=len(orders),
        active_orders=active_orders,
        total_settlement_rows=len(settlement_rows),
        total_refund_rows=len(refund_rows),
        matched_clean_orders=matched_clean,
        expected_gross_cents=expected_gross_total,
        expected_fee_cents=expected_fee_total,
        total_refund_cents=total_refund_cents,
        total_logistics_cents=total_logistics_cents,
        expected_net_cents=expected_net_total,
        actual_settled_net_cents=actual_settled_net_total,
        actual_settled_fee_cents=actual_settled_fee_total,
        net_variance_cents=actual_settled_net_total - expected_net_total,
        pii_masked_count=pii_masked_total,
        formulas_neutralized_count=formulas_total,
        discrepancies=discrepancies,
    )

    digest_payload = {
        "currency_code": result.currency_code,
        "expected_net_cents": result.expected_net_cents,
        "actual_settled_net_cents": result.actual_settled_net_cents,
        "net_variance_cents": result.net_variance_cents,
        "discrepancies": [
            {
                "order_id": d.order_id,
                "category": d.category,
                "severity": d.severity,
                "variance_cents": d.variance_cents,
            }
            for d in result.discrepancies
        ],
    }
    result.audit_sha256 = hashlib.sha256(
        json.dumps(digest_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return result
