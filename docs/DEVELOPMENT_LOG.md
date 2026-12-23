# Development Log — NIFTY Options AI

## Phase 0 — Requirements, Architecture & Data Readiness
**Date:** 2026-12-17  
**Status:** Complete

### Summary of Work
- Reviewed the complete 19-module, 17-phase NIFTY Options AI V1 blueprint.
- Audited local workspace datasets (`historical/` with 128 Parquet files and `nse_fo_options_3yr/` with 738 trading days of NSE EOD options data).
- Created initial Phase 0 documentation (`README.md` and 8 specifications in `docs/`).

---

## Phase 1 — Environment & Project Foundation
**Date:** 2026-12-17  
**Status:** Complete (Verified via Docker Compose)

### Summary of Work
- Created `backend/` FastAPI application with versioned `/api/v1/health`, `/docs`, `/redoc`, centralized Pydantic Settings (`app/core/config.py`), standard Python logging (`app/core/logging.py`), synchronous SQLAlchemy 2.x PostgreSQL session (`app/db/session.py`), and Alembic migrations (`alembic/`).
- Created `frontend/` React + JavaScript + Vite + Tailwind CSS + Axios + React Router + Lucide React application with `Dashboard.jsx` and `MainLayout.jsx`.
- Added `docker-compose.yml` (PostgreSQL 16 on host port `5433`, FastAPI backend on `8001`, React frontend on `5173`), `.github/workflows/ci.yml`, `.gitignore`, `.dockerignore`, `LICENSE`, and `docs/development-setup.md`.
- Verified `alembic upgrade head`, `pytest -v` (6/6 passed), `npm test -- --run` (2/2 passed), `npm run build`, live `/api/v1/health` (`database: "connected"`), and frontend `http://localhost:5173` (`200 OK`).

---

## Phase 2 — Market Data Provider Integration, Ingestion & Validation
**Date:** 2026-12-17  
**Status:** Infrastructure Complete & Verified (Live FYERS PoC Pending Credentials)

### Summary of Work
- Implemented provider-independent `MarketDataProvider` interface (`backend/app/market_data/providers/base.py`) and FYERS V3 adapter (`providers/fyers/`).
- Added 5 PostgreSQL ORM models (`instruments`, `market_candles`, `raw_market_data`, `ingestion_jobs`, `data_quality_reports`) and Alembic migration `1394639c2163_add_market_data_tables.py` (verified upgrade/downgrade/upgrade).
- Implemented normalization (`UTC`/`Asia/Kolkata`, `Decimal` precision), data-quality validation (OHLC, duplicates, gaps, zero-volume, missing OI/Greeks, outliers), idempotent upsert ingestion, and coverage reporting.
- Profiled `nse_fo_options_3yr/nifty_options_3yr_daily.csv`: `1,230,237` rows (`609,208` CE, `621,029` PE), `738` trading days (`2023-12-18` to `2026-12-16`), `187` expiries, `246` strikes, `520,004` (`42.27%`) zero-volume EOD rows, `0` missing OI, no intraday/bid-ask/Greeks.
- Added `/api/v1/market-data/*` endpoints and the React `MarketData` page.
- Verified `pytest -v` (`15 passed`), `vitest --run` (`2 passed`), `vite build` (`3.51s`), and live `/api/v1/market-data/providers/status` & `/coverage`.
- **Pending Live Gate:** Live FYERS authentication & small-sample PoC (`NIFTY`, `INDIAVIX`, 1 expired CE, 1 expired PE) remain unexecuted until `FYERS_CLIENT_ID` and `FYERS_ACCESS_TOKEN` are placed in local `backend/.env`.

---

## Phase 2.1 — Integration Fixes & Verification
**Date:** 2026-12-18  
**Status:** Code & Local Data Fixes Complete (Live FYERS Credentials Pending)

### Summary of Work
- Fixed `docker-compose.yml` to load `./backend/.env` instead of `./backend/.env.example`, and mounted `./historical:/data/historical:ro` and `./nse_fo_options_3yr:/data/options:ro`.
- Added PostgreSQL partial unique index `uq_ingestion_jobs_active_running` (`c6c298612b0e_add_partial_unique_index_for_running_.py`) for atomic concurrency control, proper `db.rollback()` on failures, `TRUNCATED` / `NO_DATA` statuses (no silent truncation), and `recover_stale_running_jobs()`.
- Added `daily_options_eod` validation policy (preserving zero-volume EOD settlement rows), date-range bounds checks, intraday session checks, conflicting duplicate checks, and per-Greek completeness counts.
- Implemented Parquet (`import_parquet_candles_to_db`) and NSE options CSV (`import_nse_options_csv_to_db`) importers; verified importing `NSEI_1d.parquet` (`1,452` rows) and `nifty_options_3yr_daily.csv` sample (`500` rows) into PostgreSQL.
- Implemented real async `FyersWebSocketManager` (`websockets`) and tick normalization.
- Regenerated `frontend/package-lock.json` on `node:20-slim` (glibc) and restored `npm ci` in `.github/workflows/ci.yml` (`npm ci && npm test -- --run && npm run build` verified).
- Verified `pytest -v` (`17 passed`), `vitest --run` (`2 passed`), `vite build`, and live `/api/v1/market-data/coverage`.

---

## Phase 3 — Historical Data Engineering (Closed)
**Date:** 2026-12-18  
**Status:** Complete & Verified (FYERS Live Integration Deferred)

### Summary of Work
- Added Phase 3 tables (`dataset_inventory`, `ingestion_checkpoints`, `quarantined_records`) and `quality_status` / `tradability_status` on `market_candles` (`d6efed7f8b2e_add_phase_3_tables_and_candle_status_.py`).
- Fixed Parquet `end_time` alignment (`5m` bar-start shift `-5 min` so `09:20` `end_time` maps to `09:15` start), intra-bar look-ahead leakage (`TIMEFRAME_CLOSE_OFFSET` in `HistoricalDataAccessService.get_candles`), PostgreSQL 65,535 bind-parameter batching in `CandleRepository.upsert_candles`, and `2026-01-15` NSE holiday.
- Audited all `129` local datasets (`7,041,964` source rows) and completed **full PostgreSQL import**:
  - All `128` Parquet files (`NSEI`, `INDIAVIX`, `10` sector indices, `114` NIFTY stocks): `5,811,721` imported (`92,139` `1d` + `5,719,582` `5m`) + `6` quarantined (`invalid_ohlc`) = `5,811,727` exact source rows.
  - Full `nifty_options_3yr_daily.csv` (`1,230,237` CE/PE daily rows): `1,230,237` imported (`1,229,737` inserted + `500` updated, `0` rejected, `520,004` zero-volume EOD settlement rows preserved with `tradability_status='NO_TRADES'`).
  - Aggregated `15m` (`59,894`) and `1h` (`16,760`, including `15:15–15:30 IST` session-end partial bars) for `NSE:NIFTY50-INDEX` and `NSE:INDIAVIX`.
  - Total in PostgreSQL: `35,532` instruments, `7,118,612` candles (`0` duplicate groups, `0` invalid OHLC, `0` invalid volume/OI, `0` invalid option contracts, `0` missing NIFTY sessions across `1d`/`5m`/`15m`/`1h`).
- Added `settlement_price` column, `source_checksum_sha256` resume verification, `uq_ingestion_checkpoints_active_running` concurrency lock (`6ad2b9acdb50`), missing OI `NULL` preservation, malformed-row quarantine, and point-in-time `as_of_timestamp` candle-close offset across all data access methods.
- Verified `pytest -v` (`23 passed`) and `vitest --run` (`2 passed`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`).

---

## Phase 4 — Technical Indicator Engine & Feature Engineering
**Date:** 2026-12-18  
**Status:** Complete & Verified (Awaiting Approval for Phase 5)

### Summary of Work
- Completed Phase 3 targeted corrections: `reconcile_non_regular_sessions` (`68` non-regular 5m bars marked `SUSPICIOUS`, `0` incomplete `15m`/`1h` buckets), exact per-session `5m` timestamp audit (`89,775 / 89,775` bars, `0` missing), atomic `batch_id` resume locking, and `EOD_PUBLICATION_DELAY` (`18:00 IST`).
- Implemented causal indicator engine (`backend/app/services/indicators/`): SMA-seeded EMA (`5,10,13,21,34,45`), SMA (`20,50,200`), Wilder ADX/DI & Supertrend, RSI/MACD/StochRSI/ROC/Momentum/Williams %R/CCI, Wilder ATR/Bollinger/Keltner/Rolling Std/time-aware HV, causal volume suite (unavailable on zero-volume spot indices), causal right-confirmed swings/BOS/CHoCH, previous-session PDH/PDL/PDC/CPR/Pivots & lower-TF ORH/ORL, `available_stock_universe_breadth`, and contextual time/expiry features.
- Added 6 Feature Store tables (`3c613f13511d_add_phase_4_feature_store_tables.py`), multi-timeframe `available_at` alignment, common date coverage enforcement, and incremental computation.
- Computed `259,108` historical feature rows across **NIFTY 50** & **India VIX** (`1d`, `1h`, `15m`, `5m`) with `0` infinities and `leakage_check_passed: true`.
- Recomputed all `259,108` rows under `feature_version="1.0.1"` with exact full-history incremental parity, real `verify_no_lookahead_leakage` checks, 5m-backed complete `OR15`/`OR30` (`candle_close_time`), causal `vol.cumsum() > 0` masking, and `EOD_PUBLICATION_DELAY` (`18:00 IST`) regression coverage.
- Verified `pytest -v` (`31 passed`), `vitest --run` (`3 passed`), and `vite build` (`4.25s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), and Phase 5 has not started.


## Phase 5 & 5.1 — Candlestick Pattern Recognition Engine (Offline)
- Implemented 23 deterministic candlestick pattern detectors (8 bullish, 8 bearish, 7 neutral) in `backend/app/services/patterns/` with strict YAML configuration (`configs/patterns/candlestick.yaml` `v1.0.0`) and Phase 4 `v1.0.1` context integration.
- Completed Phase 5.1 hardening: finite/timezone-aware candle validation, strict `extra="forbid"` YAML & registry validation, intraday session-boundary & missing-interval expiration policies, neutral breakout direction tracking, geometry vs. prior-trend separation, versioned context thresholds + staleness rejection, multi-cutoff quality audit + failure propagation, version-isolated DB uniqueness constraints, and pre-pagination `as_of_timestamp` filtering.
- Added Alembic migration `fcdc8afb4e13` (`pattern_definitions`, `detected_patterns`, `pattern_lifecycle_events`, `pattern_detection_jobs`, `pattern_quality_reports`).
- Executed NIFTY 50 (`NSE:NIFTY50-INDEX`) historical replay:
  - `5m`: `89,775` candles -> `112,821` detections (`307.62s`, `PASSED`, `0` duplicates, `0` missing values, `prefix_parity_passed=True`).
  - `15m`: `29,947` candles -> `36,675` detections (`114.08s`, `PASSED`, `0` duplicates, `0` missing values, `prefix_parity_passed=True`).
- Added SVG pattern markers, confirmation/invalidation levels, and timestamp-aligned chart loading to `PatternAnalysis.jsx` and `CandlestickChart.jsx`.
- Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS live integration remains deferred, and Phase 6 has not started.

