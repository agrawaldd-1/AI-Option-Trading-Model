# Phase 15 — Automated Paper Trading Engine Acceptance Report

## Scope Implemented (Phases 15.1 – 15.7)
- **Phase 15.1:** 7 core paper trading PostgreSQL tables (`paper_accounts`, `paper_orders`, `paper_fills`, `paper_positions`, `paper_trades`, `paper_daily_summaries`, `paper_position_events`) and atomic capital/reservation invariants.
- **Phase 15.2:** Risk-gated paper entry execution (`execute_paper_entry`) using genuine `FYERS_LIVE_V3` ask + adverse slippage and `ESTIMATED_RESEARCH_SCHEDULE_V1` charges.
- **Phase 15.3:** Continuous bid-based MTM monitoring (`monitor_open_positions`), deterministic exit priority (`KILL_SWITCH_EXIT > MANDATORY_SQUARE_OFF > STOP_LOSS_EXIT > TARGET_EXIT > MAX_HOLDING_TIME_EXIT > MANUAL_EXIT`), and `15:15 IST` mandatory square-off.
- **Phase 15.4:** `PaperSession` & `PaperReconciliationReport` (`20261231_0020`), crash/restart recovery (`recover_paper_account_state`), independent timer-based deadline loop (`run_paper_deadline_tick`, `PaperDeadlineMonitorWorker`), `SET LOCAL lock_timeout = '5000ms'` row-lock hardening, and live pipeline/scheduler hooks.
- **Phase 15.5:** 16 authenticated `/api/v1/paper/*` REST endpoints (`X-Risk-Auth-Token`).
- **Phase 15.6:** Secure React Paper Trading Dashboard (`/paper-trading`) with in-memory operator unlock and responsive desktop/laptop/tablet/mobile layout.
- **Phase 15.7 (Final Local Acceptance & Safety Hardening):**
  - **A1:** Durable DB-backed worker lease (`paper_worker_leases`, Alembic `20261231_0021`) with atomic acquisition, heartbeat renewal, expiry takeover, and clean release.
  - **A2:** Integrated E2E verification using actual frozen joblib model (`evaluate_frozen_research_decision`) + actual Risk Engine (`evaluate_risk_decision`) -> paper entry -> position monitor -> exit -> ledger reconciliation -> daily summary -> REST API readback.
  - **A3:** 30-minute (`1801.71s`, `688` cycles) sustained benchmark under `--memory=512m --memory-swap=512m`: `idle_rss_mb=282.87`, `active_rss_mb=284.81`, `peak_rss_mb=284.98`, `mem_growth_mb=1.94`, `avg_cycle_ms=118.55`, `max_cycle_ms=368.25`, `oom_restarts=0`.
  - **A4:** Visual verification across Desktop (`1440x900`), Laptop (`1366x768`), Tablet (`768x1024`), and Mobile (`390x844`) viewports via headless Chrome.

## Safety & Frozen Model Verification
- Frozen primary candidate `full_99_baseline_control_binary_lr_906a5473` (`11d5.1.0`, `99` features, `15` min, raw threshold `0.35357199572141323`) and all three artifact SHA-256 checksums preserved unchanged.
- `PAPER_TRADING_ENABLED=false`, `PAPER_SESSION_AUTHORIZED=false`, `LIVE_TRADING_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`.
- `LOCAL_RESEARCH` (`nifty_options_ai`) has `0` rows across all 10 `paper_*` tables.

## Verdicts
1. **Phase 15 Implementation Completeness:** **COMPLETE**
2. **Phase 15 Local Technical Acceptance:** **PASSED** (controlled fixtures, isolated test DB, 30-min 512 MiB benchmark, full backend & frontend regression)
3. **Genuine Market-Hours Acceptance:** **PENDING** (remains pending until an actual live-market-hours paper session is executed and reviewed)
