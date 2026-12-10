#!/usr/bin/env node
/**
 * Real Headless Chrome CDP Verification for ReconPilot Browser Studio (zero npm deps).
 * Verifies desktop (1440x900) and mobile (390x844):
 *  - 0px horizontal overflow
 *  - 0 console errors, 0 uncaught page exceptions, 0 HTTP >= 400 responses
 *  - All 3 interactive presets, severity filter, CN/EN language toggle, custom CSV audit
 */

import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const WEB_DIR = path.resolve(__dirname, "..", "web");
const CHROME_BIN = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
};

function startStaticServer() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const urlPath = (req.url || "/").split("?")[0];
      const rel = urlPath === "/" ? "index.html" : urlPath.replace(/^\/+/, "");
      const filePath = path.resolve(WEB_DIR, rel);
      if (!filePath.startsWith(WEB_DIR) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        res.writeHead(404, { "Content-Type": "text/plain" });
        res.end("Not Found");
        return;
      }
      const ext = path.extname(filePath);
      res.writeHead(200, { "Content-Type": MIME[ext] || "application/octet-stream" });
      fs.createReadStream(filePath).pipe(res);
    });
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      resolve({ server, baseUrl: `http://127.0.0.1:${port}` });
    });
  });
}

async function launchChrome(userDataDir) {
  const proc = spawn(
    CHROME_BIN,
    [
      "--headless=new",
      "--disable-gpu",
      "--no-first-run",
      "--no-default-browser-check",
      "--remote-debugging-port=0",
      `--user-data-dir=${userDataDir}`,
      "about:blank",
    ],
    { stdio: ["ignore", "pipe", "pipe"] }
  );

  const wsUrl = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Timed out waiting for Chrome DevTools WS URL")), 15000);
    let stderrBuf = "";
    proc.stderr.on("data", (chunk) => {
      stderrBuf += chunk.toString();
      const m = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (m) {
        clearTimeout(timer);
        resolve(m[1]);
      }
    });
    proc.on("exit", (code) => {
      clearTimeout(timer);
      reject(new Error(`Chrome exited prematurely (${code}): ${stderrBuf}`));
    });
  });

  const port = new URL(wsUrl).port;
  const targets = await fetch(`http://127.0.0.1:${port}/json/list`).then((r) => r.json());
  const pageTarget = targets.find((t) => t.type === "page");
  if (!pageTarget) throw new Error("No page target found in headless Chrome");
  return { proc, pageWsUrl: pageTarget.webSocketDebuggerUrl };
}

class CdpClient {
  constructor(wsUrl) {
    this.ws = new WebSocket(wsUrl);
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Map();
  }

  async connect() {
    await new Promise((resolve, reject) => {
      this.ws.addEventListener("open", resolve, { once: true });
      this.ws.addEventListener("error", reject, { once: true });
    });
    this.ws.addEventListener("message", (evt) => {
      const msg = JSON.parse(evt.data.toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message));
        else resolve(msg.result);
      } else if (msg.method && this.listeners.has(msg.method)) {
        for (const fn of this.listeners.get(msg.method)) fn(msg.params);
      }
    });
  }

  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evalJs(expression) {
    const res = await this.send("Runtime.evaluate", {
      expression,
      returnByValue: true,
      awaitPromise: true,
    });
    if (res.exceptionDetails) {
      throw new Error(`JS eval exception: ${JSON.stringify(res.exceptionDetails)}`);
    }
    return res.result.value;
  }

  close() {
    this.ws.close();
  }
}

