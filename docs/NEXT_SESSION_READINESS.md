# Next Trading Session Readiness (`2026-12-31` IST)

- **Trading Day Verification**: `is_nse_trading_day(date(2026, 12, 31))` = `(True, None)` (Thursday).
- **Local Pre-Checks**:
  - `LIVE_TRADING_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, `FYERS_DATA_ENABLED=false`, `LIVE_PIPELINE_INFERENCE_ENABLED=false`.
  - Frozen model checksums verified (`906a5473...`, `acc2c977...`, `e61c5a5e...`).
  - Telegram smoke test passed (`HTTP 200`).
  - 512 MiB container memory benchmark passed (`238.48 MiB` steady-state RSS).
  - 1,000-row development parity passed (`0.0` max diff).
- **Pending Manual Owner Actions for Unattended Cloud Execution**:
  1. Provision Neon Free DB + run `alembic upgrade head` + `bootstrap_cloud_operational_db`.
  2. Create Render Free Web Service (`render.yaml`) & set secrets.
  3. Register Render HTTPS callback URL in FYERS Developer Portal & complete daily FYERS OAuth login before 09:15 IST.
  4. Deploy Vercel Hobby frontend (`frontend/vercel.json`) with `VITE_API_BASE_URL`.
  5. Configure cron-job.org schedules and UptimeRobot 5-minute monitor.