### Technical Backlog (Post-Phase 5)
- Enforce staleness checks for higher-timeframe (`1h`, `1d`) and India VIX context features in addition to base-timeframe features.
- Track true dataset-version identity (source dataset checksum/snapshot version) end-to-end in `run_historical_pattern_replay` and `DetectedPattern.dataset_version`.
- Emit explicit end-of-session `EXPIRED` lifecycle events at NSE market close (`15:30 IST`) even when no subsequent trading day candle is scanned.
- Expand end-to-end PostgreSQL `as_of_timestamp` API leakage regression tests covering `GET /api/v1/patterns/history`, `/active`, and `/{pattern_id}`.

## Phase 6 — Market Structure, Price Action & Intraday Setup Engine (Offline)
- Implemented 17 causal Market Structure concepts in `backend/app/services/market_structure/` and 15 Intraday Research Setups + lifecycle state machine in `backend/app/services/intraday_setups/`, configured via `configs/market_structure.yaml` (`v1.0.0`) and `configs/intraday_setups.yaml` (`v1.0.0`).
- Resolved Phase 5 technical backlog items: enforced higher-timeframe (`1h`, `1d`) & India VIX context staleness checks, tracked dataset snapshot identity (`dataset_version`), prevented future `breakout_direction` leakage, and enforced session-boundary expiration.
- Generated and applied Alembic migration `9e977ad178a7` for all 11 Phase 6 PostgreSQL tables.
- Executed NIFTY 50 (`NSE:NIFTY50-INDEX`) historical replay across all 4 timeframes (`quality_audit_status="PASSED"`, `prefix_parity_passed=True`, `0` duplicates, `0` timestamp violations):
  - `1d`: `1,452` candles -> `377` swings, `983` events, `557` zones, `0` setups (`3.65s`, `254.39 MB`).
  - `1h`: `8,380` candles -> `780` swings, `7,871` events, `2,526` zones, `2,282` setups (`19.66s`, `376.70 MB`).
  - `15m`: `29,947` candles -> `6,486` swings, `32,471` events, `9,412` zones, `138,995` setups (`211.84s`, `958.86 MB`; includes `59,894` `UNAVAILABLE` VWAP detections due to zero spot volume).
  - `5m`: `89,775` candles -> `22,558` swings, `97,406` events, `28,697` zones, `387,032` setups (`608.44s`, `2,380.14 MB`; includes `179,550` `UNAVAILABLE` VWAP detections due to zero spot volume).
