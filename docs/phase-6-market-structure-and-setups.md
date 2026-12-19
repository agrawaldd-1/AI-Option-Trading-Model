# Phase 6 — Market Structure, Price Action & Intraday Setup Engine

## Objective
Convert raw completed OHLC candles, Phase 4 `v1.0.1` technical features, and Phase 5 `v1.0.0` candlestick patterns into deterministic, strictly causal **Market Structure** (17 concepts) and **Intraday Research Setups** (15 setups) without look-ahead leakage or trade execution.

## Architecture
- **Configs:** `configs/market_structure.yaml` (`v1.0.0`) & `configs/intraday_setups.yaml` (`v1.0.0`) with strict `extra="forbid"` Pydantic validation and `configuration_hash`.
- **Market Structure Engine (`backend/app/services/market_structure/`):** Causal swings (`i - right_bars` confirmed at `i`), HH/HL/LH/LL/EQH/EQL, 5-state classification (`BULLISH`, `BEARISH`, `SIDEWAYS`, `TRANSITIONING`, `UNCERTAIN`), closing-price BOS/CHoCH, single/multi-candle Liquidity Sweeps, Supply/Demand zones, Order Blocks, Fair Value Gaps (FVG) with fill %, Premium/Discount/Equilibrium ranges, Inducement, and Rejection Blocks.
- **Intraday Setup Engine (`backend/app/services/intraday_setups/`):** All 15 setups across Opening Range/Breakouts (6), VWAP (2 — explicitly `UNAVAILABLE` on zero-volume NIFTY spot), Gaps (4), and Trend/Pivots (3), with immutable session-bounded lifecycle transitions.
- **PostgreSQL Schema:** 11 tables (`swing_points`, `market_structure_events`, `market_zones`, `market_zone_events`, `structure_state_snapshots`, `structure_detection_jobs`, `structure_quality_reports`, `setup_definitions`, `detected_setups`, `setup_lifecycle_events`, `setup_detection_jobs`).
- **APIs & Frontend:** `/api/v1/structure/*`, `/api/v1/setups/*`, and `/structure` (`MarketStructure.jsx`) with overlay toggles and timestamp alignment.
- **Safety:** `LIVE_TRADING_ENABLED=false`, FYERS live integration deferred, `confidence_probability=null`.
