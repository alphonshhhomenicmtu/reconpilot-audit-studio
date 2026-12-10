import {
  formatCents,
  parseCsvText,
  reconcileCsvTexts,
  renderDiscrepancyCsv,
  renderMarkdownReport,
} from "./recon_engine.js";
import { PRESETS } from "./presets.js";

const I18N = {
  zh: {
    brandSub: "多表精确分币对账与异常审计引擎",
    privacyBadge: "100% 本地浏览器运行 · 零数据上传",
    langToggle: "English",
    heroTitle: "订单表 vs 支付结算表 vs 退款物流表：秒级精准核对每一分钱",
    heroDesc:
      "采用纯整数分币（BigInt）计算杜绝浮点误差。点击下方 3 套真实业务场景立即试算，或直接拖入您的脱敏 CSV 文件，在本地自动捕获漏单、多扣手续费、分币尾差、重复结算、跨月时区截点与公式注入，并一键导出脱敏差异表。",
    presetHeading: "1. 选择真实业务场景或拖入本地 CSV",
    headerHint: "支持中英文表头与 UTF-8 BOM",
    slotOrders: "① 订单 / 发票主表 (CSV)",
    slotSettlements: "② 支付通道 / 银行回单表 (CSV)",
    slotRefunds: "③ 退款 / 物流扣费表 (可选 CSV)",
    currencyLabel: "币种",
    tzLabel: "对账时区",
    btnRun: "立即执行对账审计",
    btnDlCsv: "下载防注入差异 CSV",
    btnDlMd: "导出审计报告 (.md)",
    kpiExpected: "预期应收净额",
    kpiSettled: "实际结算入账",
    kpiVariance: "净差异额",
    kpiClean: "完全匹配 / 有效单",
    kpiAnomalies: "捕获异常数",
    kpiSecurity: "脱敏 PII / 拦截公式",
    tableHeading: "2. 异常差异明细台账（点击筛选级别或类型）",
    filterAll: "全部",
    catAll: "全部异常类型",
    colId: "编号",
    colOrder: "单号 / 发票号",
    colSeverity: "严重级",
    colCategory: "异常类型",
    colVariance: "资金差异",
    colDates: "下单 / 结算日",
    colDetail: "核查说明（已自动脱敏）",
    emptyRows: "当前筛选条件下无异常记录",
    footerLeft: "ReconPilot v1.0 · 纯整数分币引擎 · 全部计算均在浏览器本地完成",
    footerRight: "同步提供零依赖 Python CLI 离线源码与单元测试定制交付（24-48h）",
  },
  en: {
    brandSub: "Exact Integer-Cent Multi-Sheet Reconciliation Studio",
    privacyBadge: "100% Browser-Local Privacy · Zero Uploads",
    langToggle: "中文",
    heroTitle: "Orders vs Gateway Settlements vs Refunds: Audit Every Cent Locally",
    heroDesc:
      "Powered by exact BigInt cent arithmetic with zero floating-point drift. Click any of the 3 realistic business presets below or drag-and-drop your anonymized CSV files locally to catch unmatched orders, fee overcharges, penny drift, duplicate payouts, cutoff mismatches, and CSV formula injection.",
    presetHeading: "1. Load a Realistic Preset or Drop Local CSV Files",
    headerHint: "Supports CN/EN headers & UTF-8 BOM",
    slotOrders: "1) Orders / Invoices (CSV)",
    slotSettlements: "2) Gateway / Bank Settlements (CSV)",
    slotRefunds: "3) Refunds / Logistics (Optional CSV)",
    currencyLabel: "Currency",
    tzLabel: "Timezone",
    btnRun: "Run Reconciliation Audit",
    btnDlCsv: "Download Safe Discrepancy CSV",
    btnDlMd: "Export Audit Report (.md)",
    kpiExpected: "Expected Net Payout",
    kpiSettled: "Actual Settled Net",
    kpiVariance: "Net Variance",
    kpiClean: "Clean / Active Orders",
    kpiAnomalies: "Anomalies Caught",
    kpiSecurity: "PII Masked / Formulas Neutralized",
    tableHeading: "2. Discrepancy Ledger (Filter by Severity or Type)",
    filterAll: "All",
    catAll: "All Categories",
    colId: "ID",
    colOrder: "Order / Invoice",
    colSeverity: "Severity",
    colCategory: "Category",
    colVariance: "Variance",
    colDates: "Order / Settle Date",
    colDetail: "Audit Detail (PII Masked)",
    emptyRows: "No discrepancies match the current filter.",
    footerLeft: "ReconPilot v1.0 · Exact Integer-Cent Engine · Runs 100% Client-Side",
    footerRight: "Matching zero-dependency Python CLI source & unit test customization available (24-48h)",
  },
};

