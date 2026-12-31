# Phase 16B & 16B.1 — Reliable Paper Trading Telegram Notifications

## 1. Overview
Phase 16B and 16B.1 implement an atomic, durable, outbox-backed Telegram notification and read-only command system for NIFTY Options Paper Trading.

- **Mode**: `PAPER TRADE — SIMULATED EXECUTION ONLY | Real Execution: DISABLED`
- **Outbox Table**: `paper_notification_outbox` (Alembic migrations `20261231_0022` and `20261231_0023`)
- **Transport**: Mocked in all automated tests and benchmarks until bot token rotation is completed by the owner.

## 2. Event Coverage Matrix

| Requested Event | Implemented Event / Status | Triggering Condition | Deduplication Key | Test Coverage |
|---|---|---|---|---|
| Session authorization | `PAPER_SESSION_AUTHORIZED` | `authorize_paper_session` commits authorization | `paper_sess_auth:{session_uid}:{timestamp}` | `test_phase16b_paper_telegram.py::test_02`, `test_phase16b1_acceptance.py::test_01` |
| Session start | `PAPER_SESSION_STARTED` | `run_paper_deadline_tick` >= 09:15 IST | `paper_sess_start:{account_uid}:{date}` | `test_phase16b1_acceptance.py::test_01` |
| Session authorization expiry | `PAPER_SESSION_EXPIRED` | `run_paper_deadline_tick` when `now >= expires_at` | `paper_sess_exp:{session_uid}` | `test_phase16b1_acceptance.py::test_01` |
| Session revocation | `PAPER_SESSION_REVOKED` | `revoke_paper_session` | `paper_sess_rev:{session_uid}:{revoked_at}` | `test_phase16b_paper_telegram.py::test_02` |
| Entry window opened (09:45 IST) | `PAPER_ENTRY_WINDOW_OPENED` | `run_paper_deadline_tick` between 09:45–14:45 IST | `paper_entry_open:{account_uid}:{date}` | `test_phase16b1_acceptance.py::test_01` |
| Entry window closed (14:45 IST) | `PAPER_ENTRY_CUTOFF_REACHED` | `run_paper_deadline_tick` >= 14:45 IST | `paper_entry_cutoff:{account_uid}:{date}` | `test_phase16b1_acceptance.py::test_01` |
| Mandatory square-off (15:15 IST) | `PAPER_MANDATORY_SQUARE_OFF` | `run_paper_deadline_tick` >= 15:15 IST | `paper_sqoff:{account_uid}:{date}` | `test_phase16b1_acceptance.py::test_01` |
| Session completion | `PAPER_SESSION_COMPLETED` | `run_paper_deadline_tick` >= 15:30 IST with 0 unresolved | `paper_sess_done:{account_uid}:{date}` | `test_phase16b1_acceptance.py::test_01` |
| Entry fill | `PAPER_ENTRY_FILLED` | Committed `PaperFill` inside authorized entry window | `paper_entry:{order_uid}` | `test_phase16b_paper_telegram.py::test_02`, `test_phase16b1_acceptance.py::test_03` |
| Exit fills (SL, Target, Max Hold, Manual, Kill-Switch, Mandatory SqOff) | `PAPER_EXIT_FILLED` (`exit_reason` field) | Committed exit `PaperTrade` for any of the 6 exit reasons | `paper_exit:{trade_uid}` | `test_phase16b_paper_telegram.py::test_02` |
| Daily loss limit | `PAPER_DAILY_LOSS_LIMIT` | `_auto_halt_kill_switch_if_breached` daily loss breach | `paper_risk_daily:{account_uid}:{date}` | `test_phase16b1_acceptance.py::test_02` |
| Weekly loss limit | `PAPER_WEEKLY_LOSS_LIMIT` | `_auto_halt_kill_switch_if_breached` weekly loss breach | `paper_risk_weekly:{account_uid}:{iso_week}` | `test_phase16b1_acceptance.py::test_02` |
| Maximum drawdown | `PAPER_MAX_DRAWDOWN` | `_auto_halt_kill_switch_if_breached` drawdown breach | `paper_risk_dd:{account_uid}:{date}` | `test_phase16b1_acceptance.py::test_02` |
| Kill-switch activation | `PAPER_KILL_SWITCH_HALT` | Kill switch transitions from `ACTIVE` to `HALTED` | `paper_ks_halt:{account_uid}:{reason}:{date}` | `test_phase16b1_acceptance.py::test_02` |
| Feed disconnect / stale quotes | `PAPER_STALE_FEED_OR_DISCONNECT` | State transition into disconnected or stale quote state | `paper_feed_degraded:{account_uid}:{date}:{reason}` | `test_phase16b1_acceptance.py::test_02` |
| Feed recovery | `PAPER_FEED_RECOVERED` | Transition back to `LIVE` after prior session degradation | `paper_feed_recovered:{account_uid}:{date}` | `test_phase16b1_acceptance.py::test_02` |
| Unresolved exposure | `PAPER_UNRESOLVED_EXPOSURE` | Position transitions to `UNRESOLVED_EXIT` | `paper_unres:{position_uid}:{date}` | `position_monitor.py` |
| Reconciliation failure | `PAPER_RECONCILIATION_FAILED` | `reconcile_daily_ledger` detects mismatch | `paper_recon_fail:{report_uid}` | `test_phase16b_paper_telegram.py::test_02` |
| Worker crash & recovery | `PAPER_WORKER_RECOVERY` + Phase 16A `WORKER_CRASH`/`WORKER_RECOVERY` | `recover_paper_account_state` releases stale reservations | `paper_recovery:{account_uid}:{orders}` | `lifecycle_and_reconciliation.py` |
| Resource warnings | Phase 16A `RESOURCE_EXHAUSTION_WARNING`, `DB_CAPACITY_WARNING` + `PAPER_RESOURCE_WARNING` | Resource/DB threshold alert | Event dedup key | `test_phase16a_telegram.py` |
| Pre-market readiness | Phase 16A `PRE_MARKET_READINESS` + `PAPER_PRE_MARKET_READY` | Pre-market scheduler readiness check | `PRE_MARKET_READINESS` | `test_phase16a_telegram.py` |
| Final reconciled daily report & Zero-trade report | `PAPER_DAILY_REPORT` (`[ZERO-TRADE SESSION]` when `completed_trades == 0`) | `generate_paper_daily_summary` | `paper_daily:{account_uid}:{date}` | `test_phase16b_paper_telegram.py::test_02`, `test_phase16b1_acceptance.py::test_01` |

