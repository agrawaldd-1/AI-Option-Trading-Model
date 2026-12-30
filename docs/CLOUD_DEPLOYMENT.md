# Cloud Deployment Guide ($0 Free Tier)

1. **Neon Free PostgreSQL**:
   - Create an isolated project (`nifty_options_cloud_ops`) on Neon Free (1 GB storage, 100 CU-hours/mo).
   - Run `alembic upgrade head` against the Neon connection string (`sslmode=require`).
   - Run `bootstrap_cloud_operational_db(local_db, cloud_db)` to copy only the required warm-up candles (`800` `5m`, `250` `15m`/`1h`/`1d`), index instruments, and frozen model metadata (~15–30 MB).
2. **Render Free Web Service**:
   - Connect `agrawaldd-1/AI-Option-Trading-Model` using `render.yaml` (`plan: free`, `backend/Dockerfile.prod`, health check `/api/v1/health/live`).
   - Set secret env vars in Render dashboard (`DATABASE_URL`, `SECRET_KEY` >=32 chars, `RISK_OPERATOR_API_KEY` >=24 chars, `SCHEDULER_SECRET`, `FYERS_CLIENT_ID`, `FYERS_SECRET_KEY`, `FYERS_TOKEN_ENCRYPTION_KEY` >=32 chars, `FYERS_REDIRECT_URI=https://<render-app>.onrender.com/api/v1/broker/auth/callback`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `CORS_ORIGINS`).
   - Keep `LIVE_TRADING_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, `FYERS_DATA_ENABLED=false`, `LIVE_PIPELINE_INFERENCE_ENABLED=false`.
3. **FYERS Developer Portal**:
   - Add the Render HTTPS callback URL (`https://<render-app>.onrender.com/api/v1/broker/auth/callback`) to your FYERS app while retaining `http://127.0.0.1:8001/api/v1/broker/auth/callback` for local use.
4. **Vercel Hobby Frontend**:
   - Deploy `frontend/` with `VITE_API_BASE_URL=https://<render-app>.onrender.com/api/v1` (`frontend/vercel.json`).
5. **cron-job.org & UptimeRobot Free**:
   - Configure UptimeRobot 5-minute monitor on `https://<render-app>.onrender.com/api/v1/health/live`.
   - Configure cron-job.org (IST `Asia/Kolkata`) to `POST https://<render-app>.onrender.com/api/v1/scheduler/trigger` with `X-Scheduler-Secret`, `X-Scheduler-Timestamp`, and `X-Idempotency-Key` headers (never put secrets in URLs).
