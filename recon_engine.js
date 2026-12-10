// ReconPilot Browser Engine (100% client-side, zero-dependency, BigInt exact cents)
// Mirrors reconpilot/{money,sanitizer,engine,reporting}.py 1:1.

export const FORMULA_TRIGGERS = new Set(["=", "+", "-", "@", "\t", "\r"]);

export function parseMoneyToCents(value) {
  if (typeof value === "bigint") return value * 100n;
  if (typeof value === "number") {
    if (!Number.isInteger(value)) {
      throw new Error(`Float monetary values are forbidden: ${value}`);
    }
    return BigInt(value) * 100n;
  }
  if (typeof value !== "string") {
    throw new Error(`Unsupported monetary value: ${String(value)}`);
  }
  const stripped = value
    .trim()
    .replace(/[\s,¥￥$€£]/g, "")
    .replace(/\b(?:CNY|RMB|USD|EUR|HKD)\b/gi, "");
  if (!stripped || !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(stripped)) {
    throw new Error(`Invalid monetary string: ${value}`);
  }
  const neg = stripped.startsWith("-");
  const unsigned = stripped.replace(/^[+-]/, "");
  const parts = unsigned.split(".");
  const majorStr = parts[0] || "0";
  const fracStr = parts[1] || "";
  if (fracStr.length > 2) {
    throw new Error(`Amount exceeds 2 decimal places: ${value}`);
  }
  const cents = BigInt(majorStr) * 100n + BigInt(fracStr.padEnd(2, "0"));
  return neg ? -cents : cents;
}

export function computeFeeCents(grossCents, feeBps) {
  const g = BigInt(grossCents);
  const b = BigInt(feeBps);
  if (g < 0n || b < 0n || b > 10000n) {
    throw new Error("Invalid fee parameters");
  }
  return (g * b + 5000n) / 10000n;
}