## 3. Automatic Dispatcher Lifecycle & Delivery Guarantees
- `PaperOutboxDispatcherWorker` starts in FastAPI `lifespan` when `APP_ENV != "test"` and `TELEGRAM_ALERTS_ENABLED=True`, and stops cleanly on shutdown.
- **Two-phase claiming**:
  1. Short DB transaction (`FOR UPDATE SKIP LOCKED`, `priority ASC, id ASC`) marks due `PENDING`/`FAILED_RETRYABLE` or expired `CLAIMED` rows as `CLAIMED` with `claim_expires_at` and commits immediately — **no DB locks are held during external HTTP calls**.
  2. External Telegram HTTP `sendMessage` calls run outside DB transactions.
  3. Short DB transaction records `SENT`, `FAILED_RETRYABLE` (exponential backoff `min(60s, 5 * 2^attempts)` or HTTP 429 `Retry-After`), or `DEAD_LETTER`.
- **At-least-once semantics**: If the process crashes *after* Telegram returns HTTP 200 but *before* Phase C persists `SENT`, the expired `CLAIMED` row is recovered after `claim_expires_at` and re-delivered (possible duplicate external delivery after ambiguous network failure).
- **Backlog cap**: Non-critical (`priority > 1`) events are dropped with `overflow_dropped_count` incremented if backlog >= 500; critical (`priority == 1`) alerts are preserved.

## 4. Remaining Limitations
- Live Telegram delivery remains disabled (`TELEGRAM_ALERTS_ENABLED=False`) pending bot token rotation.
- Genuine market-hours validation (including uninterrupted raw-ingestion-to-entry evidence, multi-process OS-level lease fencing, and full market-load validation) remains pending.
