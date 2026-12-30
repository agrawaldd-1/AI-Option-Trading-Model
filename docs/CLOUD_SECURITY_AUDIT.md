# Cloud Security Audit

- **Secrets & Env Isolation**: `.env` is gitignored; `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DATABASE_URL`, `FYERS_*` secrets, and `RISK_OPERATOR_API_KEY` are redacted by `redact_secrets()` and never returned in public health endpoints or frontend `VITE_` bundles.
- **Production Startup Validation**: `Settings.validate_production_settings()` enforces `DEBUG=False`, distinct >=32-char `SECRET_KEY` and `FYERS_TOKEN_ENCRYPTION_KEY`, >=24-char `RISK_OPERATOR_API_KEY`, `LIVE_TRADING_ENABLED=False`, and `FYERS_ORDER_EXECUTION_ENABLED=False`.
- **TLS Verification**: `build_connect_args` enforces `sslmode=require` on remote PostgreSQL (`CLOUD_OPERATIONAL`/`production`); `httpx.Client(..., verify=True)` is enforced for Telegram and FYERS requests.
- **Endpoint Auth**:
  - Public: `/api/v1/health/live`, `/api/v1/health/ready` (minimal status only).
  - Operator-protected (`X-Risk-Auth-Token`): `/api/v1/health/telemetry`, `/api/v1/notifications/telegram/status`, `/api/v1/notifications/telegram/smoke-test`, `/api/v1/scheduler/status`, `/api/v1/live/*`.
  - Scheduler-protected (`X-Scheduler-Secret` HMAC + 300s timestamp replay window + idempotency key): `/api/v1/scheduler/trigger`.
  - Telegram Webhook: `X-Telegram-Bot-Api-Secret-Token` + authorized `chat_id` allowlist.