export function formatCents(centsInput, currencySymbol = "¥", signed = false) {
  const cents = BigInt(centsInput);
  const sign = cents < 0n ? "-" : signed && cents > 0n ? "+" : "";
  const abs = cents < 0n ? -cents : cents;
  const major = abs / 100n;
  const minor = abs % 100n;
  const majorGrouped = major.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${currencySymbol}${majorGrouped}.${minor.toString().padStart(2, "0")}`;
}

export function isFormulaInjection(value, allowSignedNumber = false) {
  if (!value) return false;
  const text = String(value);
  const trimmedLeft = text.replace(/^ +/, "");
  if (!trimmedLeft) return false;
  if (allowSignedNumber && /^[+-]?\d+(?:\.\d+)?$/.test(trimmedLeft)) {
    return false;
  }
  return FORMULA_TRIGGERS.has(trimmedLeft[0]) || FORMULA_TRIGGERS.has(text[0]);
}

export function neutralizeCsvCell(value, allowSignedNumber = false) {
  const text = value == null ? "" : String(value);
  if (isFormulaInjection(text, allowSignedNumber)) {
    return { text: "'" + text, triggered: true };
  }
  return { text, triggered: false };
}

export function maskPii(text) {
  if (!text) return { text: "", hits: 0 };
  let masked = String(text);
  let hits = 0;

  const replaceCount = (re, fn) => {
    masked = masked.replace(re, (...args) => {
      hits += 1;
      return fn(...args);
    });
  };

  // 18-digit CN Resident ID
  replaceCount(/(?<!\d)(\d{6})(?:19|20)(\d{6})(\d{3}[\dXx])(?!\d)/g, (_, a, _b, c) => `${a}********${c}`);
  // 16-19 digit bank/card
  replaceCount(/(?<!\d)(\d{4})[\s-]?(\d{4})[\s-]?(\d{4})[\s-]?(\d{4,7})(?!\d)/g, (_, _a, _b, _c, d) => `****-****-****-${d.slice(-4)}`);
  // CN mobile
  replaceCount(/(?<!\d)(1[3-9]\d)(\d{4})(\d{4})(?!\d)/g, (_, a, _b, c) => `${a}****${c}`);
  // International phone
  replaceCount(/(\+\d{1,3}[\s-]?)(\d{2,4})[\s-]?(\d{3,4})[\s-]?(\d{4})(?!\d)/g, (_, a, _b, _c, d) => `${a}***-***-${d}`);
  // Email
  replaceCount(/\b([A-Za-z0-9._%+-])([A-Za-z0-9._%+-]*)(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b/g, (_, a, _b, c) => `${a}***${c}`);

  return { text: masked, hits };
}

export function parseCsvText(csvText) {
  const cleaned = String(csvText || "").replace(/^\uFEFF/, "");
  if (!cleaned.trim()) return [];

  const rows = [];
  let row = [];
  let cell = "";
  let inQuotes = false;

  for (let i = 0; i < cleaned.length; i += 1) {
    const ch = cleaned[i];
    if (inQuotes) {
      if (ch === '"') {
        if (cleaned[i + 1] === '"') {
          cell += '"';
          i += 1;
        } else {
          inQuotes = false;
        }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\r") {
      if (cleaned[i + 1] === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else if (ch === "\n") {
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += ch;
    }
  }
  if (cell.length > 0 || row.length > 0) {
    row.push(cell);
    rows.push(row);
  }
  if (rows.length < 2) return [];

  const headers = rows[0].map((h) => h.trim());
  const out = [];
  for (let r = 1; r < rows.length; r += 1) {
    const line = rows[r];
    const obj = {};
    let hasAny = false;
    for (let c = 0; c < headers.length; c += 1) {
      const k = headers[c];
      if (!k) continue;
      const v = (line[c] ?? "").trim();
      if (v) hasAny = true;
      obj[k] = v;
    }
    if (hasAny) out.push(obj);
  }
  return out;
}

function pick(row, keys, fallback = "") {
  for (const k of keys) {
    if (row[k] !== undefined && row[k] !== null && String(row[k]).trim() !== "") {
      return String(row[k]).trim();
    }
  }
  return fallback;
}

function parseBps(raw) {
  const s = (raw || "0").trim();
  if (!s) return 0;
  if (s.endsWith("%")) {
    return Number(parseMoneyToCents(s.slice(0, -1)));
  }
  const n = Number.parseInt(s, 10);
  if (Number.isNaN(n) || n < 0 || n > 10000) {
    throw new Error(`fee_bps out of range: ${raw}`);
  }
  return n;
}

function parseIsoToLocalDate(tsStr, tzOffsetHours) {
  const raw = (tsStr || "").trim();
  if (!raw) return "";
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
  // Normalize space-separated naive timestamp as local tzOffsetHours
  let iso = raw.includes("T") ? raw : raw.replace(" ", "T");
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(iso);
  if (!hasZone) {
    const sign = tzOffsetHours >= 0 ? "+" : "-";
    const hh = String(Math.abs(tzOffsetHours)).padStart(2, "0");
    iso = `${iso}${sign}${hh}:00`;
  }
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return raw.slice(0, 10);
  const shifted = new Date(ms + tzOffsetHours * 3600 * 1000);
  const yyyy = shifted.getUTCFullYear();
  const mm = String(shifted.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(shifted.getUTCDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

export function reconcileCsvTexts(ordersCsv, settlementsCsv, refundsCsv = "", config = {}) {
  const cfg = {
    currencySymbol: config.currencySymbol || "¥",
    currencyCode: config.currencyCode || "CNY",
    reportTzOffsetHours: config.reportTzOffsetHours ?? 8,
    pennyDriftMaxCents: BigInt(config.pennyDriftMaxCents ?? 10),
    feeToleranceCents: BigInt(config.feeToleranceCents ?? 0),
  };

  const orderRows = parseCsvText(ordersCsv);
  const settlementRows = parseCsvText(settlementsCsv);
  const refundRows = parseCsvText(refundsCsv);

  const discrepancies = [];
  let piiMaskedCount = 0;
  let formulasNeutralizedCount = 0;
  let discSeq = 0;

  const addDisc = (item) => {
    discSeq += 1;
    discrepancies.push({
      discrepancy_id: `DISC-${String(discSeq).padStart(4, "0")}`,
      ...item,
    });
  };

  const scanTextFields = (sheet, orderId, row, numericKeys) => {
    const numSet = new Set(numericKeys);
    const notes = [];
    for (const [k, raw] of Object.entries(row)) {
      if (!raw) continue;
      const { text: masked, hits } = maskPii(raw);
      piiMaskedCount += hits;
      if (!numSet.has(k) && isFormulaInjection(raw, false)) {
        formulasNeutralizedCount += 1;
        const { text: safeCell } = neutralizeCsvCell(masked, false);
        notes.push(`${k}=${safeCell}`);
        addDisc({
          order_id: orderId || "(unknown)",
          category: "FORMULA_INJECTION_SANITIZED",
          severity: "HIGH",
          expected_cents: 0n,
          actual_cents: 0n,
          variance_cents: 0n,
          order_date_local: "",
          settle_date_local: "",
          source_sheet: sheet,
          detail_zh: `表格 ${sheet} 字段 ${k} 检测到潜在公式注入，导出时已安全转义前缀单引号`,
          detail_en: `Neutralized spreadsheet formula payload in ${sheet}.${k} with safe leading apostrophe`,
          sanitized_note: safeCell,
        });
      } else if (["note", "memo", "customer_contact", "备注", "客户联系"].includes(k) && masked) {
        notes.push(masked);
      }
    }
    return notes.join(" | ");
  };

  // 1. Orders
  const orders = new Map();
  const orderNumKeys = ["gross_amount", "expected_fee_bps", "amount", "订单金额", "费率bps"];
  let activeOrders = 0;

  for (const row of orderRows) {
    const oid = pick(row, ["order_id", "invoice_id", "订单号", "发票号"]);
    if (!oid) continue;
    const note = scanTextFields("orders", oid, row, orderNumKeys);
    const status = pick(row, ["status", "状态"], "paid").toLowerCase();
    const grossCents = parseMoneyToCents(pick(row, ["gross_amount", "amount", "订单金额", "发票金额"], "0"));
    const feeBps = parseBps(pick(row, ["expected_fee_bps", "fee_bps", "费率bps"], "0"));
    const expectedFeeCents = computeFeeCents(grossCents, feeBps);
    const orderDateLocal = parseIsoToLocalDate(
      pick(row, ["order_time", "invoice_date", "下单时间", "开票日期"]),
      cfg.reportTzOffsetHours
    );
    orders.set(oid, {
      order_id: oid,
      status,
      gross_cents: grossCents,
      fee_bps: feeBps,
      expected_fee_cents: expectedFeeCents,
      order_date_local: orderDateLocal,
      note,
    });
    if (status !== "cancelled" && status !== "void") {
      activeOrders += 1;
    }
  }

  // 2. Refunds / Logistics
  const refundsByOrder = new Map();
  const refundNumKeys = ["refund_amount", "logistics_fee", "deduction_amount", "退款金额", "物流扣费"];
  for (const row of refundRows) {
    const oid = pick(row, ["order_id", "invoice_id", "订单号", "发票号"]);
    const note = scanTextFields("refunds", oid, row, refundNumKeys);
    const refCents = parseMoneyToCents(pick(row, ["refund_amount", "退款金额"], "0"));
    const logCents = parseMoneyToCents(pick(row, ["logistics_fee", "deduction_amount", "物流扣费"], "0"));
    if (!orders.has(oid)) {
      const totalDed = refCents + logCents;
      addDisc({
        order_id: oid || "(missing)",
        category: "ORPHAN_REFUND",
        severity: "MEDIUM",
        expected_cents: 0n,
        actual_cents: -totalDed,
        variance_cents: -totalDed,
        order_date_local: "",
        settle_date_local: "",
        source_sheet: "refunds",
        detail_zh: `退款/物流表出现订单表不存在的单号 ${oid}，扣减合计 ${formatCents(totalDed, cfg.currencySymbol)}`,
        detail_en: `Refund/logistics row references missing order ${oid} totaling ${formatCents(totalDed, cfg.currencySymbol)}`,
        sanitized_note: note,
      });
      continue;
    }
    const prev = refundsByOrder.get(oid) || { refund_cents: 0n, logistics_cents: 0n };
    prev.refund_cents += refCents;
    prev.logistics_cents += logCents;
    refundsByOrder.set(oid, prev);
  }

  // 3. Settlements
  const settlementsByOrder = new Map();
  const settleNumKeys = ["settled_gross", "gateway_fee", "net_payout", "结算总额", "通道手续费", "实收金额"];
  let actualSettledNetTotal = 0n;
  let actualSettledFeeTotal = 0n;

  for (const row of settlementRows) {
    const oid = pick(row, ["order_id", "invoice_id", "订单号", "发票号"]);
    const sid = pick(row, ["settlement_id", "payout_id", "回单号", "流水号"]);
    const note = scanTextFields("settlements", oid, row, settleNumKeys);
    const settledGross = parseMoneyToCents(pick(row, ["settled_gross", "结算总额"], "0"));
    const gatewayFee = parseMoneyToCents(pick(row, ["gateway_fee", "通道手续费"], "0"));
    const netPayout = parseMoneyToCents(pick(row, ["net_payout", "实收金额"], "0"));
    const settleDateLocal = parseIsoToLocalDate(
      pick(row, ["settle_time", "payout_date", "结算时间", "到账日期"]),
      cfg.reportTzOffsetHours
    );
    actualSettledNetTotal += netPayout;
    actualSettledFeeTotal += gatewayFee;
    const list = settlementsByOrder.get(oid) || [];
    list.push({
      settlement_id: sid,
      order_id: oid,
      settled_gross_cents: settledGross,
      gateway_fee_cents: gatewayFee,
      net_payout_cents: netPayout,
      settle_date_local: settleDateLocal,
      note,
    });
    settlementsByOrder.set(oid, list);
  }

  // 4. Reconcile
  let expectedGrossTotal = 0n;
  let expectedFeeTotal = 0n;
  let totalRefundCents = 0n;
  let totalLogisticsCents = 0n;
  let expectedNetTotal = 0n;
  let matchedClean = 0;

  const sortedOrderIds = Array.from(orders.keys()).sort();
  for (const oid of sortedOrderIds) {
    const o = orders.get(oid);
    if (o.status === "cancelled" || o.status === "void") {
      if (settlementsByOrder.has(oid)) {
        const sList = settlementsByOrder.get(oid);
        const paidSum = sList.reduce((acc, s) => acc + s.net_payout_cents, 0n);
        addDisc({
          order_id: oid,
          category: "ORPHAN_SETTLEMENT",
          severity: "HIGH",
          expected_cents: 0n,
          actual_cents: paidSum,
          variance_cents: paidSum,
          order_date_local: o.order_date_local,
          settle_date_local: sList[0].settle_date_local,
          source_sheet: "settlements",
          detail_zh: `已取消订单 ${oid} 仍产生结算入账 ${formatCents(paidSum, cfg.currencySymbol)}`,
          detail_en: `Cancelled order ${oid} still received settlement payout ${formatCents(paidSum, cfg.currencySymbol)}`,
          sanitized_note: "",
        });
      }
      continue;
    }

    const refInfo = refundsByOrder.get(oid) || { refund_cents: 0n, logistics_cents: 0n };
    const expNet = o.gross_cents - o.expected_fee_cents - refInfo.refund_cents - refInfo.logistics_cents;
    expectedGrossTotal += o.gross_cents;
    expectedFeeTotal += o.expected_fee_cents;
    totalRefundCents += refInfo.refund_cents;
    totalLogisticsCents += refInfo.logistics_cents;
    expectedNetTotal += expNet;

    const sRows = settlementsByOrder.get(oid) || [];
    if (sRows.length === 0) {
      addDisc({
        order_id: oid,
        category: "UNMATCHED_ORDER",
        severity: "HIGH",
        expected_cents: expNet,
        actual_cents: 0n,
        variance_cents: -expNet,
        order_date_local: o.order_date_local,
        settle_date_local: "",
        source_sheet: "orders",
        detail_zh: `订单 ${oid} 缺失支付/回单结算记录，漏收预期净额 ${formatCents(expNet, cfg.currencySymbol)}`,
        detail_en: `Order ${oid} missing settlement payout; expected net ${formatCents(expNet, cfg.currencySymbol)}`,
        sanitized_note: o.note,
      });
      continue;
    }

    let orderHasIssue = false;
    const firstS = sRows[0];
    const settleDateLocal = firstS.settle_date_local;

    if (sRows.length > 1) {
      orderHasIssue = true;
      const totalPaid = sRows.reduce((acc, s) => acc + s.net_payout_cents, 0n);
      const dupExcess = totalPaid - expNet;
      const sids = sRows.map((s, idx) => s.settlement_id || `row#${idx + 1}`).join(", ");
      addDisc({
        order_id: oid,
        category: "DUPLICATE_SETTLEMENT",
        severity: "CRITICAL",
        expected_cents: expNet,
        actual_cents: totalPaid,
        variance_cents: dupExcess,
        order_date_local: o.order_date_local,
        settle_date_local: settleDateLocal,
        source_sheet: "settlements",
        detail_zh: `订单 ${oid} 出现 ${sRows.length} 笔重复结算（${sids}），实收合计 ${formatCents(totalPaid, cfg.currencySymbol)}，偏差 ${formatCents(dupExcess, cfg.currencySymbol, true)}`,
        detail_en: `Order ${oid} settled ${sRows.length} times (${sids}); paid ${formatCents(totalPaid, cfg.currencySymbol)} vs expected ${formatCents(expNet, cfg.currencySymbol)}`,
        sanitized_note: firstS.note,
      });
    } else {
      const actualFee = firstS.gateway_fee_cents;
      const actualNet = firstS.net_payout_cents;
      const feeExcess = actualFee - o.expected_fee_cents;

      if (feeExcess > cfg.feeToleranceCents) {
        orderHasIssue = true;
        const sev = feeExcess >= 100n ? "HIGH" : "MEDIUM";
        addDisc({
          order_id: oid,
          category: "FEE_OVERCHARGE",
          severity: sev,
          expected_cents: o.expected_fee_cents,
          actual_cents: actualFee,
          variance_cents: -feeExcess,
          order_date_local: o.order_date_local,
          settle_date_local: settleDateLocal,
          source_sheet: "settlements",
          detail_zh: `订单 ${oid} 通道手续费多扣：合同应扣 ${formatCents(o.expected_fee_cents, cfg.currencySymbol)}（${o.fee_bps} bps），实扣 ${formatCents(actualFee, cfg.currencySymbol)}，多扣 ${formatCents(feeExcess, cfg.currencySymbol)}`,
          detail_en: `Gateway fee overcharge on ${oid}: expected ${formatCents(o.expected_fee_cents, cfg.currencySymbol)} (${o.fee_bps} bps), charged ${formatCents(actualFee, cfg.currencySymbol)}`,
          sanitized_note: firstS.note,
        });
      }

      const posFeeExcess = feeExcess > 0n ? feeExcess : 0n;
      const residualDiff = actualNet - expNet + posFeeExcess;
      if (residualDiff !== 0n) {
        orderHasIssue = true;
        const absRes = residualDiff < 0n ? -residualDiff : residualDiff;
        const isPenny = absRes <= cfg.pennyDriftMaxCents;
        addDisc({
          order_id: oid,
          category: isPenny ? "PENNY_DRIFT" : "NET_AMOUNT_MISMATCH",
          severity: isPenny ? "LOW" : "HIGH",
          expected_cents: expNet,
          actual_cents: actualNet,
          variance_cents: actualNet - expNet,
          order_date_local: o.order_date_local,
          settle_date_local: settleDateLocal,
          source_sheet: "settlements",
          detail_zh: isPenny
            ? `订单 ${oid} 存在 ${formatCents(residualDiff, cfg.currencySymbol, true)} 尾差/分币精度漂移`
            : `订单 ${oid} 实收净额不符：预期 ${formatCents(expNet, cfg.currencySymbol)}，实收 ${formatCents(actualNet, cfg.currencySymbol)}`,
          detail_en: isPenny
            ? `Penny-rounding drift of ${formatCents(residualDiff, cfg.currencySymbol, true)} on ${oid}`
            : `Net payout mismatch on ${oid}: expected ${formatCents(expNet, cfg.currencySymbol)}, actual ${formatCents(actualNet, cfg.currencySymbol)}`,
          sanitized_note: firstS.note,
        });
      }
    }

    if (o.order_date_local && settleDateLocal && o.order_date_local !== settleDateLocal) {
      orderHasIssue = true;
      const monthCross = o.order_date_local.slice(0, 7) !== settleDateLocal.slice(0, 7);
      const sev = monthCross ? "MEDIUM" : "LOW";
      const totalPaid = sRows.reduce((acc, s) => acc + s.net_payout_cents, 0n);
      addDisc({
        order_id: oid,
        category: "CUTOFF_DATE_MISMATCH",
        severity: sev,
        expected_cents: expNet,
        actual_cents: totalPaid,
        variance_cents: 0n,
        order_date_local: o.order_date_local,
        settle_date_local: settleDateLocal,
        source_sheet: "settlements",
        detail_zh: `订单 ${oid} 命中${monthCross ? "跨月截点" : "跨日/时区截点"}（下单 UTC+${cfg.reportTzOffsetHours} 日期 ${o.order_date_local} vs 结算日期 ${settleDateLocal}），请核对账期归属避免重复入账`,
        detail_en: `Order ${oid} crosses ${monthCross ? "month-end cutoff" : "day/timezone cutoff"} (order date ${o.order_date_local} vs settle date ${settleDateLocal} in UTC+${cfg.reportTzOffsetHours})`,
        sanitized_note: firstS.note,
      });
    }

    if (!orderHasIssue) matchedClean += 1;
  }

  for (const oid of Array.from(settlementsByOrder.keys()).sort()) {
    if (!orders.has(oid)) {
      for (const s of settlementsByOrder.get(oid)) {
        addDisc({
          order_id: oid || "(missing)",
          category: "ORPHAN_SETTLEMENT",
          severity: "HIGH",
          expected_cents: 0n,
          actual_cents: s.net_payout_cents,
          variance_cents: s.net_payout_cents,
          order_date_local: "",
          settle_date_local: s.settle_date_local,
          source_sheet: "settlements",
          detail_zh: `结算流水 ${s.settlement_id} 对应的订单号 ${oid} 在订单表中缺失，孤立入账 ${formatCents(s.net_payout_cents, cfg.currencySymbol)}`,
          detail_en: `Orphan settlement ${s.settlement_id} for unknown order ${oid} (${formatCents(s.net_payout_cents, cfg.currencySymbol)})`,
          sanitized_note: s.note,
        });
      }
    }
  }

  return {
    currencySymbol: cfg.currencySymbol,
    currencyCode: cfg.currencyCode,
    reportTzOffsetHours: cfg.reportTzOffsetHours,
    totalOrders: orders.size,
    activeOrders,
    totalSettlementRows: settlementRows.length,
    totalRefundRows: refundRows.length,
    matchedCleanOrders: matchedClean,
    expectedGrossCents: expectedGrossTotal,
    expectedFeeCents: expectedFeeTotal,
    totalRefundCents,
    totalLogisticsCents,
    expectedNetCents: expectedNetTotal,
    actualSettledNetCents: actualSettledNetTotal,
    actualSettledFeeCents: actualSettledFeeTotal,
    netVarianceCents: actualSettledNetTotal - expectedNetTotal,
    piiMaskedCount,
    formulasNeutralizedCount,
    discrepancies,
  };
}

