# Phase 14 — FYERS & Live Market Data Integration

## Overview
Phase 14 (`v1.0.0`) integrates read-only FYERS API v3 market data, OAuth v3 authentication and token management, symbol master synchronization, expired F&O intraday candle ingestion, WebSocket live streaming, 5-minute/15-minute/1-hour candle aggregation, intraday option quote recording, shadow ML inference, and independent holdout collection.

All live order execution remains strictly disabled:
- `LIVE_TRADING_ENABLED=false`
- `FYERS_ORDER_EXECUTION_ENABLED=false`
- `execution_authorized=false`

## Architecture & Modules
- **Configuration & Safety**: `backend/app/core/config.py`, `backend/app/services/broker/fyers/configuration.py`
- **FYERS Broker Services** (`backend/app/services/broker/fyers/`):
  - `authentication.py`, `token_manager.py` — OAuth v3 auth URL, auth-code exchange, encrypted/hashed token persistence in `BrokerTokenSession`
  - `rate_limiter.py` — Token-bucket / daily-quota rate limiting (respecting expired F&O 10 req/day Standard tier limits)
  - `client.py`, `quotes.py`, `market_depth.py`, `options_chain.py`, `historical_data.py`, `expired_contracts.py`, `symbol_master.py`, `websocket_client.py`, `subscriptions.py`, `health.py`
- **Live Data Pipeline** (`backend/app/services/live_data/`):
  - `normalization.py`, `tick_processor.py`, `candle_aggregator.py`, `option_recorder.py`, `gap_recovery.py`, `holdout_collector.py`, `shadow_inference.py`, `session_scheduler.py`, `monitoring.py`, `ingestion.py`, `data_quality.py`, `feature_updates.py`, `strategy_updates.py`
- **Database Models & Migration**:
  - `backend/app/models/live_data.py` (`BrokerTokenSession`, `LiveIngestionJob`, `LiveFeedHealth`, `WebSocketSessionRecord`, `DataGapRecord`, `ExpiredOptionsDownloadCheckpoint`, `HoldoutCollectionReport`)
  - `backend/alembic/versions/20261222_0015_add_phase14_live_data_tables.py`
- **API & UI**:
  - `backend/app/api/v1/broker.py`, `backend/app/api/v1/live.py`, `backend/app/api/v1/ml.py` (`/api/v1/ml/holdout-readiness`)
  - `frontend/src/pages/LiveMarket.jsx` (`/live-market`)

## Verification Status
- Mocked provider tests (`tests/test_phase14_fyers_live.py`) and frontend tests (`frontend/tests/LiveMarket.test.jsx`) verify OAuth state, rate limits, normalization, candle aggregation, option recording, gap recovery, and holdout readiness.
- Real FYERS read-only connectivity and market-hours WebSocket streaming remain **pending** owner FYERS credentials/login.
