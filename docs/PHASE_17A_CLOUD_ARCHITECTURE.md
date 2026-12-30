# Phase 17A — Zero-Cost Cloud Architecture

Status: `PHASE17A_TECHNICALLY_VERIFIED` | `CLOUD_LIVE_VALIDATION_PENDING` | `PHASE15_NOT_STARTED` | `REAL_TRADING_DISABLED`

## Free-Tier Stack ($0 / INR 0 Recurring)
1. **Backend**: Render Free Web Service (`render.yaml`, `backend/Dockerfile.prod`) — 512 MB RAM, ~0.1 CPU, 750 free instance hours/month. Note: Free Web Services spin down after 15 minutes of no inbound HTTP/WS traffic (~1 min cold start); no free background workers are available.
2. **Database**: Neon Free PostgreSQL (`CLOUD_OPERATIONAL` profile) — 1 GB storage/project, 100 CU-hours/month, mandatory 5-minute scale-to-zero, TLS `sslmode=require`.
3. **Frontend**: Vercel Hobby (Free, personal/non-commercial research use only; `frontend/vercel.json`) — 100 GB Fast Data Transfer, 100 deployments/day.
4. **Scheduler**: cron-job.org Free — down to 1-minute intervals, 30s HTTP timeout, 25 consecutive failure disable threshold.
5. **External Monitoring**: UptimeRobot Free — up to 50 monitors, 5-minute check interval against `/api/v1/health/live` and `/api/v1/health/ready`.

## Non-Negotiable Safety Locks
- `LIVE_TRADING_ENABLED=false`, `FYERS_ORDER_EXECUTION_ENABLED=false`, `FYERS_DATA_ENABLED=false`, `LIVE_PIPELINE_INFERENCE_ENABLED=false`.
- Frozen model `full_99_baseline_control_binary_lr_906a5473` (policy `11d5.1.0`, 99 features, 15m horizon, raw threshold `0.35357199572141323`) preserved untouched.
