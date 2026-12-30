# Cloud Rollback Procedure

1. **Immediate Runtime Safe Stop**:
   - Call `POST /api/v1/scheduler/trigger` with `{"action": "cleanup_session", "dry_run": false}` (or `POST /api/v1/live/stop`) to terminate any active worker.
   - Set `FYERS_DATA_ENABLED=false` and `LIVE_PIPELINE_INFERENCE_ENABLED=false` in Render environment variables.
2. **Code Rollback**:
   - Previous verified local baseline commit on `main`: `7fc78a7`.
   - Revert or redeploy Render to `7fc78a7` without touching `LOCAL_RESEARCH` or `CLOUD_OPERATIONAL` PostgreSQL tables.
3. **Database Protection**:
   - Never run `docker compose down -v` or destructive migrations against `nifty_options_ai` (`LOCAL_RESEARCH`).
