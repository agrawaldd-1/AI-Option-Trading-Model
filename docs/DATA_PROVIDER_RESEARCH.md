# Market Data Provider Research — NIFTY Options AI

## 1. Objective

Identify an Indian market-data provider capable of supplying **3 years of actual expired NIFTY CE/PE intraday candles (`5M` / `15M`)** plus reliable **live quotes, option-chain snapshots, and India VIX**, before committing to paid subscriptions or Phase 2 implementation.

---

## 2. Provider Comparison (Phase 0 Assessment)

| Provider | Expired F&O Discovery & Candles | Intraday Resolutions | Historical OI | Historical Greeks / IV | Historical Bid/Ask | Notes & Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| **FYERS (Prime)** | Yes (documented Expired F&O APIs) | `1M`, `5M`, `15M`, etc. | Optional | Documented (IV, Delta, Gamma, Theta, Vega) | Not established by candle endpoints | Strongest documented candidate for expired intraday options; Prime plan required for extended NSE history; verify API rate limits & licensing. |
| **Upstox (Plus)** | Yes (documented Expired Instruments APIs) | `1M`, `3M`, `5M`, `15M` | Yes | Not established in expired candle response | Not established | Strong alternative; requires Upstox Plus (`isPlusPlan: false` on standard accounts returns `401 UDAPI1149`). |
| **Angel One SmartAPI** | Limited (historical OI documented for live F&O contracts) | Intraday supported | Live F&O only | Live option Greeks & IV | Live market depth | Not established as a complete 3-year expired-contract archive. |
| **NSE India Archives** | Daily EOD Bhavcopy (already in `nse_fo_options_3yr/`) | Daily EOD only | Yes (EOD) | No | No | Authoritative EOD reference and contract cross-check; cannot replace intraday `5M` option candles. |

---

## 3. Recommendation & Pre-Phase-1 Verification Gate

1. **Preserve Local Datasets:** Keep `historical/` (128 Parquet files including `NSEI` and `INDIAVIX`) and `nse_fo_options_3yr/` (738 trading days of NSE EOD options data) as immutable reference archives.
2. **Primary Test Candidate — FYERS:** Before purchasing any long-term subscription or writing Phase 2 production adapters, run a small real-data verification test on **one historical expired NIFTY expiry** (one CE + one PE contract) to confirm:
   - Actual `5M` candle availability and completeness.
   - Presence and accuracy of historical OI and Greeks.
   - API rate limits, pagination, and commercial/research licensing terms.
3. **Fallback:** If FYERS fails coverage or licensing checks, evaluate Upstox Plus for expired intraday candles and compute Greeks/IV via a validated pricing model where needed.