async function runViewportAudit(cdp, baseUrl, width, height) {
  const consoleErrors = [];
  const pageExceptions = [];
  const failedResponses = [];

  cdp.on("Runtime.consoleAPICalled", (p) => {
    if (p.type === "error") consoleErrors.push(p.args.map((a) => a.value ?? a.description).join(" "));
  });
  cdp.on("Runtime.exceptionThrown", (p) => {
    pageExceptions.push(p.exceptionDetails.text || JSON.stringify(p.exceptionDetails));
  });
  cdp.on("Network.responseReceived", (p) => {
    if (p.response.status >= 400) {
      failedResponses.push({ url: p.response.url, status: p.response.status });
    }
  });

  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: width < 600,
  });

  const loadPromise = new Promise((resolve) => {
    const handler = () => resolve();
    cdp.on("Page.loadEventFired", handler);
  });
  await cdp.send("Page.navigate", { url: `${baseUrl}/` });
  await loadPromise;
  await new Promise((r) => setTimeout(r, 250));

  const initial = await cdp.evalJs(`(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
    overflowPx: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
    kpiExpected: document.getElementById('kpi-expected').textContent,
    kpiAnomalies: Number(document.getElementById('kpi-anomalies').textContent),
    kpiSecurity: document.getElementById('kpi-security').textContent,
    rowCount: document.querySelectorAll('#discrepancy-tbody tr').length,
    errorVisible: document.getElementById('error-banner').classList.contains('visible')
  }))()`);

  // Exercise Preset 2 (domestic_pos), Preset 3 (enterprise_invoice), Severity filter, Language toggle
  const interactions = await cdp.evalJs(`(() => {
    const out = {};
    document.querySelector('[data-preset="domestic_pos"]').click();
    out.domestic_anomalies = Number(document.getElementById('kpi-anomalies').textContent);
    out.domestic_expected = document.getElementById('kpi-expected').textContent;

    document.querySelector('[data-preset="enterprise_invoice"]').click();
    out.invoice_anomalies = Number(document.getElementById('kpi-anomalies').textContent);
    out.invoice_expected = document.getElementById('kpi-expected').textContent;

    document.querySelector('#severity-filters [data-sev="CRITICAL"]').click();
    out.critical_rows = document.querySelectorAll('#discrepancy-tbody tr').length;
    document.querySelector('#severity-filters [data-sev="ALL"]').click();

    document.getElementById('btn-lang').click();
    out.en_hero = document.querySelector('.hero h1').textContent;
    out.en_overflow = Math.max(0, document.documentElement.scrollWidth - window.innerWidth);
    document.getElementById('btn-lang').click();

    // Custom CSV smoke audit (browser-local)
    document.getElementById('csv-orders').value = 'order_id,order_time,gross_amount,expected_fee_bps,status,note\\nCUSTOM-1,2026-12-09T10:00:00+08:00,100.00,100,paid,13800138000';
    document.getElementById('csv-settlements').value = 'settlement_id,order_id,settle_time,settled_gross,gateway_fee,net_payout\\nS-C1,CUSTOM-1,2026-12-09T10:05:00+08:00,100.00,2.50,97.50';
    document.getElementById('csv-refunds').value = '';
    document.getElementById('btn-run').click();
    out.custom_anomalies = Number(document.getElementById('kpi-anomalies').textContent);
    out.custom_security = document.getElementById('kpi-security').textContent;
    out.post_overflow = Math.max(0, document.documentElement.scrollWidth - window.innerWidth);
    return out;
  })()`);

  return {
    viewport: `${width}x${height}`,
    initial,
    interactions,
    consoleErrors,
    pageExceptions,
    failedResponses,
  };
}

async function main() {
  const { server, baseUrl } = await startStaticServer();
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "reconpilot_cdp_"));
  let chromeProc = null;

  try {
    const { proc, pageWsUrl } = await launchChrome(userDataDir);
    chromeProc = proc;
    const cdp = new CdpClient(pageWsUrl);
    await cdp.connect();
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Network.enable");

    const desktop = await runViewportAudit(cdp, baseUrl, 1440, 900);
    const mobile = await runViewportAudit(cdp, baseUrl, 390, 844);
    cdp.close();

    const summary = { desktop, mobile };
    console.log(JSON.stringify(summary, null, 2));

    for (const r of [desktop, mobile]) {
      if (r.initial.overflowPx !== 0 || r.interactions.en_overflow !== 0 || r.interactions.post_overflow !== 0) {
        throw new Error(`Horizontal overflow detected at ${r.viewport}`);
      }
      if (r.consoleErrors.length || r.pageExceptions.length || r.failedResponses.length) {
        throw new Error(`Runtime/Network errors at ${r.viewport}: ${JSON.stringify(r)}`);
      }
      if (r.initial.errorVisible || r.initial.kpiAnomalies < 6 || r.interactions.domestic_anomalies < 6 || r.interactions.invoice_anomalies < 6) {
        throw new Error(`Preset audit checks failed at ${r.viewport}`);
      }
      if (r.interactions.critical_rows !== 1 || r.interactions.custom_anomalies !== 1) {
        throw new Error(`Interactive filter/custom CSV checks failed at ${r.viewport}`);
      }
    }
  } finally {
    if (chromeProc) {
      const exited = new Promise((resolve) => chromeProc.once("exit", resolve));
      chromeProc.kill("SIGTERM");
      await Promise.race([exited, new Promise((r) => setTimeout(r, 1500))]);
      if (chromeProc.exitCode === null) chromeProc.kill("SIGKILL");
      await new Promise((r) => setTimeout(r, 200));
    }
    server.close();
    fs.rmSync(userDataDir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