- Added `/api/v1/structure/*`, `/api/v1/setups/*`, and frontend `/structure` (`MarketStructure.jsx`) with overlay toggles and chart alignment.
- Verified `pytest -v` (`57 passed`), `vitest --run` (`4 test files, 5 tests passed`), and `vite build` (`4.22s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS live integration remains deferred, and Phase 7 has not started.

## Phase 6.1 — Market Structure & Intraday Setup Correctness (`v1.0.1`)
- Bumped `configs/market_structure.yaml` and `configs/intraday_setups.yaml` to `version: "1.0.1"` with startup `REQUIRED_SETUP_PARAMS` validation, preserving `v1.0.0` records in PostgreSQL.
- Enforced exact consecutive candle intervals in `swings.py`, subsequent `TOUCHED` zone events & point-in-time `touch_count` reconstruction in `zone_lifecycle.py` / `repositories/phase6.py` / `structure.py`, `required_data` enforcement across all 15 setups, episode deduplication (`OPENING_RANGE_BREAKOUT`, `GAP_FILL`, `BREAKOUT_RETEST`, `FALSE_BREAKOUT`), `BREAKOUT_RETEST` lookback/session/invalidation checks, explicit `15:30 IST` session-close `EXPIRED` events, content-sensitive `dataset_version` hashing, full-dataset multi-cutoff prefix-parity audit, and atomic rollback on quality audit failure.
- Recomputed NIFTY 50 (`NSE:NIFTY50-INDEX`) `v1.0.1` across all 4 timeframes (`quality_audit_status="PASSED"`, `prefix_parity_passed=True`, `0` duplicates, `0` timestamp violations):
  - `1d`: `1,452` candles -> `377` swings, `983` events, `557` zones, `0` setups (`3.90s`, `254.64 MB`).
  - `1h`: `8,380` candles -> `780` swings, `7,871` events, `2,526` zones, `2,282` setups (`20.19s`, `378.52 MB`).
  - `15m`: `29,947` candles -> `6,485` swings, `32,466` events, `9,412` zones, `102,426` setups (`178.89s`, `1,055.54 MB`; `0` pending at session close).
  - `5m`: `89,775` candles -> `22,558` swings, `97,406` events, `28,697` zones, `272,468` setups (`523.82s`, `2,649.89 MB`; `0` pending at session close).
- Verified `pytest -v` (`64 passed`), `vitest --run` (`4 test files, 5 tests passed`), and `vite build` (`3.53s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS live integration remains deferred, and Phase 7 has not started.

## Phase 7 — Chart Pattern Recognition Engine (Offline, `v1.0.0`)
- Implemented 18 deterministic, causal chart pattern detectors (8 reversals, 7 continuation, 3 advanced) in `backend/app/services/chart_patterns/` consuming Phase 6 `v1.0.1` confirmed swings, Phase 4 `v1.0.1` indicators, and Phase 5 `v1.0.0` patterns, configured via `configs/chart_patterns.yaml` (`v1.0.0`).
- Generated and applied Alembic migration `1bad266e80a5` for all 7 Phase 7 PostgreSQL tables.
- Executed NIFTY 50 (`NSE:NIFTY50-INDEX`) historical replay across all 4 timeframes (`quality_audit_status="PASSED"`, `prefix_parity_passed=True`, `0` duplicates, `0` timestamp violations):
  - `1d`: `1,452` candles -> `548` patterns (`CONFIRMED` 318, `EXPIRED` 72, `INVALIDATED` 158; `4.09s`, `236.45 MB`).
  - `1h`: `8,380` candles -> `1,183` patterns across all 18 pattern types (`CONFIRMED` 725, `EXPIRED` 123, `INVALIDATED` 335; `22.58s`, `246.17 MB`).
  - `15m`: `29,947` candles -> `14,933` patterns (`CONFIRMED` 9,640, `EXPIRED` 1,515, `INVALIDATED` 3,777, `PENDING_CONFIRMATION` 1; `67.88s`, `794.29 MB`).
  - `5m`: `89,775` candles -> `3,292` Flag patterns (`CONFIRMED` 1,811, `EXPIRED` 45, `INVALIDATED` 1,436; `45.12s`, `1,730.11 MB`).
- Added `/api/v1/chart-patterns/*` and frontend `/chart-patterns` (`ChartPatterns.jsx`).
- Verified `pytest -v` (`73 passed`), `vitest --run` (`5 test files, 6 tests passed`), and `vite build` (`4.40s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS live integration remains deferred, and Phase 8 has not started.

## Phase 7.1 — Chart Pattern Correctness & Lifecycle Validation (`v1.0.1`)
- Bumped `configs/chart_patterns.yaml` to `version: "1.0.1"` (preserving `v1.0.0` records in PostgreSQL) and added `REQUIRED_CHART_PATTERN_PARAMS` validation for all 18 detectors in `configuration.py`.
- Fixed direction-aware breakout & retest boundaries in `confirmation.py` so neutral patterns persist the actual broken boundary and `breakout_direction` and never confirm retests on inside-range recoveries.
- Added apex/crossed-boundary expiration in `lifecycle.py`, stale-before-`available_at` rejection in `engine.py`, mandatory finite positive ATR validation in `confirmation.py`, NSE calendar-aware continuity in `swing_sequences.py`, `RETEST_EXPIRED` enforcement, `15:30 IST` session-close expiration, and full `as_of_timestamp` lifecycle reconstruction in `repositories/chart_patterns.py` & `api/v1/chart_patterns.py`.
- Strengthened prior-trend context, flag parallelism/width, cup-handle right-rim chronology, and Diamond Top/Bottom distinction; isolated upstream Phase 6 swing snapshots and expanded `quality.py` prefix parity with atomic rollback & job cancellation support.
- Updated `ChartPatterns.jsx` (all 18 patterns, `as_of_timestamp` selector) and `CandlestickChart.jsx` (sloped trendlines/necklines and breakout markers).
- Recomputed NIFTY 50 (`NSE:NIFTY50-INDEX`) `v1.0.1` across all 4 timeframes (`quality_audit_status="PASSED"`, `prefix_parity_passed=True`, `0` duplicates, `0` timestamp violations):
  - `1d`: `1,452` candles -> `354` patterns (`3.73s`, `226.77 MB`).
  - `1h`: `8,380` candles -> `737` patterns (`25.43s`, `236.61 MB`).
  - `15m`: `29,947` candles -> `9,366` patterns (`29.57s`, `747.05 MB`).
  - `5m`: `89,775` candles -> `1,705` patterns (`40.45s`, `1,714.47 MB`).
  - Total `v1.0.1`: `12,162` patterns (`CONFIRMED` `6,965`, `INVALIDATED` `3,505`, `EXPIRED` `1,691`, `PENDING_CONFIRMATION` `1`; retests: `RETEST_CONFIRMED` `3,370`, `RETEST_EXPIRED` `2,952`, `RETEST_FAILED` `637`, `RETEST_PENDING` `6`, `NONE` `5,197`).
- Verified `pytest -v` (`81 passed`), `vitest --run` (`5 test files, 6 tests passed`), and `vite build` (`4.78s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS live integration remains deferred, and Phase 8 has not started.
- Applied Phase 7.1 API correctness patch: defaulted `/active`, `/history`, `/statistics`, and frontend requests to `pattern_version="1.0.1"`, fixed `as_of_timestamp` `invalidation_level` reconstruction for bearish-breakout neutral patterns in `reconstruct_as_of()` / `_serialize_cp()`, added `as_of_timestamp` support to `/statistics`, added final pre-publish cancellation check in `historical_replay.py`, and added API/frontend regression tests (`pytest -v`: `82 passed`, `vitest --run`: `5 files / 6 tests passed`, `vite build`: `4.45s`).

## Phase 8 — Options Chain Analysis & Contract Selection Engine (Offline, `v1.0.0`)
- Implemented Phase 8 options chain reconstruction, OI/buildup, PCR, Max Pain, BSM IV & Greeks, liquidity separation, hard-gate contract eligibility, and research ranking in `backend/app/services/options/`, configured via `configs/options_analysis.yaml` and `configs/contract_selection.yaml` (`v1.0.0`).
- Generated and applied Alembic migration `3f0ae0b7447a` (`instrument_master_history`, `option_chain_snapshots`, `option_quotes`, `option_chain_analysis`, `option_contract_derived_metrics`, `contract_selection_runs`, `contract_selection_candidates`, `options_computation_jobs`, `options_quality_reports`), reusing existing `1,230,237` raw `market_candles` rows without duplicating OHLCV.
- Executed full NIFTY historical EOD replay (`738` sessions, `2023-12-18` to `2026-12-16`, enforcing NIFTY spot overlap through `2026-11-09` and `18:00 IST` EOD availability):
  - `1,230,237` contracts processed -> `13,284` expiry snapshots (`831` `COMPLETE`, `8,469` `PARTIAL`, `0` duplicates, `0` timestamp violations, `quality_audit_status="PASSED"`).
  - Derived coverage: `591,223` IV/Greeks rows, `637,328` OI-change rows, `8,071` PCR snapshots, `8,072` Max Pain snapshots.
  - Benchmark: `523.56s`, `155.44 MB` peak backend RAM, `125.42 MB` PostgreSQL storage delta.
- Added `/api/v1/options/*` endpoints and frontend `/options` (`OptionsChain.jsx`) with missing-data `N/A` states, ATM highlighting, and research-only screening (`execution_authorized=false`, `confidence_probability=null`).
- Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS live integration remains deferred, and Phase 9 has not started.

## Phase 8.1 — Options Chain Correctness (`v1.0.1`)
- Bumped `configs/options_analysis.yaml` and `configs/contract_selection.yaml` to `version: "1.0.1"`, moved ranking normalization constants & `atm_max_distance_pct` into versioned config, and preserved `v1.0.0` records in PostgreSQL.
- Preserved all `520,004` zero-volume EOD settlement rows (`open=high=low=0`, `tradability_status='NO_TRADES'`) in `chain_validation.py` for OI, PCR, Max Pain, concentration, and OI change while keeping `last_traded_price`, IV, Greeks, and traded-premium eligibility `null`/blocked.
- Enforced expiry & DTE against `decision_timestamp`, NSE-calendar `max_eod_lagged_sessions` staleness in `historical_access.py`, multi-expiry evaluation (`select_best_across_snapshots`), `None` for missing-side near-ATM PCR, overlapping strike-set PCR change, strict positive bid/ask quantities in live mode, conflicting duplicate rejection, and content-sensitive `dataset_version` hashing (`pg_opt_ddd3fa95cde0`).
- Recomputed NIFTY `v1.0.1` (`738` sessions, `1,230,237` contracts, `13,284` snapshots):
  - `COMPLETE`: `11,141` (vs `831` in `v1.0.0`), `PARTIAL`: `2,143` (`0` `UNKNOWN`/`UNAVAILABLE`), `dup=0`, `ts_viol=0`, `quality_audit_status="PASSED"`.
  - Derived coverage: `1,230,237` metric rows, `591,223` IV/Greeks rows, `1,194,642` OI-change rows (vs `637,328`), `10,195` PCR snapshots (vs `8,071`), `13,284` Max Pain snapshots (vs `8,072`).
  - Benchmark: `885.74s`, `169.88 MB` peak RAM, `379.77 MB` PostgreSQL storage delta.
- Verified `pytest -v` (`96 passed`), `vitest --run` (`6 test files, 7 tests passed`), and `vite build` (`5.57s`).

## Phase 9 — Volatility, News & Event Intelligence Engine (Offline, `v1.0.0`)
- Implemented Phase 9 modules in `backend/app/services/{volatility,news,events,market_context}/` configured via `configs/{volatility,news,events,market_context}.yaml` (`v1.0.0`), consuming Phase 4 `v1.0.1` features and Phase 8.1 `v1.0.1` options analytics.
- Generated and applied Alembic migration `4bd51af7224b` for 13 Phase 9 PostgreSQL tables.
- Executed historical NIFTY + India VIX volatility & market-context replay across all 4 timeframes (`quality_audit_status="PASSED"`, `0` duplicates, `0` timestamp violations, `0` non-finite values; `db_delta_mb=443.14 MB`):
  - `1d`: `1,452` snapshots, `177` regime events, `567` IV/RV (`0.79s`, `136.46 MB`).
  - `1h`: `8,380` snapshots, `773` regime events (`2.88s`, `276.79 MB`).
  - `15m`: `29,947` snapshots, `2,541` regime events, `2,820` IV/RV (`19.72s`, `725.45 MB`).
  - `5m`: `89,775` snapshots, `5,815` regime events, `31,020` IV/RV (`258.78s`, `1,963.52 MB`).
- News & Economic Events infrastructure implemented with honest `HISTORICAL_NEWS_UNAVAILABLE` and `ECONOMIC_EVENT_COVERAGE_UNKNOWN` statuses (no fabricated historical articles or events).
- Added `/api/v1/{volatility,news,events,market-context}/*` endpoints and frontend `/intelligence` (`MarketIntelligence.jsx`).
- Verified `pytest -v` (`103 passed`), `vitest --run` (`7 test files, 8 tests passed`), and `vite build` (`5.35s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS deferred, and Phase 10 has not started.

## Phase 9.1 — Volatility, VIX, IV Provenance & Event Safeguards (`v1.0.1`)
- Bumped `configs/{volatility,news,events,market_context}.yaml` to `version: "1.0.1"` (preserving `v1.0.0` outputs in PostgreSQL) and moved VIX trend/expansion & percentile divergence thresholds into `VolatilityConfig`.
- Fixed 1H realized-volatility warm-up in `realized_volatility.py` & `engine.py` using a rolling `deque` of valid same-session uniform-duration returns (`1h` `rv_avail` jumped from `0` to `8,354` / `8,380`, `5m` runtime dropped from `258.78s` to `50.56s`).
- Fixed `vix_analysis.py` & `regime_classifier.py`: excluded stale VIX from regime classification, used `09:15 IST` session-open VIX for intraday change, and aligned NIFTY/VIX return pairs by exact timestamp before correlation.
- Fixed `expected_move.py` & `historical_replay.py`: filtered expired options against `as_of_ts`, preserved original Phase 8.1 valuation `reference_spot`, added maturity-bucketed (`WEEKLY_NEAR`, `WEEKLY_NEXT`, `MONTHLY`, `LONG`) IV percentile/rank, isolated upstream Phase 8.1 `dataset_version`, and included full OHLC/VIX/options inputs in the content-sensitive `dataset_version` hash.
- Fixed `news/normalization.py` (requires explicit `available_at`/`first_observed_at`), `events/event_risk.py` (unverified calendar always returns `UNKNOWN` risk), and `api/v1/news_events.py` (as-of reconstruction of `NewsArticleVersion` & `EconomicEventVersion`).
- Recomputed NIFTY `v1.0.1` (`quality_audit_status="PASSED"`, `0` duplicates, `0` timestamp violations, `0` non-finite values; `db_delta_mb=468.43 MB`):
  - `1d`: `1,452` snaps, `rv_avail=1,432` (20 warmup), `iv_rv=718`, `161` regime events (`0.87s`, `135.88 MB`).
  - `1h`: `8,380` snaps, `rv_avail=8,354` (26 warmup), `iv_rv=4,992`, `477` regime events (`3.47s`, `279.37 MB`).
  - `15m`: `29,947` snaps, `rv_avail=29,927` (20 warmup), `iv_rv=17,847`, `1,626` regime events (`14.38s`, `722.29 MB`).
  - `5m`: `89,775` snaps, `rv_avail=89,755` (20 warmup), `iv_rv=53,475`, `4,217` regime events (`50.56s`, `1,943.48 MB`).
- Verified `pytest -v` (`107 passed`), `vitest --run` (`7 test files, 8 tests passed`), and `vite build` (`5.97s`).


## Phase 10 — Rule-Based Strategy Engine (`v1.0.0`)
- Implemented Phase 10 modules in `backend/app/services/strategies/` configured via `configs/strategies.yaml` (`version: "1.0.0"`), consuming pinned upstream outputs (`features=1.0.1`, `candlestick_patterns=1.0.0`, `market_structure=1.0.1`, `intraday_setups=1.0.1`, `chart_patterns=1.0.1`, `options_analysis=1.0.1`, `volatility=1.0.1`).
- Generated and applied Alembic migration `fffb4d37dfb7` for 5 Phase 10 PostgreSQL tables (`strategy_definitions`, `strategy_signals`, `strategy_signal_lifecycle_events`, `strategy_computation_jobs`, `strategy_quality_reports`).
- Executed full NIFTY `5m` historical strategy replay (`job_id=3`, `job_status="COMPLETED"`, `processed_bars=89,775`):
  - `signals_generated=20,521` (`BUY_CE=10,988`, `BUY_PE=9,533`), with all 9 strategies active (`OPENING_RANGE_BREAKOUT`: `312 CE / 280 PE`, `PDH_PDL_BREAKOUT`: `266 CE / 137 PE`, `BREAKOUT_RETEST`: `21 CE / 9 PE`, `TREND_PULLBACK`: `2,026 CE / 1,269 PE`, `FALSE_BREAKOUT_REVERSAL`: `3,713 CE / 2,840 PE`, `CHART_PATTERN_BREAKOUT`: `2,114 CE / 1,552 PE`, `GAP_FADE_OR_CONTINUATION`: `1,098 CE / 1,692 PE`, `CPR_PIVOT_REACTION`: `1,335 CE / 1,677 PE`, `RANGE_BREAKOUT`: `103 CE / 77 PE`).
  - `quality_audit_status="PASSED"` (`duplicate_signals=0`, `timestamp_violations=0`, `missing_evidence_count=0`).
  - Benchmark: `90.48s`, `1,281.03 MB` traced peak memory (`4,102.46 MB` RSS), `25.75 MB` PostgreSQL storage delta.
- Added `/api/v1/strategies/*` endpoints and frontend `/strategies` (`StrategyEngine.jsx`) with `execution_authorized=false` and `confidence_probability=null`.
- Verified `pytest -v` (`114 passed` in `45.29s`), `vitest --run` (`8 test files, 9 tests passed`), and `vite build` (`5.61s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS deferred, and Phase 11 has not started.


## Phase 10.1 — Correctness Patch (`v1.0.1`)
- Bumped strategy version to `1.0.1` in `configs/strategies.yaml` (preserving `1.0.0` records in PostgreSQL) and added Alembic migration `5c40291b541b` for `strategy_decision_ledger` and episode/profile fields.
- Added source episode deduplication (`source_episode_key` from `DetectedSetup.id` / `DetectedChartPattern.pattern_uid`), mandatory `1d` + `1h` + `5m` + fresh `MarketContextSnapshot` gates, separate `BULLISH`/`BEARISH` evaluation inside each strategy, `15:30 IST` session-close cutoff & missing-final-candle expiration, and full per-bar `StrategyDecisionLedger` recording.
- Pinned every upstream dataset identity separately by module and timeframe (`features_1d`, `features_1h`, `features_5m`, `structure_1d`, `structure_1h`, `setups_15m`, `chart_patterns_15m`, `chart_patterns_1h`, `candlestick_5m`, `volatility_5m`, `options_eod`).
- Recomputed NIFTY `v1.0.1` across `89,775` 5M bars (`quality_audit_status="PASSED"`, `0` duplicates, `0` duplicate source episodes, `0` timestamp/session-close violations, `100%` decision reconciliation):
  - `SPOT_RESEARCH_BASELINE` (`job_id=5`): `16,897` unique signals (`BUY_CE=8,899`, `BUY_PE=7,998`, `NO_TRADE=72,878`, `duplicate_episode_suppressions=95,358`, `506.66s`, `3,957.93 MB` peak RSS).
  - `DERIVATIVES_ENRICHED_RESEARCH` (`job_id=6`): `9,992` unique signals (`BUY_CE=5,171`, `BUY_PE=4,821`, `NO_TRADE=79,783`, `duplicate_episode_suppressions=57,908`, `390.64s`, `3,961.40 MB` peak RSS, `options_eod="pg_opt_ddd3fa95cde0"`).
  - `LIVE_EXECUTION_REQUIRED`: disabled/unavailable while FYERS is deferred.
  - Storage delta (both profiles + `179,550` ledger rows): `115.61 MB`, `1,252.28 MB` traced peak memory.
- Verified `pytest -v` (`119 passed` in `43.50s`), `vitest --run` (`8 test files, 9 tests passed`), and `vite build` (`6.45s`).


## Phase 10.2 — Higher-Timeframe Feature Selection, Provenance & Audit Enforcement (`v1.0.2`)
- Bumped strategy version to `1.0.2` in `configs/strategies.yaml` (preserving `1.0.0` and `1.0.1` outputs in PostgreSQL) and updated API/frontend defaults to `1.0.2`.
- Fixed 1H feature loading in `historical_replay.py` to include both `agg_5m_to_1h` (`7,182`) and `agg_5m_to_1h_session_end` (`1,198`), covering all `8,380` 1H candles (`100%`).
- Strengthened `data_quality_filters.py` to reject future-available, `INVALID`, stale (calendar-aware `1d`/`1h`/`5m` and derivatives lag), and incomplete mandatory inputs, plus unrecognized/disabled research profiles.
- Fixed lagged EOD derivatives selection (`DERIVATIVES_ENRICHED_RESEARCH`) to filter expired contracts against decision date, select nearest unexpired expiry deterministically, and require valid `pcr_oi` and `atm_iv`.
- Fixed cross-strategy overlapping opportunity deduplication (`consumed_episode_keys` merged across same-direction strategies in `conflict_resolution.py` and consumed together in `engine.py`).
- Fixed missing-final-candle session-close expiration (`lifecycle.py` & `api/v1/strategies.py`) to expire at the exact `15:30 IST` cutoff on the signal's session date.
- Made `audit_strategy_quality` enforceable (detects duplicate ledger timestamps, missing `source_episode_key`, signal-ledger mismatches, duplicate grouped opportunities, and session-close violations; rolls back and marks job `FAILED` if audit fails).
- Recomputed NIFTY `v1.0.2` (`quality_audit_status="PASSED"`, `0` violations/duplicates/mismatches, `decision_reconciliation_passed=true`, `pg_delta_mb=150.77 MB`):
  - `SPOT_RESEARCH_BASELINE` (`job_id=7`): `89,775` bars → `15,097` signals (`BUY_CE=7,941`, `BUY_PE=7,156`, `NO_TRADE=74,678`), `23,070` unique source episodes consumed, `166,658` duplicate episode suppressions (`106.33s`, `1,874.69 MB` peak RSS).
  - `DERIVATIVES_ENRICHED_RESEARCH` (`job_id=8`): `89,775` bars → `8,916` signals (`BUY_CE=4,603`, `BUY_PE=4,313`, `NO_TRADE=80,859`), `13,359` unique source episodes consumed, `98,617` duplicate episode suppressions (`77.82s`, `1,874.69 MB` peak RSS).
- Verified `pytest -v` (`124 passed` in `39.91s`), `vitest --run` (`8 test files, 9 tests passed`), and `vite build` (`6.74s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS deferred, and Phase 11 has not started.


## Phase 10.3 — Setup Confirmation Availability & 1H Freshness Hotfix (`v1.0.3`)
- Bumped strategy version to `1.0.3` in `configs/strategies.yaml` (preserving `1.0.0`, `1.0.1`, and `1.0.2` outputs in PostgreSQL) and updated API/frontend defaults to `1.0.3`.
- Fixed premature setup confirmation leakage in `historical_replay.py` (`func.greatest(DetectedSetup.available_at, DetectedSetup.confirmed_at)`) and `evaluators.py` (`available_at <= as_of` and `confirmed_at <= as_of`), preserving both timestamps separately.
- Fixed previous-session 1H freshness check in `data_quality_filters.py` (`as_of_ist.time() >= time(10, 20)` instead of separate hour/minute checks).
- Added regression tests (`test_setup_confirmation_leakage_blocked_before_confirmed_at` and `test_previous_session_1h_freshness_cutoffs` covering `10:15`, `10:20`, `11:00`, and `14:05 IST`).
- Recomputed NIFTY `v1.0.3` (`quality_audit_status="PASSED"`, `decision_reconciliation_passed=true`, `pg_delta_mb=151.41 MB`):
  - `SPOT_RESEARCH_BASELINE` (`job_id=9`): `89,775` bars → `15,013` signals (`BUY_CE=7,908`, `BUY_PE=7,105`, `NO_TRADE=74,762`), `108.76s`, `1,886.38 MB` peak RSS.
  - `DERIVATIVES_ENRICHED_RESEARCH` (`job_id=10`): `89,775` bars → `8,876` signals (`BUY_CE=4,592`, `BUY_PE=4,284`, `NO_TRADE=80,899`), `81.89s`, `1,886.38 MB` peak RSS.
- Verified `pytest -v` (`126 passed` in `55.70s`), `vitest --run` (`8 test files, 9 tests passed`), and `vite build` (`7.07s`). Live trading remains disabled (`LIVE_TRADING_ENABLED=false`), FYERS deferred, and Phase 11 has not started.


## Phase 11A — ML Dataset Preparation, Labeling, Export & Colab Readiness (`v1.0.0`)
- Created `configs/ml.yaml` (`version: "1.0.0"`, `dataset_version: "dataset_v1.0.0"`), strict Pydantic config/schemas (`backend/app/services/ml/{configuration,schemas,profiles,feature_registry,point_in_time}.py`), `8` modular feature extractors (`backend/app/services/ml/features/*`), `3` label modules (`backend/app/services/ml/labels/*`), and dataset/export pipeline (`backend/app/services/ml/datasets/*`).
- Created `11` Phase 11 PostgreSQL tables in `backend/app/models/ml.py` via Alembic migration `1463d2e29101`.
- Exported immutable Parquet datasets (`data/ml_exports/dataset_v1.0.0/`) with `quality_status="PASSED"` and `leakage_status="PASSED"` (`0` violations):
  - `SPOT_RESEARCH_BASELINE 15m` (`dataset_id=5`, `95` features): `85,717` accepted / `4,058` rejected (`train=51,373`, `val=12,882`, `cal=8,562`, `test=12,882`, `28.28s`, `2,462.49 MB` peak RSS).
  - `SPOT_RESEARCH_BASELINE 30m` (`dataset_id=6`, `95` features): `82,144` accepted / `7,631` rejected (`33.57s`, `2,432.75 MB` peak RSS).
  - `SPOT_RESEARCH_BASELINE 60m` (`dataset_id=7`, `95` features): `74,998` accepted / `14,777` rejected (`29.82s`, `2,372.07 MB` peak RSS).
  - `DERIVATIVES_ENRICHED_RESEARCH 15m` (`dataset_id=8`, `104` features): `51,264` accepted / `38,511` rejected (`train=30,744`, `val=7,698`, `cal=5,106`, `test=7,698`, `25.32s`, `2,219.68 MB` peak RSS).
- Created Phase 11B `training/` modules + `9` Google Colab notebooks (`notebooks/01..09`) and Phase 11C registry/inference/monitoring scaffolds, `/api/v1/ml/*` endpoints, and `/ml` React page (`NOT TRAINED` state).
- Verified `pytest -v` (`131 passed` in `45.69s`), `vitest --run` (`9 test files, 10 tests passed`), and `vite build`. Local full model training not executed (awaiting Phase 11A dataset approval for Colab); `LIVE_TRADING_ENABLED=false`, FYERS deferred, Phase 12 not started.


## Phase 11A.1 — Lifecycle Leakage Fix, Feature Corrections & Immutable Colab Datasets (`v1.0.1`)
- Bumped `configs/ml.yaml` to `version: "1.0.1"`, `feature_schema_version: "1.0.1"`, `dataset_version: "dataset_v1.0.1"` (preserving `dataset_v1.0.0` exports).
- Fixed future chart-pattern retest leakage in `point_in_time.py` and `features/patterns.py` by reconstructing `retest_confirmed_at` exclusively from `ChartPatternLifecycleEvent` (never reading terminal `DetectedChartPattern.retest_status`).
- Fixed BOS/CHoCH encoding in `features/structure.py` to support numeric `1`, `-1`, `0` events, and populated `vix_intraday_change_pct` from `VolatilitySnapshot.vix_pct_change`.
- Added `15m` technical features (`htf_15m_ema_ribbon`, `htf_15m_supertrend`, `htf_15m_rsi_14`, `htf_15m_adx_14`), `15m`/`1h`/`1d` freshness checks, and consecutive-interval checks for `ret_k_5m`.
- Made exports atomic and content-hashed into immutable directories (`data/ml_exports/dataset_v1.0.1/<horizon>/<profile>_<hash8>/`), added split reconciliation and empty-split leakage failure checks, and recorded real git commit (`b7543bd`).
- Exported all 4 `dataset_v1.0.1` datasets (`quality_status="PASSED"`, `leakage_status="PASSED"`, `reconciliation_passed=true`, only `vwap_available_flag` constant):
  - `Spot 15m` (`99` features): `83,337` accepted / `6,438` rejected (`train=49,947`, `val=12,524`, `cal=8,324`, `test=12,524`, `df55895b69be48f8458ea085`).
  - `Spot 30m` (`99` features): `79,764` accepted / `10,011` rejected (`2715a26e3ea5f792b34eb4fb`).
  - `Spot 60m` (`99` features): `72,618` accepted / `17,157` rejected (`666b1377cfe71cc4f4afbfc9`).
  - `Derivatives 15m` (`108` features): `49,840` accepted / `39,935` rejected (`train=29,890`, `val=7,484`, `cal=4,964`, `test=7,484`, `52e1a21d361965460c66560b`).
- Strengthened `notebooks/nifty_options_ai_phase11_colab_training.ipynb` (strict test holdout isolation, bounded hyperparameter search, multi-model walk-forward validation, ECE & acceptance criteria enforcement, Drive checkpoints) and packaged `nifty_ml_colab_bundle.zip`.
- Verified `pytest -v` (`134 passed` in `48.28s`), `vitest --run` (`9 test files, 10 tests passed`), and `vite build` (`5.12s`).


## Phase 11B.10A — Directional Feature Engineering & Dataset Preparation (`dataset_v1.1.0`)
- Audited PostgreSQL & historical Parquet datasets (`INDEX: 7`, `EQUITY: 57`, `OPTION: 35,468`): confirmed `57` equities with `~89,841–89,842` valid 5M candles and genuine non-zero volume (`vol > 0`), `5` NSE sector indices (`NIFTY_AUTO`, `NIFTY_BANK`, `NIFTY_FMCG`, `NIFTY_IT`, `NIFTY_METAL`) with `89,834` valid 5M candles each, and no effective-dated NIFTY 50 constituent membership table (breadth explicitly labeled `available-stock-universe breadth`).
- Implemented `+49` non-duplicate causal features across 3 new modules (`backend/app/services/ml/features/breadth.py`, `sector.py`, `directional.py`) and registered them in `feature_registry.py` (`148` spot directional features, `157` derivatives directional features).
- Updated `configs/ml.yaml` (`version: "1.1.0"`, `feature_schema_version: "1.1.0"`, `dataset_version: "dataset_v1.1.0"`), `configuration.py`, `point_in_time.py`, `datasets/builder.py`, `datasets/quality.py` (added `|r| >= 0.95` redundancy & non-holdout split stability checks), and `scripts/export_ml_dataset.py` while preserving all `dataset_v1.0.0` and `dataset_v1.0.1` exports.
- Exported `6` immutable `dataset_v1.1.0` Parquet datasets (`SPOT_RESEARCH_BASELINE` 15m/30m, `SPOT_DIRECTIONAL_ENRICHED_RESEARCH` 15m/30m, `DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH` 15m/30m) — all `quality_status="PASSED"` and `leakage_status="PASSED"` (`0` violations).
- Created `docs/ML_DIRECTIONAL_FEATURES_11B10A.md` and `backend/tests/test_phase11_phase11b10a_directional_features.py`.
- Verified `pytest -v` (`139 passed` in `38.39s`), `vitest --run` (`9 test files, 10 tests passed`), and `vite build` (`5.37s`). No model training executed; `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `model_status="NOT_TRAINED"`, FYERS deferred.


## Phase 11B.10A.1 — Directional Feature Correctness Patch & Ablation Bundle (`dataset_v1.1.1`)
- Enforced explicit regular-session NSE calendar filtering (`is_nse_trading_day` + `09:15–15:25` IST) and deterministic duplicate/conflict resolution (`build_regular_5m_close_matrix`) across equity (`16,701` excluded), sector (`1,465` excluded), and India VIX (`225` excluded) 5M inputs.
- Fixed `dir_vix_nifty_divergence_5m` to compare genuine timestamp-aligned same-session 5M NIFTY and India VIX returns; enforced consecutive intermediate-candle availability for 15m/30m breadth/sector returns and 3-bar directional body pressure; recorded directional source hashes, timestamps, and availability in `max_source_available_at` and manifests.
- Restricted redundancy correlation auditing strictly to `splits["train"]` (`compute_train_redundancy_report`) and marked `holdout_status="INDEPENDENT_HOLDOUT_PENDING"`.
- Preserved `dataset_v1.1.0` and exported `6` `dataset_v1.1.1` Parquet datasets (`SPOT_RESEARCH_BASELINE`, `SPOT_DIRECTIONAL_ENRICHED_RESEARCH`, `DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH` for `15m` and `30m`), verifying 100% matched `decision_timestamp`, `movement_label`, and `forward_return` parity across all splits.
- Created `notebooks/nifty_options_ai_directional_ablation.ipynb` and packaged `nifty_ml_directional_colab_bundle.zip`.
- Verified `pytest -v` (`141 passed` in `57.64s`), `vitest --run` (`9 test files, 10 tests passed`), and `vite build` (`6.30s`).
- Verified all 6 `dataset_v1.1.1` exports (`60/60` SHA-256 checksums, `spot_close > 0` & finite, `0` off-grid 5m times, and 100% matched 99-feature baseline parity across `15m` & `30m`). Finalized `notebooks/nifty_options_ai_directional_ablation.ipynb` (pinned UIDs, unweighted LR baseline + separate class-weighted evaluation, 3 expanding purged/embargoed folds, horizon & spot-vs-derivatives matched comparisons, probability matrix validation, Brier/ECE/AP/coverage metrics, `nifty_ml_directional_research_results.zip` export, `INDEPENDENT_HOLDOUT_PENDING`).

## Phase 11B.11 — Movement Probability Model Research Finalization (Notebook & Protocol)
- Fixed derivatives matched-split alignment in `notebooks/nifty_options_ai_directional_ablation.ipynb` by aligning `s_pool` (`train + validation + calibration`) directly to `d_tr` and `d_va` timestamps with assertions.
- Created `notebooks/nifty_options_ai_movement_finalization.ipynb` comparing multiclass `P(UP) + P(DOWN)` vs binary Logistic Regression `P(MOVE)` across `top20_baseline` (20), `full_99_baseline_control` (99), `compact_48_sector_enriched` (48), and `challenger_148_all_enriched` (148) on identical 3 purged+embargoed expanding folds, generating strictly out-of-fold (`oof_movement_predictions.parquet`) predictions, movement-specific sigmoid calibration, and `RESEARCH_ONLY` artifact export (`nifty_ml_11b11_research_candidates.zip`).
- Created `docs/ML_MOVEMENT_FINALIZATION_11B11.md` defining the frozen post-`2026-11-09` independent holdout collection & evaluation plan (`INDEPENDENT_HOLDOUT_PENDING`).
- Added `backend/tests/test_phase11_phase11b11_movement_finalization.py` and verified Phase 11 tests (`16/16` passed). No local training executed; `LIVE_TRADING_ENABLED=false`, FYERS deferred, Phase 12 not started.

## Phase 11B.11.1 — Final Pre-Colab Corrections (on `main`)
- Updated `notebooks/nifty_options_ai_movement_finalization.ipynb` to enforce strict chronological calibration (`validation` uncalibrated-only; `calibration` split into purged `calibration_fit` -> `calibration_review`), dual-formulation artifact export (`multiclass` and `binary` pipelines + sigmoid calibrators + full provenance), constant-prevalence baselines, session-block 95% CIs, and Phase 10.3 `strategy_decision_ledger` matching (marking `PENDING` when ledger is absent in reused Colab bundle).
- Strengthened `backend/tests/test_phase11_phase11b11_movement_finalization.py` to test 3-fold expanding generation, purging, calibration chronology, constant baselines, session-block uncertainty, and OOF alignment.
- Froze independent holdout acceptance criteria in `docs/ML_MOVEMENT_FINALIZATION_11B11.md` (`INDEPENDENT_HOLDOUT_PENDING`). Reused existing `dataset_v1.1.1` bundle without regenerating datasets or training locally.

## Phase 11C.1 — Research Model Registration, Inference & Strategy Integration
- Implemented portable `MulticlassToBinaryMoveWrapper` (`backend/app/services/ml/wrappers.py`) and trusted artifact importer `import_research_artifact_bundle` (`backend/app/services/ml/registry/__init__.py`, `backend/scripts/import_ml_candidates.py`) with ZIP & internal SHA-256 verification, immutable storage, and `RESEARCH_ONLY` / `INDEPENDENT_HOLDOUT_PENDING` enforcement.
- Implemented causal research-only inference (`predict_research_probabilities` in `backend/app/services/ml/inference/__init__.py`) enforcing canonical feature ordering, `available_at <= decision_timestamp`, staleness bounds, checksum validation, and probability validation.
- Exported the actual Phase 10.3 strategy decision ledger (`backend/scripts/export_strategy_ledger.py` -> `data/ml_exports/strategy_decision_ledger_v1.0.3.parquet`, `89,775` rows, `BUY_CE=7,908`, `BUY_PE=7,105`, `NO_TRADE=74,762`) and implemented `evaluate_strategy_with_ml_oof` (`backend/app/services/ml/integration.py`) with earlier-fold-only threshold learning and `options_profitability_claimed=False`.
- Updated `notebooks/nifty_options_ai_movement_finalization.ipynb` to also export `oof_99_baseline_binary.parquet` for `full_99_baseline_control` across the exact 3 purged+embargoed folds.
- Updated `/api/v1/ml/status`, `/api/v1/ml/models`, and `frontend/src/pages/MachineLearning.jsx` to distinguish `RESEARCH_CANDIDATE` (`production_approved=false`) from production-approved models.
- Updated `docs/MODEL_CARD.md`, added `backend/tests/test_phase11_phase11c1_registration_and_integration.py` and `frontend/tests/MachineLearning.test.jsx` coverage.

## Phase 11C.1.1 — Actual Artifact Import & Inference Verification
- Fixed binary calibrated artifact filename to `binary_movement_calibrator_sigmoid.joblib` and failed closed on any missing candidate file, symlink, path traversal, or checksum mismatch (`backend/app/services/ml/registry/__init__.py`).
- Added `scikit-learn==1.6.1` and `joblib==1.5.0` to `backend/requirements.txt` and installed in `nifty_options_backend`. Fixed `MulticlassToBinaryMoveWrapper(ClassifierMixin, BaseEstimator)` MRO and `_estimator_type = "classifier"` (`backend/app/services/ml/wrappers.py`) so all 6 actual Colab `joblib` artifacts (including `CalibratedClassifierCV` wrapping `MulticlassToBinaryMoveWrapper`) load and predict cleanly.
- Imported `nifty_ml_11b11_research_candidates.zip` (`cb12b16225ffa4172164b8ec06bff963aaf8387bb5789e4dbee5d07cc1f42483`), registering all 6 `RESEARCH_CANDIDATE` models in PostgreSQL, and verified `full_99_baseline_control_binary_lr_906a5473` primary selection + live point-in-time feature extraction (`build_latest_point_in_time_feature_vector` -> `probability_move=0.357812`).
- Hardened inference validation (`MISSING_TIMESTAMPS`, `MISSING_CANONICAL_SCHEMA`, `MISSING_FEATURE_PROVENANCE`, complete probability array/class-order checks) and strategy integration duplicate/profile/version checks.
- Added standalone minimal Colab cell in `notebooks/nifty_options_ai_movement_finalization.ipynb` for 3-fold `oof_99_baseline_binary.parquet` + `inference_parity_fixtures.json`.
- Isolated `backend/tests/test_phase11_phase11c1_registration_and_integration.py` in a rolled-back DB transaction (removing prefix deletion).

## Phase 11C.2 — Actual Inference Parity & OOF Strategy Validation
- Verified `oof_99_baseline_binary.parquet` (`22,540` rows, SHA-256 `4bacce30243c014c4bef19f79b82a4e1a7722dff68e39da42fc39ddf322b36ab`) and `inference_parity_fixtures.json` (`10` fixtures, `99` features, SHA-256 `0fc9edb15cf3cd1fa55562fb468c855cd62c6c609c6378a1decb2cfba2de4873`).
- Unified training and inference on `assemble_point_in_time_dataset(..., target_timestamps=...)` (`backend/app/services/ml/point_in_time.py`), corrected `decision_timestamp` (candle start) vs `available_at` (candle close) semantics in `predict_research_probabilities`, and verified `max_model_prob_abs_error = 4.82e-07` and `max_feature_abs_diff = 0.0` (`15/15` reconstructed rows).
- Ran matched OOF strategy validation (`backend/scripts/run_phase11c2_validation.py`, `22,540/22,540` ledger join coverage) across `STRATEGY_ONLY`, `full_99_baseline_control`, `challenger_148_all_enriched`, and `compact_48_sector_enriched`, persisting `parity_11c2` and `oof_strat_11c2` evaluations to PostgreSQL and surfacing them on `/api/v1/ml/status` and `MachineLearning.jsx`.

## Phase 11D.1 — Strategy-Specific ML Dataset Engineering & Meta-Labeling (`meta_dataset_v1.0.0`)
- Implemented `build_strategy_meta_dataset` (`backend/app/services/ml/meta_dataset.py`) and `backend/scripts/export_meta_dataset.py`, preserving all existing models/datasets and excluding `test` from development splits (`INDEPENDENT_HOLDOUT_PENDING`).
- Extracted `15,013` eligible `BUY_CE`/`BUY_PE` opportunities from `89,775` Phase 10.3 ledger rows (`NO_TRADE=74,762`), accepting `12,559` development-period opportunities (`train=8,903`, `validation=2,193`, `calibration=1,451` after `12` purge/embargo exclusions; `CORRECT_DIRECTION=1,901`, `WRONG_DIRECTION=1,872`, `NO_MOVEMENT=8,786`; `oof_matched_rows=3,995`, `31.81%`).
- Built 4 controlled configurations (`Model A=23`, `Model B=133`, `Model C=24`, `Model D=185`) with direction-aware transformations, created `notebooks/nifty_options_ai_strategy_meta_learning.ipynb`, and packaged `nifty_ml_strategy_meta_colab_bundle.zip` (`10.14 MB`, SHA-256 `4fa1e136ed5d8363a8930d909bc0c025aee01d04ea0a9beebbc0809c137b8eb5`).
- Added `backend/tests/test_phase11_phase11d1_meta_dataset.py` and `docs/ML_STRATEGY_META_DATASET_11D1.md`.

## Phase 11D.1.1 — Targeted Corrections (`meta_dataset_v1.0.1`)
- Deduplicated feature schemas preserving canonical ordering (`A=23`, `B=126`, `C=24`, `D=178`) and added train-only constant/missing/non-finite feature audits.
- Exported `source_episode_key` in `strategy_decision_ledger_v1.0.3.parquet`, pinned `dataset_v1.1.1_15m_spot_directional_737715a001`, verified source checksums, rejected conflicting duplicates, and enforced episode separation, causal timestamp/label-boundary checks, and computed (non-hardcoded) quality/leakage verdicts.
- Exported immutable `meta_dataset_v1.0.1` (`train=8,903`, `validation=2,193`, `calibration=1,451`; preserving `meta_dataset_v1.0.0`), updated `notebooks/nifty_options_ai_strategy_meta_learning.ipynb` (fair Fold 3 OOF comparison + separate calibration for A/B/D without fabricating Model C calibration), and rebuilt `nifty_ml_strategy_meta_colab_bundle.zip` (`10.21 MB`, SHA-256 `a30230f73dc0feb8b8695f1865ae84102d370b5367f55f0d427f81a4d21eb824`).

## Phase 11D.3 & 11D.4 — Strategy/Regime Optimization & Combined ML Research
- Created `backend/app/services/ml/combined_research.py` (`learn_coverage_threshold`, `compute_combined_metrics`, `build_subgroup_stability_report`, `evaluate_combined_policies_on_fold`) with paired session-block 95% CIs, subgroup pooled fallback (`min_subgroup_samples=100`), and non-probability rank-blend guards.
- Created `notebooks/nifty_options_ai_combined_11d3_11d4.ipynb` for reproducible Colab evaluation across `20%`/`30%`/`40%` target coverages, subgroup stability, and `nifty_ml_11d3_11d4_research_results.zip` export.
- Added `backend/tests/test_phase11_phase11d3_11d4_combined.py` and `docs/ML_COMBINED_RESEARCH_11D3_11D4.md`, and updated `docs/MODEL_CARD.md`.
- Applied Phase 11D.3/11D.4 pre-Colab correctness patch: frozen development empirical CDFs (`fit_empirical_cdf`, `transform_empirical_cdf`), shared `app.services.ml.combined_research` import in `notebooks/nifty_options_ai_combined_11d3_11d4.ipynb`, session-based `sub_tr`/`sub_thr` purging (`embargo_bars=6`) with frozen meta-models, zero-selection-safe paired session-block CIs, per-row selection export (`matched_row_predictions.parquet`), `select_retained_candidate`, and rebuilt `nifty_ml_strategy_meta_colab_bundle.zip` (`10,713,313` bytes, SHA-256 `6fcf2f50d9920b26e01524d90be196367274df494bcae205ffe859316a6c5a1b`).

## Phase 11D.5 — Final Research Candidate Freezing, Registration & Paper-Trading Readiness
- Verified `nifty_ml_11d3_11d4_research_results.zip` (SHA-256 `371a9f4bf2aafb718fb1e198385d1036b339ceae9e89faba52cb71f8d63cb433`) and reconciled `32/32` comparison rows against `matched_row_predictions.parquet` (`2,693` rows).
- Froze `configs/frozen_research_policy_11d5.json` (`policy_version=11d5.1.0`) retaining `full_99_baseline_control_binary_lr_906a5473` with `RAW_MOVEMENT_SCORE` (`binary_movement_pipeline.joblib`, `threshold_value=0.35357199572141323`, 30% nominal coverage on post-train `validation.parquet`), preserving Models A–D and all 6 candidates as challengers without retraining.
- Added `backend/app/services/ml/frozen_policy.py`, `evaluate_frozen_research_decision` (`backend/app/services/ml/inference/__init__.py`), PSI/mean-shift drift monitoring (`backend/app/services/ml/monitoring/__init__.py`), API endpoints (`/api/v1/ml/research-decision/latest`, `/api/v1/ml/research-decision/evaluate`), `backend/scripts/verify_phase11d5_freeze.py` (`freeze_11d5` persisted in PostgreSQL; `10/10` parity rows `max_calibrated_prob_abs_error=3.9e-07`, `max_raw_vs_calibrated_diff=4.4e-07`), `backend/tests/test_phase11_phase11d5_freeze.py`, and `docs/PAPER_TRADING_READINESS_11D5.md`.
- Applied Phase 11D.5 final inference safeguards: separated `LATEST` (actual server UTC clock, stale-rejected) from `HISTORICAL_REPLAY` (explicit causal `as_of_timestamp`), sourced authoritative strategy direction and feature provenance from `StrategyDecisionLedger` (`SPOT_RESEARCH_BASELINE` v`1.0.3`) and `assemble_point_in_time_dataset`, kept client-provided inputs `diagnostic_only`, pinned `horizon_minutes=15`, added durable idempotent `ml_research_decision_logs` (Alembic `20261222_0010`), strengthened holdout readiness to completed/quality-validated/feature-covered sessions, reported `rollback_operational=false` honestly, independently recomputed the frozen threshold (`abs_diff=0.0`), and separated raw vs calibrated parity errors (`max_raw_inference_abs_error=4.4e-07`, `max_calibrated_inference_abs_error=3.9e-07`, `max_raw_vs_calibrated_score_diff=0.055392`).

## Phase 12 — Risk Management & Capital Protection Engine (`v1.0.0`)
- Implemented `configs/risk.yaml` (`v1.0.0`, simulated research defaults `500,000 INR`), frozen ML safeguards in `backend/app/services/ml/inference/__init__.py` (completed-candle cutoff, `available_at <= as_of_timestamp`, explicit `MISSING_AUTHORITATIVE_STRATEGY_LEDGER` rejection, `max_source_available_at` check, concurrency-safe audit persistence), and modular risk services under `backend/app/services/risk/`.
- Created `backend/app/models/risk.py` and Alembic migration `20261222_0011_add_phase12_risk_tables.py` (`11` risk tables with unique episode constraints and foreign keys).
- Added `/api/v1/risk/*` FastAPI endpoints (`backend/app/api/v1/risk.py`) with `X-Risk-Auth-Token` enforcement on halt/reset/evaluate/replay, and `frontend/src/pages/RiskManagement.jsx` (`/risk-management`).
- Ran historical risk eligibility replay (`rjob_d062a2468433`, `500` Phase 10.3 signals, `13.37s`, `18.11 MB` peak): `0` approved, `500` rejected (`UNAVAILABLE_OPTIONS_CHAIN_CONTRACT: 500`, `ML_RAW_SCORE_BELOW_THRESHOLD: 264`, `AFTER_ENTRY_CUTOFF: 40`, `AFTER_MANDATORY_SQUARE_OFF: 13`).
- Added `backend/tests/test_phase12_risk_engine.py`, `frontend/tests/RiskManagement.test.jsx`, and Phase 12 documentation (`docs/phase-12-risk-management.md`, `docs/POSITION_SIZING_RULES.md`, `docs/STOP_LOSS_AND_TARGET_RULES.md`, `docs/TRANSACTION_COST_RULES.md`, `docs/RISK_ENGINE_TEST_SCENARIOS.md`, `docs/RISK_MANAGEMENT.md`).

## Phase 12.1 — Risk Management Correctness & Security Hardening (`v1.0.1`)
- Bumped `configs/risk.yaml` to `v1.0.1` (preserving `v1.0.0` DB records), added `ConfigDict(extra="forbid")`, method/time/frozen-ML-pin validation, and immutable `config_hash` enforcement per version.
- Added Alembic `20261222_0012` (`uq_risk_eval_episode_v2`, `uq_risk_prop_episode_v2` including `account_uid` & `ml_model_uid`), dedicated `RISK_OPERATOR_API_KEY` + `RISK_OPERATOR_ID` auth (rejecting `SECRET_KEY`), read-only `GET` endpoints, and state isolation across `AUTHORITATIVE_RESEARCH`, `SYNTHETIC_DIAGNOSTIC`, and `HISTORICAL_REPLAY`.
- Completed full bounded-memory historical eligibility replay (`rjob_1bce1605de15`, `12,547` rows across `train`/`validation`/`calibration`, `284.911s`, `54.36 MB` peak): `0` approved, `12,547` rejected (`UNAVAILABLE_OPTIONS_CHAIN_CONTRACT: 12,547`, `ML_RAW_SCORE_BELOW_THRESHOLD: 9,068`, `AFTER_ENTRY_CUTOFF: 1,059`, `AFTER_MANDATORY_SQUARE_OFF: 302`, `NON_TRADING_CALENDAR_WEEKEND: 37`, `missing_ledger_count: 0`, `missing_spot_count: 0`).

## Phase 13 — Backtesting & Performance Analytics Engine (`v1.0.0`)
- Implemented Phase 13.0 integration safeguards: `inference_timestamp <= as_of_timestamp` cutoff on authoritative ML logs, server-side `MarketCandle` / `StrategyDecisionLedger` provenance in `AUTHORITATIVE_RESEARCH`, blocking `HISTORICAL_REPLAY` on `/api/v1/risk/evaluate`, NSE trading calendar (`is_nse_trading_day`), and rejecting default `RISK_OPERATOR_API_KEY` in `production`/`staging`.
- Created `configs/backtesting.yaml` (`v1.0.0`), `backend/app/models/backtesting.py`, and Alembic migration `20261222_0013_add_phase13_backtesting_tables.py` (`13` backtesting tables).
- Built modular services under `backend/app/services/backtesting/`, FastAPI routes under `/api/v1/backtesting/*` (`backend/app/api/v1/backtesting.py`), and React dashboard `frontend/src/pages/Backtesting.jsx` (`/backtesting`).
- Ran bounded historical eligibility replay (`bt_050be84d41eb4b`, `12,547` dev opportunities, `7.926s`, `18.51 MB` peak): `historical_backtest_status=INSUFFICIENT_EXECUTION_DATA`, `options_profitability_claimed=false`, `ml_rejections=9,068`, `risk_rejections=12,547`, `timestamp_violations=0`.
- Added `backend/tests/test_phase13_backtesting.py`, `frontend/tests/Backtesting.test.jsx`, and Phase 13 documentation (`docs/phase-13-backtesting.md`, `docs/BACKTESTING_RULES.md`, `docs/EXECUTION_SIMULATION_RULES.md`, `docs/PERFORMANCE_METRICS.md`, `docs/BACKTEST_DATA_REQUIREMENTS.md`, `docs/BACKTEST_STRESS_TESTING.md`).

## Phase 13.1 — Causal Execution, Portfolio Accounting & Performance Correctness (`v1.0.1`)
- Bumped `configs/backtesting.yaml` to `v1.0.1` (immutable `config_hash` check, preserving `v1.0.0` DB records) and applied Alembic `20261222_0014` (`processed_rows`, `total_rows` on `backtest_runs`).
- Implemented `DatabaseIntradayOptionQuoteProvider`, `NSE:NIFTY50-INDEX`-only spot counting, `configuration_version="1.0.1"` snapshot/contract reconciliation (`13,284` snapshots / `1,230,237` contract rows), pending-order causal execution (`opened_on_bar_idx` preventing pre-entry bar exit leakage), whole-lot depth enforcement, `IsolatedPortfolioState` -> Risk Engine integration, daily-equity-return Sharpe/Sortino/Calmar, `NOT_APPLICABLE` empty leakage audits, arithmetic-vs-execution stress labeling, and cooperative cancellation.
- Completed Phase 13.1 split-separated eligibility replay (`bt_b30e429e9eaf48`, `10.078s`, `32.43 MB` peak): `train=8,903`, `validation=2,193`, `calibration=1,451`, total `12,547` (`ml_rejections=9,068`, `risk_rejections=12,547`, `timestamp_violations=0`).


## Phase 14 — FYERS & Live Market Data Integration (v1.0.0)
- **Base Commit**: `280c3b0aa175abbee0863fc7f45cf301cd35663b`
- **Database Migration**: `20261222_0015_add_phase14_live_data_tables.py` (7 live-data & broker tables)
- **Implemented**:
  - Phase 13.1/14 integration safeguards (`backtesting/data_loader.py`, `backtesting/portfolio.py`, `backtesting/engine.py`, `core/config.py`)
  - Read-only FYERS broker services (`backend/app/services/broker/fyers/*`) including OAuth v3, token persistence, rate limiter, symbol master, expired F&O checkpointed ingestion, options chain, market depth, and WebSocket client
  - Live data pipeline (`backend/app/services/live_data/*`) including tick normalization, candle aggregation, option quote recorder, gap recovery, shadow ML inference, and independent holdout collector
  - API routes (`/api/v1/broker/*`, `/api/v1/live/*`, `/api/v1/ml/holdout-readiness`) and React `/live-market` dashboard (`frontend/src/pages/LiveMarket.jsx`)
- **Safety & Verification**:
  - `LIVE_TRADING_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `phase15_authorized=false`
  - Mocked backend & frontend test suites passed; real FYERS OAuth login and market-hours streaming remain pending owner credentials.


## Phase 14.1 — Operational FYERS Market Data Integration & Security Hardening
- **Base Commit**: `ab37277d5c4d1d7a5169df923c6b933697b1889b`
- **Database Migration**: `20261223_0016_phase14_1_hardening.py` (encrypted token storage, state expiry, connectivity verification timestamp, queue overflow count, heartbeat timestamp, gap status)
- **Hardened & Implemented**:
  - Authenticated symmetric token encryption (`token_manager.py`), atomic single-use time-limited OAuth state (`authentication.py`), and shared active token session across REST and WebSocket clients
  - Strict read-only endpoint allowlist & order-execution blocklist (`configuration.py`, `client.py`), plus `POST /api/v1/broker/verify-connectivity`
  - Managed background ingestion worker (`LiveIngestionWorkerManager`), bounded queue overflow accounting, cumulative volume delta calculation, duplicate/conflict/out-of-order tick rejection, 15m/1h/1d aggregation, and causal `OptionQuote` recording
  - Actual provider fetch & DB persistence for historical catch-up sync, gap detection/recovery (`RECOVERED` vs `UNRECOVERABLE`), and resumable expired-options ingestion (`MarketCandle`, never `OptionQuote`)
  - Functional live feature/strategy/shadow-ML pipeline (`ONLINE_LIVE_FEATURES_V1`, `ONLINE_LIVE_STRATEGY_V1`, frozen `full_99_baseline_control_binary_lr_906a5473` / `11d5.1.0`, fail-closed on stale/incomplete data)
  - Updated `FYERS_SETUP_GUIDE.md` with exact env vars (`FYERS_CLIENT_ID`, `FYERS_SECRET_KEY`, `FYERS_REDIRECT_URI`) and `/api/v1/broker/auth/callback`


## Phase 14.1.1 — Targeted Correctness & Security Patch
- **Base Commit**: `b1538c4e959284cea9b23b86aa47d21a991ec114`
- **Database Migration**: `20261223_0017_phase14_1_1_candle_availability.py` (`market_candles.available_at`)
- **Fixed**:
  - Corrected Docker host port (`8001:8000`) redirect URI in `.env.example` and `FYERS_SETUP_GUIDE.md`, plus minimal real OAuth/REST smoke-test procedure
  - Replaced custom token encryption with `cryptography.fernet.Fernet` + dedicated `FYERS_TOKEN_ENCRYPTION_KEY` validation, added log redaction filter (`SensitiveDataRedactionFilter`), and added atomic `CONSUMING -> AUTHENTICATED` transition to prevent disconnect/auth-code race
  - Connected `FyersWebSocketManager.normalize_tick` directly to `ReadOnlyFyersWSClient.decode_and_enqueue` and wired real `reconnect_and_resubscribe`, gap recording/recovery, token expiry, and stale heartbeat handling into `_async_stream`
  - Fixed `aggregate_higher_timeframes_from_5m` to require complete consecutive 5m constituent bars (`15m`: 3 bars, `1h`: 12 bars or 3 bars for `15:15–15:30` IST partial bar, `1d`: 75 bars), added `finalize_session_end`, and persisted `available_at` in `MarketCandle`
  - Implemented causal live feature calculation (`ONLINE_LIVE_FEATURES_V1`), isolated `StrategyDecisionLedger` persistence (`ONLINE_LIVE_STRATEGY_V1`), and shadow ML inference integration


## Phase 14.3 — Official FYERS SDK Integration & Causal Market Data Ingestion
- **Base Commit**: `f96ec385ecfeb496ffb817e2d2275f6b455a780d`
- **Implemented**:
  - Pinned `fyers-apiv3==3.3.0` (`requirements.txt`, `Dockerfile` uninstalling obsolete `asyncio==3.4.3` backport) and replaced custom JSON WebSocket transport in `FyersWebSocketManager` with official `FyersDataSocket` (`SymbolUpdate`)
  - Bridged SDK `cn` / `ful` / `sub` acknowledgements and ticks into `ReadOnlyFyersWSClient`'s thread-safe bounded queue
  - Fixed `LiveTickProcessor` to accept distinct genuine same-second ticks, preserve local receive ordering, handle sub-second clock skew causally, and initialize cumulative volume cleanly on connect/reconnect/session rollover
  - Enforced `15:30` IST boundary guard, disconnect/gap interval marking (`PARTIAL_GAP`), and `reconcile_live_candles_with_historical` in `LiveCandleAggregator`
  - Added `sync_option_chain_contracts` (`/options-chain-v3`), isolated `nifty_options_test` database for mocked tests, quarantined prior mock test candles as `UNVERIFIED_TEST_ARTIFACT`, and kept `LIVE_PIPELINE_INFERENCE_ENABLED=false`


## Phase 14.3.1 — Operational SDK Worker Integration & Data Integrity Hardening
- **Base Commit**: `6b84f39e7c6384037f7da402f65269eb2adf49c5`
- **Database Migration**: `20261223_0018_phase14_3_1_option_quote_provenance.py` (added `event_uid`, `received_at`, `local_sequence`, `provider_sequence` to `option_quotes`, backfilled 2,438 legacy rows, replaced `uq_oq_inst_ts_src` with `uq_oq_event_uid`)
- **Implemented**:
  - Updated `LiveIngestionWorkerManager._run_loop` to start `FyersDataSocket` via `start_sdk_stream`, require genuine auth/subscription acks before `STREAMING`, and handle bounded reconnects, token expiry/revocation, stale feed, overflow gaps, and session-end finalization
  - Added mid-interval guard (`PARTIAL_MID_INTERVAL`) and independent O/H/L/C/V historical reconciliation in `candle_aggregator.py`
  - Fixed `check_historical_execution_data_readiness` in `data_loader.py` to require `>= 80%` session coverage and causal entry/exit quote timestamps before `READY_FOR_HISTORICAL_BACKTEST`, restoring strict assertion in `test_phase13_backtesting.py`
  - Verified live operational worker (`live_9cd3eff1e590`) during market hours: `STREAMING` with 329 events and 126 persisted `OptionQuote` rows, followed by clean `DISCONNECTED` shutdown


## Phase 14.4 — Causal Live Strategy and Frozen ML Inference Parity
- **Base Commit**: `22bb9a3c0d2eb340b843bc45e700d4c615f9ffa7`
- **Implemented**:
  - Removed operational DB fallback in `test_phase14_fyers_live.py` (`ISOLATED_TEST_DB_REQUIRED`), added `reset_acknowledgements()` on WS reconnect, and ensured `available_at` includes `finalized_at`
  - Replaced placeholder live feature/strategy logic with canonical 99-feature `assemble_point_in_time_dataset` (`ONLINE_LIVE_FEATURES_V1`, true `EMA21`, fail-closed on missing required/stale/future inputs) and original `SPOT_RESEARCH_BASELINE v1.0.3` 9-strategy engine (`ONLINE_LIVE_STRATEGY_V1`)
  - Connected frozen ML shadow inference (`full_99_baseline_control_binary_lr_906a5473`, `11d5.1.0`, `RAW_MOVEMENT_SCORE` threshold `0.35357199572141323`) to `ONLINE_LIVE_STRATEGY_V1` with artifact checksum verification and `LIVE_SHADOW` audit logging
  - Added `parity.py` (`run_historical_vs_live_parity_audit`) and strengthened `check_independent_holdout_readiness` to exclude unrecovered gap/incomplete sessions (`eligible_sessions_available=0` / `INDEPENDENT_HOLDOUT_PENDING`)
  - Updated `GET /api/v1/live/status` and `LiveMarket.jsx` to display shadow pipeline status, original strategy decision, frozen ML score, rejection reasons, and token expiry
- **Parity Results (100 Development Timestamps)**:
  - `evaluated_count`: `100`, `max_feature_diff`: `0.0`, `feature_mismatches_count`: `0`
  - `strategy_mismatches_count`: `0`, `max_raw_score_diff`: `0.0`, `max_calibrated_prob_diff`: `0.0`, `parity_passed`: `true`
- **Safety Locks**: `LIVE_TRADING_ENABLED=false`, `FYERS_DATA_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, `LIVE_PIPELINE_INFERENCE_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `production_approved=false`, `phase15_authorized=false`.


## Phase 14.4.1 — Continuous Live Pipeline and Independent Parity Verification
- **Base Commit**: `019e8f911a43c0c90075dc5baa47872c794fba3a`
- **Implemented**:
  - Added event-driven `backend/app/services/live_data/upstream_pipeline.py` reusing Phase 4, 5, 6, 7, and 9 engines on a bounded 250-bar window, enforcing `available_at >= max(base_avail, now_utc)` (never backdating), `db.begin_nested()` savepoints per engine, `pd.Timestamp` / `Decimal` / NumPy JSON serialization, `_resolve_instrument` alias resolution (`NSE:INDIAVIX-INDEX` -> `NSE:INDIAVIX`), and full NOT NULL columns + unique constraints (`uq_structure_snapshots_identity`, `uq_vol_snap_id`, `uq_mcs_id`)
  - Rewrote `backend/app/services/live_data/feature_updates.py` to compute all 99 canonical features over a bounded 180-bar window with `live_upstream_mode`, matching `point_in_time.py` identically (`func.greatest(available_at, confirmed_at)` and strict `>` window lower bounds for `DetectedPattern`, `DetectedChartPattern`, and `DetectedSetup`)
  - Rewrote `backend/app/services/live_data/parity.py` to run `compute_incremental_live_features` independently (no reference dataframe passed in) and require `scored_count >= sample_count`, `missing_predictions_count == 0`, strategy parity, and `max_abs_diff <= 1e-6`
  - Hardened `backend/app/services/live_data/ingestion.py`, `candle_aggregator.py`, `gap_recovery.py`, `strategy_updates.py`, and `shadow_inference.py`: replaced psycopg3 `rowcount` checks with `.returning(MarketCandle.id)`, added `PREVIOUS_WORKER_THREAD_STILL_ALIVE` restart refusal, isolated upstream analysis exceptions with `db.rollback()`, forwarded `live_upstream_mode=True` to live shadow inference, and added durable fail-closed `LIVE_SHADOW` `MLResearchDecisionLog` persistence
  - Added contract-specific `causal_contracts_covered` check in `backend/app/services/backtesting/data_loader.py`
  - Added Phase 14.4.1 regression tests in `backend/tests/test_phase14_fyers_live.py` covering `MarketFeature` (with `pd.Timestamp` columns), `StructureStateSnapshot`, `VolatilitySnapshot`, `MarketContextSnapshot` persistence with no backdating, `PREVIOUS_WORKER_THREAD_STILL_ALIVE`, `CANDLE_FUTURE_AVAILABLE`, `parity_passed` failure on missing predictions, and `persist_completed_candle` returning / `NSE:INDIAVIX` alias resolution
- **Independent Parity Audit (100 Development Timestamps)**:
  - `evaluated_count`: `100`, `scored_count`: `100`, `target_count`: `100`, `missing_predictions_count`: `0`
  - `max_feature_diff`: `0.0`, `optional_missing_total`: `0`, `feature_mismatches_count`: `0`
  - `strategy_mismatches_count`: `0`, `max_raw_score_diff`: `0.0`, `max_calibrated_prob_diff`: `0.0`, `prediction_mismatches_count`: `0`, `parity_passed`: `true`
- **Market-Hours Live E2E Validation Record (2026-12-23 IST)**:
  - **Run 1 (`live_a9100dd142f2`, 13:59–14:30 IST)**: `33,893` events, `17,774` option quotes, `40` live `5m`/`15m` candles across 6 consecutive 5m intervals, `0` overflows, `0` gaps, `51.98 ms` avg / `185.29 ms` max delay; uncovered psycopg3 `rowcount == -1` and `NSE:INDIAVIX-INDEX` alias mismatch.
  - **Run 2 (`live_4d636b163cf0`, 14:36–15:07 IST)**: `14,557` events, `7,549` option quotes, `6` persisted `5m` candles including `NSE:INDIAVIX`, `2` `ONLINE_LIVE_FEATURES_V1` rows, `1` `LIVE_SHADOW` `MLResearchDecisionLog` (`REJECTED`: `MISSING_MANDATORY_FEATURE_HISTORY`), `51.12 ms` avg / `130.15 ms` max delay; uncovered `pd.Timestamp` JSON serialization (`swing_high_event_ts`/`swing_low_event_ts`) and missing NOT NULL columns on `StructureStateSnapshot`/`VolatilitySnapshot`/`MarketContextSnapshot` (both fixed and verified in isolated regression test).
  - **Run 3 (`live_2adc645ddbb2`, 15:10–15:26 IST)**: failed at SDK handshake with `SSL: CERTIFICATE_VERIFY_FAILED` immediately prior to 15:30 IST NSE close; clean post-fix 6-interval live confirmation remains pending next NSE trading session (TLS verification kept intact).
- **Test Verification**:
  - Backend: `171 passed, 24 warnings` (`pytest -v`)
  - Frontend: `12 passed (12)` files, `14 passed (14)` tests (`vitest --run`) + `vite build` succeeded (`362.12 kB`)
- **Safety Locks**: `LIVE_TRADING_ENABLED=false`, `FYERS_DATA_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, `LIVE_PIPELINE_INFERENCE_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `production_approved=false`, `phase15_authorized=false`, `holdout_status=INDEPENDENT_HOLDOUT_PENDING`.


## Phase 14.4.1 — Final Integration Corrections (Post-`f0f3e87`)
- **Base Commit**: `f0f3e87a019d00287cb9a9002a2b9bee916bcd68`
- **Implemented**:
  - **Causal bar-close & multi-timeframe warm-up ([upstream_pipeline.py](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/backend/app/services/live_data/upstream_pipeline.py), [ingestion.py](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/backend/app/services/live_data/ingestion.py)):**
    - Added NSE session-aware `_candle_close_time(ts, timeframe)` handling `5m`, `15m`, `1h` (including `15:15–15:30` IST session-end bar), and `1d` (`15:30` IST close).
    - Extended Phase 9 `VolatilitySnapshot` persistence to `5m`, `1h`, and `1d`, and added `candle_close_time` inside `MarketContextSnapshot.freshness_metadata_json`.
    - Added `initialize_live_upstream_warmup` covering `1d`, `1h`, `15m`, and `5m` (preserving historical `1.0.1`/`1.0.0` records untouched and writing only genuine live-version rows with honest non-backdated `available_at`), wired safely into `LiveIngestionWorkerManager._run_loop`.
    - Increased bounded `5m` indicator warm-up window from `250` to `800` bars (~10.6 trading days) so `PWH`/`PWL` (`dist_pwh_pct`, `dist_pwl_pct`) are populated across week boundaries (preventing `NON_FINITE_FEATURES:2` rejections on live candles).
  - **Separated candle identity, candle close time, and actual inference time ([feature_updates.py](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/backend/app/services/live_data/feature_updates.py)):**
    - Explicitly separated `target_ts`, `candle_close_bound`, and `avail_bound` (`eval_time` in `live_upstream_mode`, never exceeding inference time and never backdating `actual_feat_avail = max(avail, max_src_dt)`).
    - Filtered `MarketFeature`, `StructureStateSnapshot`, `VolatilitySnapshot`, `MarketContextSnapshot`, `DetectedPattern`, `DetectedChartPattern`, and `DetectedSetup` so genuine post-close availability passes while any subsequent candle's information is strictly excluded.
    - Preserved exact `point_in_time.py` semantics when `live_upstream_mode=False`.
  - **Propagated `live_upstream_mode` into strategy evaluation ([strategy_updates.py](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/backend/app/services/live_data/strategy_updates.py), [parity.py](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/backend/app/services/live_data/parity.py)):**
    - Propagated `live_upstream_mode` into `_evaluate_original_strategy_window` and all upstream lookups (`ONLINE_LIVE_FEATURES_V1`, `1.0.1-live`, `1.0.0-live`) without silent fallback to historical versions.
    - Tracked `max_src_avail` across all consumed upstream rows and persisted non-backdated `StrategyDecisionLedger.available_at = max(avail_ts, max_src_avail)`.
    - Updated `parity.py` to unpack `(live_rec, _) = _evaluate_original_strategy_window(...)`.
  - **Exact live holdout timestamp matching ([frozen_policy.py](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/backend/app/services/ml/frozen_policy.py)):**
    - Updated `check_independent_holdout_readiness` to INNER JOIN `CANONICAL_99_LIVE_V1` `MarketFeature` rows (`available_at >= candle_close_time`, `quality_status == 'VALID'`) directly against genuine completed `VALID` `MarketCandle` timestamps.
  - **Isolated end-to-end regression tests ([test_phase14_fyers_live.py](file:///c:/Users/DELL/Desktop/Full%20Stack%20Projects/AI%20Option%20Trading/backend/tests/test_phase14_fyers_live.py)):**
    - Added `test_e2e_live_pipeline_warmup_late_availability_prefix_invariance_and_missing_inputs` proving multi-timeframe warm-up, late-availability rejection (`CANDLE_FUTURE_AVAILABLE`) and post-arrival success, 99/99 canonical vector (`CANONICAL_99_LIVE_V1`), original strategy decision (`ONLINE_LIVE_STRATEGY_V1`), frozen ML shadow prediction & audit (`LIVE_SHADOW`), prefix invariance (`<= 1e-12`) against a `+2000 pt` subsequent bar, and fail-closed rejection on missing live `1d` input (no historical fallback).
    - Added `test_holdout_readiness_matches_live_canonical_feature_timestamps` proving mismatched timestamps yield `0` eligible sessions and exact matched timestamps yield `1`.
- **TLS Certificate Investigation (Read-Only):**
  - Diagnosed `socket.fyers.in` and `api-t1.fyers.in` inside `nifty_options_backend` using Python `ssl` and `openssl s_client` without weakening verification:
    - Both hosts returned a leaf certificate issued by a local **Fortinet SSL-inspection appliance** (`i: C=US, ST=California, L=Sunnyvale, O=Fortinet, OU=Certificate Authority, CN=FG4H1FT924901395, emailAddress=support@fortinet.com`) with `Verify return code: 21 (unable to verify the first certificate)`.
    - Container CA bundles (`/usr/lib/ssl/cert.pem`, `certifi/cacert.pem`) do not trust this local interception CA.
    - **Action taken:** SSL verification kept strictly enabled. **Remediation before next live market-hours session:** either run over a direct non-SSL-intercepted network or mount the organization's trusted root CA certificate into the container and set `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE`.
- **Verification Results:**
  - Independent 100-timestamp parity audit: `evaluated_count: 100`, `scored_count: 100`, `missing_predictions_count: 0`, `max_feature_diff: 0.0`, `optional_missing_total: 0`, `feature_mismatches_count: 0`, `strategy_mismatches_count: 0`, `max_raw_score_diff: 0.0`, `max_calibrated_prob_diff: 0.0`, `prediction_mismatches_count: 0`, `parity_passed: true`.
  - Backend full suite (`pytest -v`): `173 passed, 24 warnings` (`0` failed, `0` skipped) in `213.59s`.
  - Frontend suite (`npm test -- --run && npm run build`): `12 passed (12)` files, `14 passed (14)` tests, `vite build` succeeded (`dist/assets/index-DmZkiadE.js` `362.12 kB`).
- **Pending:** Final six-interval genuine market-hours validation remains pending the next NSE trading session (no 30-minute live test executed outside market hours).
- **Safety Locks:** `LIVE_TRADING_ENABLED=false`, `FYERS_DATA_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, `LIVE_PIPELINE_INFERENCE_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `production_approved=false`, `phase15_authorized=false`, `holdout_status=INDEPENDENT_HOLDOUT_PENDING`.
