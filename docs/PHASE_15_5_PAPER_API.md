# Phase 15.5 — Paper Trading REST APIs

All `/api/v1/paper/*` endpoints are **research/paper-only** (`execution_authorized=false`, `live_trading_enabled=false`, `fyers_order_execution_enabled=false`) and require operator authentication via `X-Risk-Auth-Token` (constant-time `hmac.compare_digest` against `RISK_OPERATOR_API_KEY`).

## Authentication & Security
- **Header:** `X-Risk-Auth-Token: <RISK_OPERATOR_API_KEY>` (never `SECRET_KEY`, never logged or returned in payloads).
- **Account Validation:** `account_uid` must match `^[A-Za-z0-9_-]{3,64}$`.
- **Pagination:** `limit` bounded to `[1, 200]`, `offset >= 0`.
- **Frontend Integration Plan (Phase 15.6):** Do not embed `RISK_OPERATOR_API_KEY` in `VITE_*` env vars or `localStorage`. Proxy operator actions through a server-side BFF/session-authenticated endpoint or prompt the operator at runtime in memory only.

## Read-Only Endpoints (`GET /api/v1/paper/...`)
- `GET /api/v1/paper/status?account_uid=PAPER_DEFAULT` — global flags, IST trading date, session lifecycle state, entry eligibility & blocking reasons, open/unresolved counts, reconciliation status, frozen model UID & checksum status.
- `GET /api/v1/paper/account?account_uid=PAPER_DEFAULT` — exact Decimal strings for `initial_capital`, `available_cash`, `reserved_cash`, `open_position_cost_basis`, `total_equity`, `realized_gross_pnl`, `realized_net_pnl`, `unrealized_pnl` (`null` if stale), `total_charges`, `peak_equity`, `drawdown_pct`, risk utilization, and `valuation_freshness_status`.
- `GET /api/v1/paper/positions` — paginated, filterable by `status` (`OPEN`, `PENDING_EXIT`, `CLOSED`, `UNRESOLVED_EXIT`).
- `GET /api/v1/paper/orders` — paginated, filterable by `status`, `session_date_ist`.
- `GET /api/v1/paper/fills` — paginated, filterable by `session_date_ist`.
- `GET /api/v1/paper/trades` — paginated, filterable by `session_date_ist`, `exit_reason`.
- `GET /api/v1/paper/sessions` — session authorization & lifecycle history.
- `GET /api/v1/paper/daily-summary` — durable `paper_daily_summaries` (`win_rate: null` on zero-trade days).
- `GET /api/v1/paper/reconciliation` — `paper_reconciliation_reports` & unresolved mismatches.
- `GET /api/v1/paper/equity-curve` — durable daily equity points (`fabricated_points: false`).
- `GET /api/v1/paper/unresolved-positions` — unresolved positions with last valid mark price, timestamp, and reason.

## Authenticated Operator Endpoints (`POST /api/v1/paper/...`)
- `POST /api/v1/paper/session/authorize` — date-bounded (`<= 15:35 IST`), NSE-calendar-validated, blocks if unresolved exposure or failed reconciliation exists.
- `POST /api/v1/paper/session/revoke` — immediately blocks new entries while preserving safe simulated exits.
- `POST /api/v1/paper/positions/{position_id}/exit` — authenticated manual simulated exit at genuine `FYERS_LIVE_V3` bid minus slippage (defers to `PENDING_EXIT` if no fresh quote).
- `POST /api/v1/paper/reconcile` — runs `reconcile_daily_ledger` without silently overwriting mismatches.
- `POST /api/v1/paper/kill-switch` — `HALT` or explicit `RESET` via authoritative risk kill switch.

## Sanitized Example (`GET /api/v1/paper/status`)
```json
{
  "paper_trading_enabled": false,
  "paper_session_authorized_flag": false,
  "live_trading_enabled": false,
  "fyers_order_execution_enabled": false,
  "trading_date_ist": "2026-12-31",
  "session_lifecycle_state": "NOT_AUTHORIZED",
  "session_authorized": false,
  "entry_eligible": false,
  "entry_blocking_reasons": ["PAPER_TRADING_DISABLED", "PAPER_SESSION_AUTHORIZED_FALSE", "PAPER_SESSION_NOT_AUTHORIZED"],
  "frozen_model_uid": "full_99_baseline_control_binary_lr_906a5473",
  "frozen_policy_version": "11d5.1.0",
  "frozen_checksums_matched": true
}
```

## Known Limitations
- Provisional 15s quote freshness limit (`PAPER_EXECUTION_QUOTE_FRESHNESS_MAX_SECONDS`) may reject illiquid strikes.
- Full-day live market-hours paper validation remains pending Phase 15.6+.
