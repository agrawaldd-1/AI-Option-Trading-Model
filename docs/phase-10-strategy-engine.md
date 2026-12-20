# Phase 10 — Rule-Based Strategy Engine (`v1.0.0`)

## 1. Overview
Phase 10 combines upstream Phase 4–9.1 analytical engines into a strictly causal, deterministic **Rule-Based Strategy Engine** that produces unvalidated research decisions (`BUY_CE`, `BUY_PE`, `NO_TRADE`) with full supporting/conflicting evidence and rejection reasons.

- **Version:** `1.0.0` (configured in `configs/strategies.yaml`)
- **Pinned Upstream Versions:**
  - `features`: `1.0.1`
  - `candlestick_patterns`: `1.0.0`
  - `market_structure`: `1.0.1`
  - `intraday_setups`: `1.0.1`
  - `chart_patterns`: `1.0.1`
  - `options_analysis`: `1.0.1`
  - `volatility`: `1.0.1`
- **Safety Guarantees:**
  - `LIVE_TRADING_ENABLED=false`
  - `execution_authorized=false` on all strategy signals and API responses
  - `confidence_probability=null` (ML calibration deferred to Phase 11)
  - FYERS live integration remains deferred

## 2. Decision Pipeline
For every completed `5m` NIFTY bar (`as_of = bar.candle_close_time`):
1. **Lifecycle Update:** Active signals expire at `15:30 IST` (`strict_intraday_expiry_ist`), on session date change, or after `signal_ttl_bars` (`6` bars).
2. **Multi-Timeframe Trend & Bias (`multi_timeframe_trend.py`):** Evaluates `1d` trend and `1h` bias from `MarketFeature` (`ema_ribbon_alignment`, `supertrend_direction`) and `StructureStateSnapshot` (`BULLISH`, `BEARISH`, `SIDEWAYS`, `UNCERTAIN`).
3. **Mandatory Quality Gates (`data_quality_filters.py`):** Rejects invalid price bars (`INVALID_PRICE_BAR`), `EXTREME_VOLATILITY` (`BLOCKED_EXTREME_VOLATILITY`), `CRITICAL` event risk (`BLOCKED_CRITICAL_EVENT_RISK`), or `UNAVAILABLE` market context (`MARKET_CONTEXT_UNAVAILABLE`).
4. **Strategy Evaluators (`evaluators.py`, `registry.py`):** Evaluates all 9 registered strategies against point-in-time `15m` confirmed setups and `15m`/`1h` confirmed chart patterns.
5. **5M Entry Confirmation (`entry_confirmation.py`):** Verifies completed `5m` candle direction (or confirmed `5m` candlestick pattern) and ensures the `5m` EMA ribbon does not oppose the trade direction.
6. **Conflict Resolution (`conflict_resolution.py`):** Simultaneous opposing `BULLISH` and `BEARISH` candidates resolve to `NO_TRADE`. Same-direction agreement selects the highest-quality candidate.
7. **Cooldown & Deduplication (`engine.py`):** Enforces `cooldown_bars_same_direction` (`3` bars) and deterministic `signal_uid` deduplication.

## 3. Database Schema & APIs
- **Alembic Migration:** `fffb4d37dfb7_add_phase_10_strategy_engine_tables.py`
- **Tables:** `strategy_definitions`, `strategy_signals`, `strategy_signal_lifecycle_events`, `strategy_computation_jobs`, `strategy_quality_reports`
- **FastAPI Endpoints (`/api/v1/strategies`):**
  - `GET /definitions`
  - `GET /active`
  - `GET /history`
  - `GET /summary`
  - `GET /quality`
  - `GET /jobs`
  - `POST /compute`
  - `POST /jobs/{job_id}/cancel`
- **Frontend:** `StrategyEngine.jsx` at `/strategies` displaying research-only decisions, quality audit status, and execution-disabled indicators.

## 4. Historical NIFTY Replay Results (`v1.0.0`)
- **Job ID:** `3` (`COMPLETED`)
- **Processed 5M Bars:** `89,775`
- **Total Research Signals:** `20,521` (`BUY_CE`: `10,988`, `BUY_PE`: `9,533`)
- **Quality Audit:** `PASSED` (`duplicate_signals=0`, `timestamp_violations=0`, `missing_evidence_count=0`)
- **Performance:** `90.48s`, `1,281.03 MB` traced peak memory (`4,102.46 MB` RSS), `25.75 MB` PostgreSQL delta


## Phase 10.1 Updates (`v1.0.1`)
- **Research Profiles:**
  - `SPOT_RESEARCH_BASELINE`: Offline NIFTY spot, structure, pattern, and volatility baseline.
  - `DERIVATIVES_ENRICHED_RESEARCH`: Spot baseline enriched with lagged EOD Phase 8.1 options context (`options_eod`).
  - `LIVE_EXECUTION_REQUIRED`: Disabled/unavailable while FYERS live integration is deferred.
- **Source Episode Uniqueness:** Every candidate carries `source_episode_key` (`setup:<id>` or `chart:<pattern_uid>`). One unchanged confirmed episode emits at most one approved research signal even after cooldown expiration.
- **Mandatory Gates:** `require_daily_and_1h_context: true`, `require_5m_features: true`, `require_fresh_market_context: true` (`<= 15m`), and `15:30 IST` session-close new-signal cutoff.
- **Full Decision Ledger (`v1.0.1`):**
  - `SPOT_RESEARCH_BASELINE`: `89,775` bars (`8,899 BUY_CE`, `7,998 BUY_PE`, `72,878 NO_TRADE`, `95,358` duplicate episode suppressions).
  - `DERIVATIVES_ENRICHED_RESEARCH`: `89,775` bars (`5,171 BUY_CE`, `4,821 BUY_PE`, `79,783 NO_TRADE`, `57,908` duplicate episode suppressions).


## Phase 10.2 Updates (`v1.0.2`)
- **Complete 1H Feature Coverage:** `historical_replay.py` loads both `agg_5m_to_1h` (`7,182`) and `agg_5m_to_1h_session_end` (`1,198`) records (`8,380` total 1H candles).
- **Strict Provenance & Freshness:** `data_quality_filters.py` rejects future-available, `INVALID`, stale, and incomplete features/market-context/derivatives, as well as unrecognized or disabled research profiles.
- **Cross-Strategy Episode Grouping:** `consumed_episode_keys` preserves and consumes all overlapping source episodes together.
- **Exact Session-Close Expiry:** Missing-final-candle expiration uses `session_cutoff_utc_for(sig.available_at, strict_intraday_expiry_ist)` (`15:30 IST` on the signal's session date), and `_serialize_signal` enforces the same cutoff for historical `as_of_timestamp` queries.
- **Enforceable Quality Audit:** Replay rolls back and marks the job `FAILED` if `quality_audit_status != "PASSED"`.
