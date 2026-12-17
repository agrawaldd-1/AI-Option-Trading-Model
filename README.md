# NIFTY Options AI

**AI-Powered Intraday Options Trading Analysis & Decision Support System (NSE India — NIFTY 50 CE/PE)**

> **Status:** Phase 0 — Requirements, Architecture & Data Readiness  
> **Mode:** Research, Signals & Paper Trading (Live order execution is **disabled** in V1)

---

## Overview

NIFTY Options AI is a modular, test-driven, phase-by-phase decision-support and research system for intraday NIFTY 50 options buying (CE and PE). Every trading decision (`BUY_CE`, `BUY_PE`, or `NO_TRADE`) must pass through independent data-quality, market-analysis, contract-selection, and risk-management gates.

## Documentation

| Document | Purpose |
| --- | --- |
| [PROJECT_REQUIREMENTS.md](docs/PROJECT_REQUIREMENTS.md) | V1 scope, functional & non-functional requirements, Phase 0–17 roadmap |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | System architecture, module boundaries, dependency order, tech stack |
| [DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md) | Canonical schemas, local dataset inventory, timezone & validation rules |
| [DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | PostgreSQL normalized schema across 8 logical table groups |
| [DATA_PROVIDER_RESEARCH.md](docs/DATA_PROVIDER_RESEARCH.md) | Indian market-data provider comparison, gaps, and verification plan |
| [BACKTESTING_METHODOLOGY.md](docs/BACKTESTING_METHODOLOGY.md) | Realistic options replay, costs, slippage, walk-forward validation |
| [RISK_MANAGEMENT.md](docs/RISK_MANAGEMENT.md) | Independent risk engine, sizing, daily limits, kill switch |
| [DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md) | Phase-by-phase decisions, audits, and milestone log |

## Local Historical Data Inventory (Phase 0 Audit)

- **`historical/`** — 128 Parquet files (daily `1d` and `5m` bars), including `NSEI_1d.parquet`, `NSEI_5m.parquet`, `INDIAVIX_1d.parquet`, `INDIAVIX_5m.parquet`, sector indices, and constituents.
- **`nse_fo_options_3yr/`** — Official NSE F&O Bhavcopy daily EOD options archive (`2023-12-18` to `2026-12-16`, 738 trading days, 187 expiries, 1,230,237 CE/PE rows with OHLCV + OI).
- **Identified Gap:** Intraday (`5m` / `15m`) historical expired CE/PE contract candles, bid/ask snapshots, and historical Greeks are not yet present locally and must be verified with a market-data provider before Phase 3/13.

---

*Phase 1 (Environment & Project Foundation) will begin only after Phase 0 approval.*
