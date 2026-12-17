# Data Dictionary & Local Dataset Audit — NIFTY Options AI

## 1. Local Dataset Audit (Phase 0)

### A. `historical/` Directory
- **Files:** 128 Parquet files (`_1d.parquet` and `_5m.parquet` pairs).
- **Verified Underlying & Volatility Coverage:**
  - `NSEI_1d.parquet`, `NSEI_5m.parquet` (NIFTY 50 Index)
  - `INDIAVIX_1d.parquet`, `INDIAVIX_5m.parquet` (India VIX)
  - Sector indices (`NIFTY_AUTO`, `NIFTY_BANK`, `NIFTY_FMCG`, `NIFTY_IT`, `NIFTY_METAL`) and constituent equities.
- **Role in V1:** Underlying spot and volatility analysis (`1D` and `5M`, plus `15M`/`1H` resampling). Does **not** contain option premiums.

### B. `nse_fo_options_3yr/` Directory
Verified from `manifest.json`:
- **Source:** NSE Official F&O Bhavcopy Archives (`nsearchives.nseindia.com`)
- **Granularity:** `daily_eod_ohlc_volume_oi`
- **Date Range:** `2023-12-18` to `2026-12-16` (738 trading days)
- **Coverage:** 187 unique expiries, 1,230,237 total contract rows (`609,208` CE, `621,029` PE)
- **Files:** Yearly Parquet files (`2023`–`2026`), combined `nifty_options_3yr_daily.parquet`, and `nifty_options_3yr_daily.csv`.
- **Role in V1:** Authoritative EOD options reference, OI/expiry verification, and daily contract metadata.
- **Critical Gap:** Daily EOD bars cannot simulate 5-minute intraday entries, exits, or stop-losses. Intraday (`5m`/`15m`) expired CE/PE candles, bid/ask depth, and historical Greeks must be sourced and verified separately.

---

## 2. Canonical Data Schemas

### Normalized Market Candle
```json
{
  "symbol": "NIFTY",
  "timeframe": "5m",
  "timestamp": "2026-12-17T09:20:00+05:30",
  "open": 24150.5,
  "high": 24172.0,
  "low": 24145.0,
  "close": 24168.25,
  "volume": 0,
  "source": "provider_name"
}
```

### Data Quality Statuses
- `VALID` — Complete, fresh, OHLC-consistent (`low <= open, close <= high`, non-negative volume).
- `DELAYED` — Timestamp lag exceeds configured threshold for live decisioning.
- `INCOMPLETE` — Missing intervals or partial option-chain strikes.
- `INVALID` — Failed OHLC, negative prices, or corrupted timestamps.
- `UNAVAILABLE` — Provider outage or empty response.

### Option Contract & Chain Fields
- **Identity:** `underlying`, `expiry`, `strike`, `option_type` (`CE`/`PE`), `lot_size`, `tick_size`.
- **Market Data:** `ltp`, `bid_price`, `ask_price`, `bid_qty`, `ask_qty`, `volume`, `open_interest`, `change_in_oi`.
- **Analytics:** `implied_volatility`, `delta`, `gamma`, `theta`, `vega`, `iv_source` (`provider` or `computed`).
