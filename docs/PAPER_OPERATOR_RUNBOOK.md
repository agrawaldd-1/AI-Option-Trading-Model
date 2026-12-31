# Paper Trading Operator Runbook

## 1. Session Authorization Procedure
1. Verify `LIVE_TRADING_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, and `GET /api/v1/paper/status` shows `frozen_checksums_matched: true` and `unresolved_exposure_count: 0`.
2. Authorize the trading session via `POST /api/v1/paper/session/authorize` with `X-Risk-Auth-Token`, `account_uid`, and `session_date_ist`. Authorization automatically expires no later than `15:35 IST` on `session_date_ist`.

## 2. Emergency Entry Halt Procedure
- **Option A (Revoke Session):** `POST /api/v1/paper/session/revoke` with `reason`. Immediately blocks new entries while preserving simulated exit monitoring.
- **Option B (Kill Switch):** `POST /api/v1/paper/kill-switch` with `{"account_uid": "PAPER_DEFAULT", "action": "HALT", "reason": "..."}`. Blocks new entries and triggers `KILL_SWITCH_EXIT` on open positions.

## 3. Manual Simulated Exit Procedure
- Call `POST /api/v1/paper/positions/{position_id}/exit` with `X-Risk-Auth-Token` and `reason`.
- Requires a genuine fresh `FYERS_LIVE_V3` executable bid quote; if unavailable, the position moves to `PENDING_EXIT` (never fabricated).

## 4. Unresolved Exposure & Daily Reconciliation Workflow
- Any position still unclosed at `15:30 IST` transitions to `UNRESOLVED_EXIT` and blocks next-day entries until inspected and resolved.
- Run `POST /api/v1/paper/reconcile` to verify zero drift across `PaperAccount`, `PaperOrder`, `PaperFill`, `PaperPosition`, `PaperTrade`, and `RiskCapitalAccount`.
- Unexplained `FAILED` reconciliation reports block all new entries until explicitly resolved by an authenticated operator (`resolve_reconciliation_report`).
