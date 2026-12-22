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

## 3. Phase 13.1 — Causal Execution, Portfolio Accounting & Performance Correctness (`v1.0.1`, Alembic `20261222_0014`)
- **Provider-Backed Readiness (`data_loader.py`):** `DatabaseIntradayOptionQuoteProvider` queries `OptionQuote` (`bid_price`, `ask_price`, `exchange_timestamp`); `check_historical_execution_data_readiness` counts only `NSE:NIFTY50-INDEX` (`89,775` candles, `1,197` sessions), isolates `configuration_version="1.0.1"` (`13,284` snapshots, `1,230,237` contract rows), and reports `per_session_intraday_execution_coverage=0.0`.
- **Causal Pending-Order Execution (`engine.py`, `fill_engine.py`):** Pending orders fill only on eligible subsequent bars (`opened_on_bar_idx`), preventing pre-entry bar OHLC exit leakage; verifies contract identity, expiry, finite prices, whole-lot multiples without inferring depth from candle volume alone, and rechecks cash/risk budget at fill time.
- **Portfolio Accounting & Daily Equity Sharpe (`portfolio.py`, `performance_metrics.py`):** Passes actual per-run `IsolatedPortfolioState` into the risk engine; retains `unresolved_reserved_capital` on missing exit quotes; computes Sharpe/Sortino/Calmar strictly from periodic daily equity returns (`>= 5` daily periods).
- **Split-Separated Eligibility Replay (`bt_b30e429e9eaf48`, `10.078s`, `32.43 MB`):** `train=8,903` (`ml_rej=6,200`), `validation=2,193` (`ml_rej=1,535`), `calibration=1,451` (`ml_rej=1,333`), total `12,547` (`timestamp_violations=0`).
