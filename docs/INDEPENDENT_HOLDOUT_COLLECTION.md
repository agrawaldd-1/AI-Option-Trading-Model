# Independent Holdout Collection

## Objective
Collect genuinely unseen, out-of-time market sessions for future independent evaluation without leaking holdout outcomes into model tuning or strategy thresholds.

## Safeguards
- `holdout_status` remains `INDEPENDENT_HOLDOUT_PENDING` until sufficient completed, quality-validated sessions are collected.
- `backend/app/services/live_data/holdout_collector.py` tracks session completeness, missing-candle counts, and feature coverage in `HoldoutCollectionReport`.
- `GET /api/v1/ml/holdout-readiness` exposes collection readiness counts without inspecting or returning holdout target outcomes.
- No model retraining or hyperparameter adjustment is permitted on holdout data.
