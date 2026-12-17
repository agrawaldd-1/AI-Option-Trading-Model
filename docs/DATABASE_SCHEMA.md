# Database Schema Design — NIFTY Options AI (PostgreSQL)

## 1. Design Conventions

- **Primary Database:** PostgreSQL (SQLAlchemy + Alembic migrations).
- **Timestamps:** Stored as timezone-aware `TIMESTAMPTZ` in UTC; converted to `Asia/Kolkata` at application boundaries.
- **Uniqueness & Indexing:** Composite unique constraints on `(instrument_id, timeframe, candle_timestamp)` for candles; indexed on timestamps, symbols, and expiries.
- **Immutability & Auditability:** Raw historical datasets are immutable; signals link to exact `strategy_config_versions`, `model_versions`, `signal_evidence`, and `risk_decisions`.

---

## 2. Logical Table Groups (27 Tables)

### Group 1: Market Infrastructure
1. `market_instruments` — Canonical underlying/index master (`NIFTY`, `INDIAVIX`, etc.).
2. `instrument_master_history` — Effective-dated lot sizes, tick sizes, and exchange contract rules.
3. `market_candles` — Normalized OHLCV candles (`1D`, `1H`, `15M`, `5M`).
4. `market_sessions` — NSE trading calendar, holidays, special sessions, and expiry dates.

### Group 2: Options Market Data
5. `option_contracts` — Unique contract identity (`underlying`, `expiry`, `strike`, `option_type`, `provider_symbol`).
6. `option_candles` — Historical and live contract-level OHLCV + OI candles.
7. `option_chain_snapshots` — Parent snapshot header (`snapshot_timestamp`, `underlying_spot`, `source`).
8. `option_chain_snapshot_items` — Strike-wise CE/PE LTP, bid/ask, volume, OI, IV, and Greeks per snapshot.
9. `option_quotes` — Individual contract quote and bid/ask depth records.

### Group 3: Analysis & Signals Context
10. `market_indicators` — Computed indicator snapshots (stored selectively where auditability requires).
11. `detected_patterns` — Candlestick and chart patterns with confirmation/invalidation levels.
12. `market_structure_events` — Swing points, BOS, CHoCH, liquidity sweeps, FVGs, order blocks.
13. `market_regimes` — Trend and volatility regime classifications (`LOW`, `NORMAL`, `HIGH`, `EVENT_DRIVEN`).

### Group 4: News & Events
14. `news_articles` — Deduplicated articles with `published_at` and `available_at` timestamps.
15. `news_sentiment` — Relevance, affected instrument, sentiment label, and model/source provenance.
16. `market_events` — Scheduled macro/RBI/expiry events.

### Group 5: Machine Learning
17. `model_versions` — Registered model artifacts, feature schema version, calibration metadata.
18. `training_runs` — Chronological split dates, hyperparameters, out-of-sample metrics (Brier, Log Loss, ROC-AUC).
19. `model_predictions` — Point-in-time probabilities (`p_up`, `p_down`, `p_sideways`) linked to `model_versions`.

### Group 6: Decisions & Governance
20. `strategy_config_versions` — Versioned YAML/JSON parameter snapshots (never hardcoded).
21. `trading_signals` — `BUY_CE`, `BUY_PE`, `NO_TRADE`, `data_quality`, `confidence` (`null` until calibrated).
22. `signal_evidence` — Structured reasons, indicator/pattern/options/news evidence per signal.
23. `risk_decisions` — Independent risk approval/rejection with exact rule violation reasons.

### Group 7: Paper Trading
24. `paper_orders` — Simulated order requests and fills (isolated from any live broker endpoint).
25. `paper_positions` — Open simulated positions with unrealized P&L and active SL/target.
26. `completed_trades` — Closed paper trades with gross P&L, brokerage/taxes/slippage, and net P&L.
27. `daily_performance` — Daily equity, drawdown, trade count, and limit-breach flags.

### Group 8: Operations & Observability
28. `ingestion_runs` — Collector job status, row counts, latency, and dataset version tags.
29. `data_quality_events` — Stale feeds, missing candles, invalid OHLC, and provider outages.
30. `system_events` — Kill-switch triggers, scheduler errors, and health transitions.

*(Note: Large time-series tables such as `market_candles`, `option_candles`, and `option_chain_snapshot_items` may use PostgreSQL native range partitioning when row counts warrant it.)*
