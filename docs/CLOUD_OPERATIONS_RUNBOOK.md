# Cloud Operations Runbook

## Daily Schedule (Asia/Kolkata, NSE Trading Days Only)
- **08:55 IST**: `pre_market_readiness` — checks memory, DB capacity, frozen checksums, running workers.
- **09:00 IST**: `auth_check` — verifies FYERS token; sends Telegram `FYERS_AUTH_REQUIRED` if expired so owner can re-authenticate from mobile/browser.
- **09:05 IST**: `warmup` — runs `initialize_live_upstream_warmup` causally.
- **09:10 IST**: `pre_market_report` — queues Telegram pre-market readiness report.
- **09:15 IST**: `start_session` — starts bounded read-only FYERS stream & `LIVE_SHADOW` inference when authorized.
- **15:30–15:40 IST**: `end_session`, `session_summary`, `cleanup_session` — stops worker, sends `END_OF_SESSION_SUMMARY`, restores safe defaults.

## Free-Tier Limitations
- Render Free Web Services spin down after 15 minutes of no inbound HTTP/WS traffic; uninterrupted 6.25-hour streaming cannot be guaranteed on a free web service without active traffic/WS keepalive and is subject to Render free-tier terms.
- Neon Free PostgreSQL scales to zero after 5 minutes of inactivity (~1–2s cold wake).
