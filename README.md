# NIFTY Options AI

**AI-Powered Intraday Options Trading Analysis & Decision Support System (NSE India — NIFTY 50 CE/PE)**

> **Status:** Phases 0–11A Complete (Offline Research, Strategy Engine v1.0.3 & Causal ML Datasets v1.0.1 Verified) · **Next:** Phase 11B (Google Colab Model Training)  
> **Mode:** Research & Decision Support (`LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `confidence_probability=null`)

---

## Overview

NIFTY Options AI is a modular, test-driven, phase-by-phase decision-support and research system for intraday NIFTY 50 options buying (CE and PE). Every future trading decision (`BUY_CE`, `BUY_PE`, or `NO_TRADE`) must pass through independent data-quality, market-analysis, options-eligibility, and risk-management gates.

## Implemented Phases (0–9.1)

| Phase | Module | Version / Status | Key Artifacts |
| --- | --- | --- | --- |
| **0–1** | Foundation & Infrastructure | Complete | FastAPI, React + Vite + Tailwind, PostgreSQL 16, Alembic, Docker Compose |
| **2–3** | Market Data & Historical Engineering | Complete (Offline) | `7,118,612` PostgreSQL candles (`128` Parquet + `1,230,237` NSE EOD CE/PE rows); FYERS live deferred |
| **4** | Technical Indicators & Feature Store | `1.0.1` | `259,108` causal feature rows across NIFTY 50 & India VIX (`1d`, `1h`, `15m`, `5m`) |
| **5–5.1** | Candlestick Pattern Recognition | `1.0.0` | 23 deterministic detectors (`149,496` historical detections on `5m` & `15m`) |
| **6–6.1** | Market Structure & Intraday Setups | `1.0.1` | 17 market structure concepts + 15 intraday setups across `1d`, `1h`, `15m`, `5m` |
| **7–7.1** | Chart Pattern Recognition | `1.0.1` | 18 deterministic chart formations (`12,162` `v1.0.1` formations across `1d`, `1h`, `15m`, `5m`) |
| **8–8.1** | Options Chain & Contract Selection | `1.0.1` | `13,284` EOD chain snapshots (`1,230,237` contracts), OI/PCR/Max Pain, BSM IV & Greeks, hard-gate screening |
| **9–9.1** | Volatility, News & Event Intelligence | `1.0.1` | `129,554` volatility & market-context snapshots (`1d`, `1h`, `15m`, `5m`), VIX/RV/IV-RV/regimes; external news/events deferred |

## Technology Stack

- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.x (sync), PostgreSQL 16, Alembic, Pytest
- **Frontend:** React, JavaScript, Vite, Tailwind CSS, React Router, Axios, Lucide React, Vitest
- **Infrastructure:** Docker, Docker Compose (`nifty_options_postgres` on `5433`, `nifty_options_backend` on `8001`, `nifty_options_frontend` on `5173`), GitHub Actions CI

## Frontend Pages

- `/` — System Status & Health (`Dashboard.jsx`)
- `/market-data` — Market Data Coverage & Ingestion (`MarketData.jsx`)
- `/technical-analysis` — Technical Indicators & Charts (`TechnicalAnalysis.jsx`)
- `/patterns` — Candlestick Pattern Analysis (`PatternAnalysis.jsx`)
- `/structure` — Market Structure & Intraday Setups (`MarketStructure.jsx`)
- `/chart-patterns` — Chart Pattern Analysis with Sloped Trendlines & As-Of Controls (`ChartPatterns.jsx`)
- `/options` — Options Chain, PCR/Max Pain, BSM IV/Greeks & Research Screening (`OptionsChain.jsx`)
- `/intelligence` — Volatility, Regimes, News & Event Risk (`MarketIntelligence.jsx`)

## Running Locally (Docker Compose)

```bash
docker compose up -d
```

- **Frontend:** http://localhost:5173
- **Backend API & Docs:** http://localhost:8001/docs

### Running Tests & Build

```bash
# Backend (107 tests)
docker exec nifty_options_backend pytest -v

# Frontend (7 test files, 8 tests) & production build
docker exec nifty_options_frontend npm test -- --run
docker exec nifty_options_frontend npm run build
```

## Documentation

| Document | Purpose |
| --- | --- |
| [DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md) | Phase-by-phase decisions, replay benchmarks, and milestone log |
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | System architecture, module boundaries, dependency order |
| [DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md) | Canonical schemas, local dataset inventory, timezone & validation rules |
| [DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | PostgreSQL schema across all phases |
| [CHART_PATTERN_RULES.md](docs/CHART_PATTERN_RULES.md) | Phase 7/7.1 chart pattern geometry & lifecycle rules |
| [OPTIONS_CHAIN_RULES.md](docs/OPTIONS_CHAIN_RULES.md) | Phase 8/8.1 chain reconstruction, OI, PCR, Max Pain & EOD rules |
| [OPTION_PRICING_AND_GREEKS.md](docs/OPTION_PRICING_AND_GREEKS.md) | BSM pricing, IV solver, and Greeks conventions |
| [CONTRACT_SELECTION_RULES.md](docs/CONTRACT_SELECTION_RULES.md) | Hard-gate eligibility & research ranking rules |
| [VOLATILITY_RULES.md](docs/VOLATILITY_RULES.md) | Phase 9/9.1 India VIX, realized volatility, IV/RV & regime rules |
| [NEWS_SENTIMENT_RULES.md](docs/NEWS_SENTIMENT_RULES.md) | News normalization, deduplication, relevance & sentiment rules |
| [ECONOMIC_EVENT_RULES.md](docs/ECONOMIC_EVENT_RULES.md) | Point-in-time economic event calendar & risk window rules |
| [MARKET_CONTEXT_RULES.md](docs/MARKET_CONTEXT_RULES.md) | Canonical MarketContextSnapshot fusion & safety rules |

## Known Limitations & Deferred Gates

- **FYERS Live Integration:** Intentionally deferred; `LIVE_TRADING_ENABLED=false` and `execution_authorized=false`.
- **Historical Options Intraday & Metadata:** `nse_fo_options_3yr` provides daily EOD OHLCV + OI (`520,004` zero-volume settlement rows preserved for OI/PCR/Max Pain only). Historical intraday option quotes, bid/ask spreads, and historical lot sizes are unavailable.
- **News & Economic Events:** Infrastructure is implemented and tested, while external feeds remain disabled (`HISTORICAL_NEWS_UNAVAILABLE`, `ECONOMIC_EVENT_COVERAGE_UNKNOWN`) until verified licensed sources are configured.
