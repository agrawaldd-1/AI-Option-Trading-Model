# Phase 15 — Automated Paper Trading Engine Acceptance Report

## Scope Implemented (Phases 15.1 – 15.6)
- **Phase 15.1:** 7 core paper trading PostgreSQL tables (`paper_accounts`, `paper_orders`, `paper_fills`, `paper_positions`, `paper_trades`, `paper_daily_summaries`, `paper_position_events`) and atomic capital/reservation invariants.
- **Phase 15.2:** Risk-gated paper entry execution (`execute_paper_entry`) using genuine `FYERS_LIVE_V3` ask + adverse slippage and `ESTIMATED_RESEARCH_SCHEDULE_V1` charges.
- **Phase 15.3:** Continuous bid-based MTM monitoring (`monitor_open_positions`), deterministic exit priority (`KILL_SWITCH_EXIT > MANDATORY_SQUARE_OFF > STOP_LOSS_EXIT > TARGET_EXIT > MAX_HOLDING_TIME_EXIT > MANUAL_EXIT`), and `15:15 IST` mandatory square-off.
- **Phase 15.4:** `PaperSession` & `PaperReconciliationReport` (`20261231_0020`), crash/restart recovery (`recover_paper_account_state`), independent timer-based deadline loop (`run_paper_deadline_tick`, `PaperDeadlineMonitorWorker`), `SET LOCAL lock_timeout = '5000ms'` row-lock hardening, and live pipeline/scheduler hooks.
- **Phase 15.5:** 16 authenticated `/api/v1/paper/*` REST endpoints (`X-Risk-Auth-Token`) and 512 MiB constrained container benchmark.
- **Phase 15.6:** Secure React Paper Trading Dashboard (`/paper-trading`) with in-memory operator unlock and responsive desktop/mobile layout.

## Safety & Frozen Model Verification
- Frozen primary candidate `full_99_baseline_control_binary_lr_906a5473` (`11d5.1.0`, `99` features, `15` min, raw threshold `0.35357199572141323`) and all three artifact SHA-256 checksums preserved unchanged.
- `PAPER_TRADING_ENABLED=false`, `PAPER_SESSION_AUTHORIZED=false`, `LIVE_TRADING_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`.
- `LOCAL_RESEARCH` (`nifty_options_ai`) has `0` rows across all 9 `paper_*` tables.

## Remaining Limitations & Genuine Market-Hours Requirements
- All Phase 15 tests and benchmarks used isolated test databases and controlled genuine-schema fixtures; genuine full-day live-market paper acceptance remains required before enabling `PAPER_TRADING_ENABLED=true`.
- Provisional 15-second quote freshness limit may reject illiquid strikes; `_PAPER_MONITOR_WORKER` uses process-local locking (multi-container deployments should add a DB lease).
