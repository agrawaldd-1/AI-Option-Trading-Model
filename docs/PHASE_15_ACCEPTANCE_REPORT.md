# Phase 15 — Automated Paper Trading Engine Acceptance Report

## Scope Implemented (Phases 15.1 – 15.7 Closure)
- **Phase 15.1:** 7 core paper trading PostgreSQL tables (`paper_accounts`, `paper_orders`, `paper_fills`, `paper_positions`, `paper_trades`, `paper_daily_summaries`, `paper_position_events`) and atomic capital/reservation invariants.
- **Phase 15.2:** Risk-gated paper entry execution (`execute_paper_entry`) using genuine `FYERS_LIVE_V3` ask + adverse slippage and `ESTIMATED_RESEARCH_SCHEDULE_V1` charges.
- **Phase 15.3:** Continuous bid-based MTM monitoring (`monitor_open_positions`), deterministic exit priority (`KILL_SWITCH_EXIT > MANDATORY_SQUARE_OFF > STOP_LOSS_EXIT > TARGET_EXIT > MAX_HOLDING_TIME_EXIT > MANUAL_EXIT`), and `15:15 IST` mandatory square-off.
- **Phase 15.4:** `PaperSession` & `PaperReconciliationReport` (`20261231_0020`), crash/restart recovery (`recover_paper_account_state`), independent timer-based deadline loop (`run_paper_deadline_tick`, `PaperDeadlineMonitorWorker`), `SET LOCAL lock_timeout = '5000ms'` row-lock hardening, and live pipeline/scheduler hooks.
- **Phase 15.5:** 16 authenticated `/api/v1/paper/*` REST endpoints (`X-Risk-Auth-Token`).
- **Phase 15.6:** Secure React Paper Trading Dashboard (`/paper-trading`) with in-memory operator unlock and responsive desktop/laptop/tablet/mobile layout.
- **Phase 15.7 (Final Local Acceptance & Closure):**
  - **Worker Lease & Stale-Owner Fencing:** `paper_worker_leases` (`20261231_0021`) + `verify_paper_worker_lease_owner` fences expired owners from executing `run_paper_deadline_tick` (`STALE_LEASE_OWNER_FENCED`).
  - **Integrated Pipeline E2E:** Verified raw market tick ingestion (`LiveTickProcessor`, `LiveCandleAggregator`, `persist_completed_candle`, `run_upstream_analysis_for_completed_candle`), natural `NO_TRADE`/rejection paths without overrides, actual frozen joblib ML inference (`evaluate_frozen_research_decision`), actual Risk Engine (`evaluate_risk_decision`), paper entry/exit, reconciliation, daily summary, and REST API readback.
  - **30-Minute Integrated Streaming Benchmark (`--memory=512m --memory-swap=512m`):** `1802.35s`, `681` cycles, `681` option quotes persisted, `6` completed candles, `69` actual frozen ML inferences, `11` simulated reconnects, `0` dropped events, `idle_rss_mb=283.67`, `active_rss_mb=302.34`, `peak_rss_mb=302.34`, `mem_growth_mb=18.67`, `cpu_sec=55.55` (`3.08%`), `avg_cycle_ms=146.39`, `max_cycle_ms=1051.28`, `oom_restarts=0`.
  - **Visual Verification:** Headless Chrome screenshots verified at Desktop (`1440x900`), Laptop (`1366x768`), Tablet (`768x1024`), and Mobile (`390x844`).

## Safety & Frozen Model Verification
- Frozen primary candidate `full_99_baseline_control_binary_lr_906a5473` (`11d5.1.0`, `99` features, `15` min, raw threshold `0.35357199572141323`) and all three artifact SHA-256 checksums preserved unchanged.
- `PAPER_TRADING_ENABLED=false`, `PAPER_SESSION_AUTHORIZED=false`, `LIVE_TRADING_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`.
- `LOCAL_RESEARCH` (`nifty_options_ai`) has `0` rows across all 10 `paper_*` tables.

## Verdicts
1. **Phase 15 Implementation Completeness:** **COMPLETE**
2. **Phase 15 Local Technical Acceptance:** **PASSED**
3. **Genuine Market-Hours Acceptance:** **PENDING** (remains pending until an actual live-market-hours paper trading session is executed and verified)

## Remaining Phase 15 Validation Limitations
- Successful uninterrupted raw-ingestion-to-entry evidence under genuine live market hours remains pending.
- Multi-process OS-level lease fencing verification across separate container processes remains pending.
- Full market-load validation under genuine live option-chain tick volume remains pending.
