# Market Data Architecture — NIFTY Options AI (Phase 2)

## 1. Provider Abstraction (`backend/app/market_data/providers/`)

All market-data access goes through `MarketDataProvider` (`providers/base.py`). Downstream services and API routes never depend on provider-specific JSON shapes.

- **Factory:** `providers/registry.py` (`get_market_data_provider`) selects the configured provider (`MARKET_DATA_PROVIDER=fyers`).
- **FYERS V3 Adapter (`providers/fyers/`):**
  - `auth.py`: Builds `client_id:access_token` authorization header without logging secrets.
  - `client.py`: HTTPX client with configurable timeout (`MARKET_DATA_REQUEST_TIMEOUT`), bounded retries (`MARKET_DATA_MAX_RETRIES`), exponential backoff on `429` / `5xx` / network errors, and fail-fast on `401` / `403`.
  - `historical.py`: Parses index, India VIX, and option candles into `NormalizedCandle` (`Decimal` prices, UTC timestamps, `None` for unavailable OI/IV/Greeks).
  - `expired_contracts.py`: Parses expiry discovery and CE/PE expired-contract metadata into `NormalizedInstrument`.
  - `quotes.py`: Parses live quotes, market depth (best bid/ask & levels), and option chain.
  - `websocket.py`: Reports WebSocket configuration/readiness without running a live trading loop.

## 2. Multi-Stage Ingestion & Storage Pipeline

1. **Fetch & Raw Archive (`raw_market_data`):** Preserves immutable provider response JSON, endpoint, request parameters, and request/received UTC timestamps per `ingestion_batch_id`.
2. **Normalization (`services/normalization.py`):** Converts timestamps to UTC (`Asia/Kolkata` for NSE session `09:15–15:30 IST` checks) and preserves `Decimal` precision (`Numeric(18, 6)` in PostgreSQL).
3. **Validation (`services/validation.py`):** Checks OHLC invariants (`open, high, low, close > 0`, `high >= max(open, close, low)`, `low <= min(open, close, high)`), future timestamps, duplicate timestamps, intraday gaps, zero-volume bars, missing OI/Greeks, and extreme-range outliers.
4. **Idempotent Upsert (`repositories/candles.py`, `repositories/instruments.py`):** Uses PostgreSQL `ON CONFLICT DO UPDATE` scoped by `(instrument_id, timeframe, timestamp, provider)` so re-runs never duplicate rows or overwrite a different provider's records.
5. **Tracking (`ingestion_jobs`, `data_quality_reports`):** Records received/inserted/updated/rejected counts, concurrency locks (`RUNNING` guard), and validation status.
