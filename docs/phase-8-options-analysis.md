# Phase 8 — Options Chain Analysis & Contract Selection Engine

## Architecture
- **Configuration (`configs/options_analysis.yaml`, `configs/contract_selection.yaml`, `v1.0.0`):** Strict Pydantic `extra="forbid"` configs with startup validation.
- **Operating Modes:**
  - `HISTORICAL_EOD_RESEARCH`: Reconstructs expiry-wise daily option chains from existing PostgreSQL `market_candles` (`1,230,237` rows across `738` sessions, `2023-12-18` to `2026-12-16`) without duplicating raw OHLCV data. Enforces `18:00 IST` EOD publication availability and overlapping NIFTY spot coverage (`2021-01-01` to `2026-11-09`).
  - `LIVE_QUOTE_ANALYSIS`: Schema-ready (`option_quotes`), disabled (`live_quote_enabled: false`) while FYERS live integration is deferred.
- **Database (`alembic` `3f0ae0b7447a`):** `instrument_master_history`, `option_chain_snapshots`, `option_quotes`, `option_chain_analysis`, `option_contract_derived_metrics`, `contract_selection_runs`, `contract_selection_candidates`, `options_computation_jobs`, `options_quality_reports`.
- **APIs & Frontend:** `/api/v1/options/*` and `/options` (`OptionsChain.jsx`) with explicit unavailable (`N/A`) states, ATM highlighting only when contemporaneous spot is available, and research-only screening (`execution_authorized=false`, `confidence_probability=null`).