function escapeCsvCell(text) {
  const s = String(text ?? "");
  if (/[",\r\n]/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

export function renderDiscrepancyCsv(result) {
  const sym = result.currencySymbol;
  const header = [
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
  ];
  const lines = [header.join(",")];
  for (const d of result.discrepancies) {
    const row = [
      neutralizeCsvCell(d.discrepancy_id).text,
      neutralizeCsvCell(d.order_id).text,
      neutralizeCsvCell(d.category).text,
      neutralizeCsvCell(d.severity).text,
      formatCents(d.expected_cents, sym),
      formatCents(d.actual_cents, sym),
      formatCents(d.variance_cents, sym, true),
      neutralizeCsvCell(d.order_date_local).text,
      neutralizeCsvCell(d.settle_date_local).text,
      neutralizeCsvCell(d.source_sheet).text,
      neutralizeCsvCell(d.detail_zh).text,
      neutralizeCsvCell(d.detail_en).text,
      neutralizeCsvCell(d.sanitized_note).text,
    ];
    lines.push(row.map(escapeCsvCell).join(","));
  }
  return lines.join("\n") + "\n";
}

export function renderMarkdownReport(result) {
  const sym = result.currencySymbol;
  const lines = [
    "# ReconPilot Multi-Sheet Reconciliation Audit Report",
    "",
    `- **Currency / Timezone**: \`${result.currencyCode}\` (\`${sym}\`) | \`UTC+${result.reportTzOffsetHours}\``,
    `- **Orders Audited**: \`${result.activeOrders}\` active (\`${result.matchedCleanOrders}\` clean) | \`${result.totalSettlementRows}\` settlements | \`${result.totalRefundRows}\` refunds`,
    `- **Expected Net**: \`${formatCents(result.expectedNetCents, sym)}\` | **Settled Net**: \`${formatCents(result.actualSettledNetCents, sym)}\` | **Variance**: \`${formatCents(result.netVarianceCents, sym, true)}\``,
    `- **Privacy & Formula Hygiene**: \`${result.piiMaskedCount}\` PII tokens masked | \`${result.formulasNeutralizedCount}\` formulas neutralized`,
    "",
    "| ID | Order ID | Category | Severity | Variance | Dates | Detail |",
    "| :--- | :--- | :--- | :---: | ---: | :--- | :--- |",
  ];
  for (const d of result.discrepancies) {
    lines.push(
      `| \`${d.discrepancy_id}\` | \`${d.order_id}\` | \`${d.category}\` | **${d.severity}** | \`${formatCents(d.variance_cents, sym, true)}\` | \`${d.order_date_local || "-"} / ${d.settle_date_local || "-"}\` | ${d.detail_zh} |`
    );
  }
  return lines.join("\n") + "\n";
}
