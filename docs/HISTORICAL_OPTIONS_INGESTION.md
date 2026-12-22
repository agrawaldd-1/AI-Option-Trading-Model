# Historical Options Ingestion (Expired F&O)

## Overview
Phase 14 adds checkpointed ingestion for expired NIFTY F&O intraday candles via FYERS API v3 (`backend/app/services/broker/fyers/expired_contracts.py`).

## Plan & Quota Constraints
- **Standard Plan**: Documented 2-year historical coverage with a strict **10 requests/day** quota for expired F&O intraday data.
- **Checkpointing**: `ExpiredOptionsDownloadCheckpoint` tracks downloaded contract symbols, date ranges, last processed timestamp, and status so ingestion can resume across daily quota windows without duplicate requests.
- **Limitation**: Expired F&O intraday candles provide OHLCV/OI bars, not historical executable bid-ask quotes or order-book depth.
