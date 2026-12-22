# Phase 13 — Backtesting & Performance Analytics Engine (`v1.0.0`)

**Status:** `RESEARCH_ONLY` (`historical_backtest_status=INSUFFICIENT_EXECUTION_DATA`, `options_profitability_claimed=false`, `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `holdout_status=INDEPENDENT_HOLDOUT_PENDING`, FYERS deferred, Phase 14 not started)

---

## 1. Architecture & Phase 13.0 Safeguards
- **Phase 13.0 Safeguards:** Enforced `inference_timestamp <= as_of_timestamp` on authoritative ML log selection, server-side `MarketCandle` / `StrategyDecisionLedger` provenance in `AUTHORITATIVE_RESEARCH`, rejection of `HISTORICAL_REPLAY` on `/api/v1/risk/evaluate`, NSE trading calendar (`is_nse_trading_day`), and rejection of default `RISK_OPERATOR_API_KEY` in `production`/`staging`.
- **Three Isolated Modes:** `HISTORICAL_DATA_ELIGIBILITY`, `SYNTHETIC_EXECUTION_VALIDATION`, and `HISTORICAL_OPTIONS_BACKTEST`.
- **Causal Clock (`historical_clock.py`):** Deterministic chronological event ordering (`MARKET_DATA_AVAILABLE` -> `STRATEGY_DECISION_AVAILABLE` -> `ML_DECISION_AVAILABLE` -> `RISK_EVALUATION` -> `VIRTUAL_ORDER_CREATED` -> `VIRTUAL_ORDER_ELIGIBLE` -> `FILL_OR_REJECTION` -> `POSITION_UPDATED` -> `EXIT_EVALUATION` -> `PORTFOLIO_UPDATED`).

## 2. Historical Eligibility Replay (`bt_050be84d41eb4b`, `7.926s`, `18.51 MB`)
- **Opportunities Evaluated:** `12,547` (`train`, `validation`, `calibration`, strictly excluding post-`2026-11-09` holdout).
- **Rejections:** `ml_rejections = 9,068`, `risk_rejections = 12,547`, `missing_contract_and_quote_count = 12,547`, `genuine_execution_coverage = 0`, `timestamp_violations = 0`.
- **Performance:** `metrics_available = false` (`NO_CLOSED_TRADES_AVAILABLE`, `win_rate = null`, `profit_factor = null`).
