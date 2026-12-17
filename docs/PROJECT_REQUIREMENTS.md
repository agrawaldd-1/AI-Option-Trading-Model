# Project Requirements — NIFTY Options AI (V1)

## 1. Objective

Build an explainable, statistically validated intraday NIFTY 50 options decision-support system that continuously monitors NIFTY 50 spot, derivatives, volatility, technicals, market structure, and relevant news to produce one of three decisions:

1. `BUY_CE` — Bullish intraday option-buying opportunity.
2. `BUY_PE` — Bearish intraday option-buying opportunity.
3. `NO_TRADE` — Conditions do not meet quality, confirmation, contract, or risk criteria.

This is a **research and decision-support system**, not a guaranteed-profit system. Live broker order execution is strictly **disabled** in V1.

---

## 2. V1 Scope & Boundaries

| Area | V1 Scope |
| --- | --- |
| Market / Underlying | NSE India — NIFTY 50 Index |
| Instruments | NIFTY Call (CE) and Put (PE) options |
| Strategy Style | Intraday options buying (no option selling in V1) |
| Timeframes | `1D`, `1H`, `15M`, `5M` |
| Execution Mode | Signals + simulated paper trading |
| Live Trading | Disabled until post-V1 validation and explicit manual approval |
| AI / ML | Rule-based baseline first; ML ensemble only after out-of-sample validation |
| Backend | Python + FastAPI |
| Database / Storage | PostgreSQL + Parquet (historical research archives) |
| Cache | Redis (only if justified by implementation) |
| Frontend | React + JavaScript + Vite + Lightweight Charts |

### Non-Hardcoded Configuration

All trading and risk parameters must live in versioned configuration files (`configs/`), never hardcoded:
- Capital, risk per trade (%), max daily loss, max open positions, max trades per day.
- Probability thresholds, minimum risk/reward ratio, indicator thresholds.
- Stop-loss and target rules, session windows, expiry-day restrictions.

---

## 3. Core Functional Requirements

1. **Market Data & Validation (Modules 1–2):** Canonical normalization in `Asia/Kolkata` / UTC, data-quality states (`VALID`, `DELAYED`, `INCOMPLETE`, `INVALID`, `UNAVAILABLE`), zero fabricated/zero-filled candles, automatic `NO_TRADE` on stale or incomplete data.
2. **Multi-Timeframe & Technical Analysis (Modules 3–4):** `1D` trend/structure, `1H` directional bias, `15M` setup identification, `5M` entry confirmation; zero look-ahead bias; exact parity between historical and live indicator paths.
3. **Price Action, Candlestick & Chart Patterns (Modules 5–7):** Deterministic, rule-based candlestick, chart-pattern, and market-structure (BOS/CHoCH, liquidity sweeps, ORB, VWAP, FVG) detectors with explicit confirmation and invalidation levels.
4. **Intraday Setups & Options Chain Engine (Modules 8–9):** Objective setup rules, OI/PCR/IV/Greeks analysis, and a standalone contract-selection engine evaluating expiry, strike distance, delta, spread, liquidity, and theta.
5. **Volatility & News Sentiment (Modules 10–11):** India VIX + realized vs. implied volatility regimes; timestamped news ingestion with strict point-in-time availability for backtesting.
6. **ML & Signal Fusion (Modules 12–13):** Chronological/walk-forward ML training with probability calibration; explainable decision records (`confidence: null` until calibrated).
7. **Risk Management (Module 14):** Independent of ML; enforces capital, sizing (effective-dated lot sizes), daily loss limits, and kill switch.
8. **Backtesting & Paper Trading (Modules 15–16):** Realistic options replay using actual historical option prices, spreads, slippage, and charges; isolated paper-trading account.
9. **Dashboard, Notifications & Monitoring (Modules 17–19):** 8-page React dashboard, deduplicated alerts, structured decision-audit logs.

---

## 4. Development Roadmap & Milestone Gates

| Phase | Milestone | Acceptance Gate |
| --- | --- | --- |
| 0 | Requirements & Architecture | Documentation approved; intraday options data path verified |
| 1 | Environment & Foundation | FastAPI, React, PostgreSQL, Docker, Pytest, CI working |
| 2 | Market Data Provider Integration | Historical + live provider adapter tests pass |
| 3 | Historical Data Storage & Quality | 3-year dataset audited, normalized, versioned |
| 4 | Technical Indicator Engine | Unit tests + historical/live parity pass |
| 5 | Candlestick Pattern Engine | Deterministic pattern & invalidation tests pass |
| 6 | Market Structure & Intraday Setups | Objective detection & setup tests pass |
| 7 | Chart Pattern Engine | Geometric detection & confirmation tests pass |
| 8 | Options Chain & Contract Selection | Liquidity, Greeks, and contract selection tests pass |
| 9 | Volatility & News Engines | Regime & point-in-time news tests pass |
| 10 | Rule-Based Strategy Engine | Reproducible baseline established |
| 11 | Machine Learning Pipeline | Out-of-sample & calibration tests pass |
| 12 | Signal Fusion & Risk Management | Safety gates, limits, and kill-switch tests pass |
| 13 | Backtesting Framework | Realistic historical replay validated |
| 14 | Paper Trading | Live-feed simulation & recovery validated |
| 15 | Frontend Dashboard | All 8 pages + WebSockets integrated |
| 16 | System Validation & Deployment | E2E, security, load, and backup tests pass |
| 17 | Live Trading Readiness Review | Explicit manual authorization (outside V1 auto-enable) |
