# Telegram Notification Operations Runbook

## 1. Mandatory Activation Prerequisite: Bot Token Rotation
Before setting `TELEGRAM_ALERTS_ENABLED=true` in any environment:
1. Revoke the previous Telegram bot token via `@BotFather` (`/revoke`).
2. Generate a new bot token and update `TELEGRAM_BOT_TOKEN` in the target secret store (never commit tokens to Git).
3. Configure `TELEGRAM_CHAT_ID`, `TELEGRAM_ALLOWED_CHAT_IDS`, `TELEGRAM_ALLOWED_USER_IDS`, and a strong `TELEGRAM_WEBHOOK_SECRET`.
4. Run `POST /api/v1/notifications/telegram/smoke-test` with `X-Risk-Auth-Token` to verify delivery.

## 2. Outbox Monitoring & Operator Recovery
- **Inspect Outbox & Dispatcher Metrics**:
  `GET /api/v1/notifications/paper/outbox` (requires `X-Risk-Auth-Token`)
  Returns `dispatcher_health` (`cycles`, `total_sent`, `total_failed`, `total_dead_letter`, `overflow_dropped_count`, `last_cycle_latency_ms`, `last_error`) and recent outbox rows.
- **Manual Operator Dispatch**:
  `POST /api/v1/notifications/paper/dispatch?limit=25` (requires `X-Risk-Auth-Token`)
  Triggers an immediate bounded dispatch cycle for `PENDING`, `FAILED_RETRYABLE`, or expired `CLAIMED` rows.

## 3. Handling Failures, Rate Limits & Dead Letters
- **HTTP 429 (`Retry-After`)**: The dispatcher parses `Retry-After` / `parameters.retry_after` and schedules `next_retry_at` at or beyond the requested cooldown.
- **Expired Claims**: If a worker crashes mid-HTTP call, `CLAIMED` rows automatically become eligible for recovery once `claim_expires_at` passes. Note that an ambiguous network failure after Telegram accepted the message can result in a duplicate external delivery on recovery.
- **Dead-Letter Rows (`DEAD_LETTER`)**: Rows exceeding `max_attempts` transition to `DEAD_LETTER` so they do not block newer alerts. Operators can inspect `last_error` via `GET /api/v1/notifications/paper/outbox?status_filter=DEAD_LETTER`.