const state = {
  lang: "zh",
  activePreset: "cross_border",
  severityFilter: "ALL",
  categoryFilter: "ALL",
  lastResult: null,
};

const elOrders = document.getElementById("csv-orders");
const elSettlements = document.getElementById("csv-settlements");
const elRefunds = document.getElementById("csv-refunds");
const elCurrency = document.getElementById("sel-currency");
const elTz = document.getElementById("sel-tz");
const elError = document.getElementById("error-banner");
const elTbody = document.getElementById("discrepancy-tbody");
const elCatSelect = document.getElementById("sel-category");

function applyLanguage() {
  const dict = I18N[state.lang];
  document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  document.getElementById("btn-lang").textContent = dict.langToggle;
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    const key = node.getAttribute("data-i18n");
    if (dict[key]) node.textContent = dict[key];
  });
  for (const [id, preset] of Object.entries(PRESETS)) {
    const tNode = document.querySelector(`[data-preset-title="${id}"]`);
    const dNode = document.querySelector(`[data-preset-desc="${id}"]`);
    if (tNode) tNode.textContent = state.lang === "zh" ? preset.title_zh : preset.title_en;
    if (dNode) dNode.textContent = state.lang === "zh" ? preset.subtitle_zh : preset.subtitle_en;
  }
  renderTable();
}

function updateRowCounters() {
  const unit = state.lang === "zh" ? "行" : "rows";
  document.getElementById("meta-orders").textContent = `${parseCsvText(elOrders.value).length} ${unit}`;
  document.getElementById("meta-settlements").textContent = `${parseCsvText(elSettlements.value).length} ${unit}`;
  document.getElementById("meta-refunds").textContent = `${parseCsvText(elRefunds.value).length} ${unit}`;
}

function loadPreset(presetId) {
  const preset = PRESETS[presetId];
  if (!preset) return;
  state.activePreset = presetId;
  elOrders.value = preset.orders_csv;
  elSettlements.value = preset.settlements_csv;
  elRefunds.value = preset.refunds_csv;
  elCurrency.value = `${preset.config.currencyCode}:${preset.config.currencySymbol}`;
  elTz.value = String(preset.config.reportTzOffsetHours);

  document.querySelectorAll(".btn-preset").forEach((btn) => {
    btn.classList.toggle("active", btn.getAttribute("data-preset") === presetId);
  });
  runAudit();
}

function runAudit() {
  elError.classList.remove("visible");
  elError.textContent = "";
  updateRowCounters();

  try {
    const [currencyCode, currencySymbol] = elCurrency.value.split(":");
    const reportTzOffsetHours = Number.parseInt(elTz.value, 10) || 8;
    const res = reconcileCsvTexts(elOrders.value, elSettlements.value, elRefunds.value, {
      currencyCode,
      currencySymbol,
      reportTzOffsetHours,
    });
    state.lastResult = res;
    renderKpis(res);
    renderTable();
  } catch (err) {
    elError.textContent = `Parse / Audit Error: ${err instanceof Error ? err.message : String(err)}`;
    elError.classList.add("visible");
  }
}

function renderKpis(res) {
  const sym = res.currencySymbol;
  document.getElementById("kpi-expected").textContent = formatCents(res.expectedNetCents, sym);
  document.getElementById("kpi-settled").textContent = formatCents(res.actualSettledNetCents, sym);

  const elVar = document.getElementById("kpi-variance");
  elVar.textContent = formatCents(res.netVarianceCents, sym, true);
  elVar.className = "kpi-val " + (res.netVarianceCents < 0n ? "neg" : res.netVarianceCents > 0n ? "warn" : "pos");

  document.getElementById("kpi-clean").textContent = `${res.matchedCleanOrders} / ${res.activeOrders}`;
  document.getElementById("kpi-anomalies").textContent = String(res.discrepancies.length);
  document.getElementById("kpi-security").textContent = `${res.piiMaskedCount} / ${res.formulasNeutralizedCount}`;
}

