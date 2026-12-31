# Phase 16B — Reliable Paper Trading Telegram Notifications

## Durable Outbox Architecture (`paper_notification_outbox`, Alembic `20261231_0022`)
- **Idempotent Persistence:** `enqueue_paper_notification` persists secret-redacted messages with a unique `dedup_key` (`on_conflict_do_nothing` on PostgreSQL) so retries and restarts never duplicate alerts.
- **Retry, Backoff & Dead-Letter:** `dispatch_pending_paper_notifications` uses `FOR UPDATE SKIP LOCKED`, exponential backoff (`5 * 2^attempts`s capped at `60`s), and transitions exhausted items (`attempts >= max_attempts`) to `DEAD_LETTER`.
- **Mocked Transport Mode:** Live Telegram transport remains disabled (`TELEGRAM_ALERTS_ENABLED=false`) pending bot token rotation; all Phase 16B tests verify delivery using `httpx.MockTransport`.

## Supported Paper Event Types (`PAPER_NOTIFICATION_EVENTS`)
- `PAPER_ENTRY_FILLED`, `PAPER_EXIT_FILLED`, `PAPER_EXIT_PENDING`, `PAPER_UNRESOLVED_EXPOSURE`
- `PAPER_SESSION_AUTHORIZED`, `PAPER_SESSION_REVOKED`, `PAPER_ENTRY_CUTOFF_REACHED`, `PAPER_MANDATORY_SQUARE_OFF`
- `PAPER_KILL_SWITCH_HALT`, `PAPER_RECONCILIATION_FAILED`, `PAPER_STALE_FEED_OR_DISCONNECT`, `PAPER_DAILY_REPORT`

## Read-Only Telegram Commands (Authorized Chat IDs Only)
- `/paper_status`, `/paper_account`, `/paper_positions`, `/paper_trades`, `/paper_summary`, `/paper_recon`
- Protected by `TelegramNotifier.is_authorized_chat` and `X-Telegram-Bot-Api-Secret-Token` on `POST /api/v1/notifications/telegram/webhook`.
- Outbox inspection & manual dispatch endpoints (`GET /api/v1/notifications/paper/outbox`, `POST /api/v1/notifications/paper/dispatch`) require `X-Risk-Auth-Token`.
