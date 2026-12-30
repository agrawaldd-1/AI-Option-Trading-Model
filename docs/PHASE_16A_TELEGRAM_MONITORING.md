# Phase 16A — Telegram Research Monitoring

Status: `PHASE16A_COMPLETE` | Execution: `DISABLED` (`LIVE_TRADING_ENABLED=false`)

## Architecture
- Service: `backend/app/services/notifications/telegram.py` (`TelegramNotifier`, `get_telegram_notifier`, `redact_secrets`, `handle_telegram_command`)
- API: `backend/app/api/v1/notifications.py`
  - `GET /api/v1/notifications/telegram/status` (requires `X-Risk-Auth-Token`)
  - `POST /api/v1/notifications/telegram/smoke-test` (requires `X-Risk-Auth-Token`)
  - `POST /api/v1/notifications/telegram/webhook` (verifies `X-Telegram-Bot-Api-Secret-Token` and `TELEGRAM_ALLOWED_CHAT_IDS` / `TELEGRAM_CHAT_ID`)

## Safety & Delivery Guarantees
- Non-blocking bounded `queue.Queue(maxsize=256)` with a single daemon sender thread.
- Explicit `httpx` timeout (`TELEGRAM_REQUEST_TIMEOUT=10s`), TLS verification enabled, bounded retries (`TELEGRAM_MAX_RETRIES=3`) with exponential backoff.
- Sliding-window rate limiting (`TELEGRAM_RATE_LIMIT_PER_MIN=20`) and duplicate suppression (`TELEGRAM_DEDUP_WINDOW_SEC=300`).
- Secret redaction masks Telegram bot tokens, chat IDs, database credentials, FYERS secrets, and operator keys.
- Telegram failures never crash the market worker or alter ML/strategy decisions.

## Supported Events (17)
`SYSTEM_STARTUP`, `PRE_MARKET_READINESS`, `FYERS_AUTH_SUCCESS`, `FYERS_AUTH_REQUIRED`, `WARMUP_COMPLETED`, `MARKET_SESSION_STARTED`, `SHADOW_SIGNAL` (only actionable `BUY_CE`/`BUY_PE`, never ticks or ordinary `NO_TRADE`), `CRITICAL_FEATURE_FAILURE`, `WS_DISCONNECT`, `WS_RECONNECT`, `DATA_GAP`, `WORKER_CRASH`, `WORKER_RECOVERY`, `RESOURCE_EXHAUSTION_WARNING`, `DB_CAPACITY_WARNING`, `END_OF_SESSION_SUMMARY`, `CLEAN_SHUTDOWN`.

## Read-Only Commands
Authorized chats only: `/status`, `/model`, `/market`, `/signals`, `/health`, `/errors`, `/report`, `/uptime`. No trading, execution, shell, or arbitrary SQL commands exist.

## Smoke Test Evidence
- Live smoke test sent via `TelegramNotifier.send_message(..., force=True)`: `{"sent": true, "status_code": 200}`.
- Unit/integration tests: `backend/tests/test_phase16a_telegram.py` (4/4 passed).
