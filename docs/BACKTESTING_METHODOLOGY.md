# Backtesting Methodology — NIFTY Options AI

## 1. Core Principles

1. **Real Option Prices Only:** Never substitute NIFTY spot candles or synthetic Black-Scholes approximations for actual historical CE/PE contract prices during strategy validation.
2. **Zero Look-Ahead Bias:** Every indicator, market-structure level, option-chain metric, news item, and ML feature at timestamp $t$ may only use data with `available_at <= t`.
3. **Out-of-Sample Discipline:** Strategies and ML models must be evaluated on chronological out-of-sample splits and walk-forward windows. Random train/test splitting is strictly prohibited.

---

## 2. Realistic Execution & Cost Model

Because historical intraday bid/ask depth may be unavailable from candle-only endpoints, the backtester must enforce conservative fill assumptions:

- **Entry / Exit Slippage:** Configurable percentage or tick-based slippage penalty applied adversely on every entry and exit.
- **Bid-Ask Spread Penalty:** Modeled spread cost based on historical/observed liquidity tier when exact historical bid/ask is absent.
- **Statutory & Broker Charges:** Brokerage, STT, exchange transaction charges, GST, SEBI turnover charges, and stamp duty modeled per effective-dated fee schedule.
- **Liquidity & Lot-Size Constraints:** Position sizing uses `instrument_master_history` effective-dated NIFTY lot sizes and rejects contracts failing minimum volume/OI thresholds.
- **Expiry Handling:** Enforces intraday square-off rules and expiry-day cutoff times configured in `configs/risk.yaml`.

---

## 3. Required Evaluation Metrics

- **Trade & Return Metrics:** Total trades, win rate, gross/net profit, profit factor, expectancy, average win/loss, average holding time, consecutive wins/losses.
- **Risk Metrics:** Maximum drawdown (absolute & %), Sharpe/Sortino where applicable, daily loss-limit hit count.
- **Breakdown Views:** Performance by month, volatility regime, intraday setup, and expiry category (expiry day vs. non-expiry day).
- **ML Validation Metrics:** Precision, recall, F1, confusion matrix, ROC-AUC, Brier score, log loss, calibration curve, and strategy-level net expectancy.
