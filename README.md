# ReconPilot Audit Studio

Zero-dependency, exact integer-cent multi-sheet CSV/billing reconciliation engine (Python CLI + 100% browser-local CN/EN interactive studio).

## Capabilities
- **Exact Integer-Cent Math**: Parses decimal currency strings into exact integer cents (`Decimal` in Python, `BigInt` in browser JS) with half-up basis-point commission math and zero floating-point drift.
- **5 Automated Discrepancy Detectors**:
  1. Missing / unmatched order IDs (`UNMATCHED_ORDER`, `ORPHAN_SETTLEMENT`, `ORPHAN_REFUND`)
  2. Fee / commission overcharges and penny-rounding drift (`FEE_OVERCHARGE`, `PENNY_DRIFT`, `NET_AMOUNT_MISMATCH`)
  3. Duplicate settlement payouts (`DUPLICATE_SETTLEMENT`, `CRITICAL`)
  4. Date / timezone cutoff boundary shifts (`CUTOFF_DATE_MISMATCH`)
  5. Spreadsheet formula-injection neutralization (`=`, `+`, `-`, `@`, `\t`, `\r` -> `FORMULA_INJECTION_SANITIZED`) plus automatic PII masking (CN mobile, 18-digit Resident ID, bank card, international phone, email)
- **3 Built-In Presets**: Cross-border e-commerce (`USD`), domestic store POS vs Alipay/WeChat (`CNY`), and enterprise B2B invoice vs bank wire receipt (`CNY`).

## Quickstart

```bash
# Run built-in preset from Python CLI
python3 -m reconpilot.cli run-preset --preset cross_border --out-dir ./out

# Reconcile custom CSV files
python3 -m reconpilot.cli reconcile \
  --orders orders.csv \
  --settlements settlements.csv \
  --refunds refunds.csv \
  --currency-symbol "¥" --currency-code CNY \
  --out-json summary.json --out-csv discrepancies.csv --out-md report.md

# Run full pytest suite (39 tests including Python-vs-JS parity)
python3 -m pytest -v tests/test_reconpilot.py

# Run real Headless Chrome CDP verification (1440x900 & 390x844)
node scripts/verify_browser_cdp.mjs
```

## Browser Studio (`web/`)
Serve `web/` with any static server or deploy directly to GitHub Pages. All CSV parsing, reconciliation, PII masking, and export generation run 100% locally in the user's browser with zero external CDN dependencies and zero data uploads.