function renderTable() {
  const res = state.lastResult;
  if (!res) return;
  const sym = res.currencySymbol;
  const filtered = res.discrepancies.filter((d) => {
    if (state.severityFilter !== "ALL" && d.severity !== state.severityFilter) return false;
    if (state.categoryFilter !== "ALL" && d.category !== state.categoryFilter) return false;
    return true;
  });

  document.getElementById("table-count-meta").textContent =
    state.lang === "zh"
      ? `显示 ${filtered.length} / 共 ${res.discrepancies.length} 条`
      : `Showing ${filtered.length} / ${res.discrepancies.length} items`;

  elTbody.innerHTML = "";
  if (filtered.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 7;
    td.textContent = I18N[state.lang].emptyRows;
    td.style.color = "var(--muted)";
    tr.appendChild(td);
    elTbody.appendChild(tr);
    return;
  }

  for (const d of filtered) {
    const tr = document.createElement("tr");
    const varClass = d.variance_cents < 0n ? "var-neg" : d.variance_cents > 0n ? "var-pos" : "var-zero";
    const cells = [
      { text: d.discrepancy_id, cls: "mono" },
      { text: d.order_id, cls: "mono" },
      { htmlBadge: d.severity, badgeCls: `sev-badge sev-${d.severity}` },
      { htmlBadge: d.category, badgeCls: "cat-tag" },
      { text: formatCents(d.variance_cents, sym, true), cls: `mono ${varClass}` },
      { text: `${d.order_date_local || "-"} / ${d.settle_date_local || "-"}`, cls: "mono" },
      { text: state.lang === "zh" ? d.detail_zh : d.detail_en, cls: "" },
    ];
    for (const c of cells) {
      const td = document.createElement("td");
      if (c.htmlBadge !== undefined) {
        const span = document.createElement("span");
        span.className = c.badgeCls;
        span.textContent = c.htmlBadge;
        td.appendChild(span);
      } else {
        if (c.cls) td.className = c.cls;
        td.textContent = c.text;
      }
      tr.appendChild(td);
    }
    elTbody.appendChild(tr);
  }
}

function downloadBlob(filename, content, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function wireDropzone(slotName, textareaEl, fileInputEl) {
  const zone = document.querySelector(`.dropzone[data-slot="${slotName}"]`);
  const loadFile = (file) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      textareaEl.value = String(reader.result || "");
      runAudit();
    };
    reader.readAsText(file, "utf-8");
  };

  fileInputEl.addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    loadFile(file);
  });

  zone.addEventListener("dragover", (e) => {
    e.preventDefault();
    zone.classList.add("dragover");
  });
  zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    zone.classList.remove("dragover");
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    loadFile(file);
  });
}

// Event wiring
document.querySelectorAll(".btn-preset").forEach((btn) => {
  btn.addEventListener("click", () => loadPreset(btn.getAttribute("data-preset")));
});

document.getElementById("btn-lang").addEventListener("click", () => {
  state.lang = state.lang === "zh" ? "en" : "zh";
  applyLanguage();
});

document.getElementById("btn-run").addEventListener("click", runAudit);
elCurrency.addEventListener("change", runAudit);
elTz.addEventListener("change", runAudit);

document.querySelectorAll("#severity-filters .chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    state.severityFilter = chip.getAttribute("data-sev");
    document.querySelectorAll("#severity-filters .chip").forEach((c) => c.classList.toggle("active", c === chip));
    renderTable();
  });
});

elCatSelect.addEventListener("change", () => {
  state.categoryFilter = elCatSelect.value;
  renderTable();
});

document.getElementById("btn-dl-csv").addEventListener("click", () => {
  if (!state.lastResult) return;
  downloadBlob(`reconpilot_${state.activePreset}_discrepancies.csv`, renderDiscrepancyCsv(state.lastResult), "text/csv;charset=utf-8");
});

document.getElementById("btn-dl-md").addEventListener("click", () => {
  if (!state.lastResult) return;
  downloadBlob(`reconpilot_${state.activePreset}_report.md`, renderMarkdownReport(state.lastResult), "text/markdown;charset=utf-8");
});

wireDropzone("orders", elOrders, document.getElementById("file-orders"));
wireDropzone("settlements", elSettlements, document.getElementById("file-settlements"));
wireDropzone("refunds", elRefunds, document.getElementById("file-refunds"));

// Boot
applyLanguage();
loadPreset("cross_border");
