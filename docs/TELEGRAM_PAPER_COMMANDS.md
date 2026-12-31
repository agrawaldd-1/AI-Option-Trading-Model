# Telegram Read-Only Paper & Monitoring Commands

All commands are **strictly read-only**. No trading, order placement, kill-switch mutation, or configuration-changing commands exist.

## Authorization & Security Rules
- **Webhook Authentication**: `POST /api/v1/notifications/telegram/webhook` requires `X-Telegram-Bot-Api-Secret-Token` matching `TELEGRAM_WEBHOOK_SECRET` (constant-time `hmac.compare_digest`).
- **Authorized Chat IDs**: Only chat IDs in `TELEGRAM_CHAT_ID` / `TELEGRAM_ALLOWED_CHAT_IDS` are accepted. Unauthorized private chats, groups, supergroups, and channels are rejected.
- **Authorized Sender IDs**: When `TELEGRAM_ALLOWED_USER_IDS` is configured, `from.id` must match an allowed user ID even inside an authorized chat.
- **Duplicate Update Protection**: Replayed `update_id` values are deduplicated idempotently.
- **Rate Limiting & Bounded Output**: Commands are rate-limited per chat (`TELEGRAM_RATE_LIMIT_PER_MIN`) and replies are truncated to `<= 3900` characters with secrets redacted.

## Command Reference

| Command | Alias For | Description |
|---|---|---|
| `/portfolio` | `/paper_account` | Virtual capital, available cash, total equity, cost basis, gross/net realized P&L, unrealized P&L, drawdown |
| `/positions` | `/paper_positions` | Active `OPEN`, `PENDING_EXIT`, and `UNRESOLVED_EXIT` paper positions with mark, SL, and target |
| `/trades` | `/paper_trades` | Latest completed paper trades (or explicit `0 trades` notice) |
| `/pnl` | — | Daily, weekly, cumulative gross/net P&L, total charges, unrealized P&L, drawdown, and today's trade count |
| `/risk` | — | Kill-switch state, daily/weekly P&L, drawdown, consecutive losses, and unresolved exposure count |
| `/session` | `/paper_status` | Paper trading flags, today's session state, expiry time, entry/square-off windows, open/unresolved counts |
| `/reconciliation` | `/paper_recon` | Latest daily ledger reconciliation status (`PASSED`/`FAILED`) and resolution flag |
| `/help` | — | Lists all available read-only commands |
| `/status`, `/model`, `/market`, `/signals`, `/health`, `/errors`, `/report`, `/uptime` | Phase 16A | System health, frozen ML model metadata, FYERS auth & latest 5m candle, `LIVE_SHADOW` signals, feed health, gaps/errors, shadow report, process uptime |

## Example Messages

### Entry Notification (`PAPER_ENTRY_FILLED`)
```text
NIFTY AI — PAPER ENTRY FILLED
PAPER TRADE — SIMULATED EXECUTION ONLY | Real Execution: DISABLED
Time: 2026-12-30 10:15:00 IST
Account: PAPER_DEFAULT
Contract: NSE:NIFTY2710724000CE (BUY_CE)
Qty: 75 | Simulated Fill: 150.25
Frozen ML Movement Score: 0.481200
Cost Basis: 11268.75 | Entry Charges: 24.50
SL: 120.00 | Target: 200.00
Available Cash: 488706.75 | Equity: 500000.00
```

### Exit Notification (`PAPER_EXIT_FILLED`)
```text
NIFTY AI — PAPER EXIT FILLED
PAPER TRADE — SIMULATED EXECUTION ONLY | Real Execution: DISABLED
Time: 2026-12-30 10:25:00 IST
Account: PAPER_DEFAULT
Contract: NSE:NIFTY2710724000CE | Reason: TARGET_EXIT
Qty: 75 | Simulated Exit Fill: 180.00
Charges: Entry=24.50 | Exit=26.10 | Total=50.60
Gross P&L: 2231.25 | Net Realized P&L: 2180.65
Available Cash: 502180.65 | Equity: 502180.65
```

### Daily Report (`PAPER_DAILY_REPORT`, Zero-Trade Example)
```text
NIFTY AI — PAPER DAILY REPORT
PAPER TRADE — SIMULATED EXECUTION ONLY | Real Execution: DISABLED
Time: 2026-12-30 15:31:00 IST
Date: 2026-12-30 | Status: COMPLETED [ZERO-TRADE SESSION]
Equity: 500000.0000 (Open: 500000.0000) | Cash: 500000.0000
Trades: 0 | Win Rate: Unavailable (0 trades)
Gross P&L: 0.0000 | Net P&L: 0.0000 | Charges: 0.0000
Unresolved Exposure: 0 | Recon: PASSED
Model: full_99_baseline_control_binary_lr_906a5473
```
