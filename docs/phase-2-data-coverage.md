# Phase 2 Data Coverage & Proof-of-Concept Findings

## 1. Local Historical Dataset Profile (`nse_fo_options_3yr/nifty_options_3yr_daily.csv`)

Profiled directly via `app.market_data.services.legacy_import.profile_nse_options_csv`:

- **Granularity:** `daily_eod_ohlc_volume_oi` (Daily EOD only — **not** intraday)
- **Date Range:** `2023-12-18` to `2026-12-16` (`738` trading days)
- **Total Rows:** `1,230,237` (`609,208` CE rows, `621,029` PE rows)
- **Expiries / Strikes:** `187` unique expiries, `246` unique strikes
- **Zero-Volume Rows:** `520,004` (`42.27%`) — every zero-volume row has `open=0.0, high=0.0, low=0.0` with `close` / `settle_price` populated. Preserved as zero-volume EOD records, never mislabeled as intraday.
- **Missing OI Rows:** `0`
- **Intraday Candles / Bid-Ask / IV & Greeks:** Not available in this dataset.

## 2. Live Provider Proof-of-Concept Status (FYERS V3)

- **Status:** **Not yet executed against live FYERS servers** because `FYERS_CLIENT_ID` and `FYERS_ACCESS_TOKEN` are not configured in `backend/.env`.
- **Verified with Mocked HTTP Transport:** Auth success/failure, `429` retry/backoff, malformed JSON handling, expiry discovery, expired CE/PE contract discovery, optional OI/Greeks parsing (with `None` preserved when absent), quotes, and market depth.
## 3. Phase 2.1 Database Import & Coverage Verification

- **Mounted Read-Only Datasets:** `./historical` (`/data/historical:ro`) and `./nse_fo_options_3yr` (`/data/options:ro`).
- **Imported & Verified in PostgreSQL:**
  - `NSEI_1d.parquet` (`local_parquet`, `1d`): `1,452` rows inserted, `0` rejected.
  - `nifty_options_3yr_daily.csv` sample (`nse_bhavcopy`, `1d`, `daily_options_eod` policy): `500` rows inserted (`250` CE, `250` PE), `0` rejected.
  - `/api/v1/market-data/coverage` verified: `501` instruments, `1,952` candles (`2021-01-01` to `2026-11-09`).

*(Live FYERS REST + WebSocket PoC remains pending until `FYERS_CLIENT_ID` and `FYERS_ACCESS_TOKEN` are configured in local `backend/.env`.)*
