# Phase 11 — Machine Learning Architecture (`v1.0.0`)

## Overview
Phase 11 splits the ML workflow into three stages:
- **Phase 11A (Local Docker + PostgreSQL):** Point-in-time feature extraction, future-return labeling, data quality & leakage auditing, chronological session-based splitting (`60% / 15% / 10% / 15%` with purging & embargo), and immutable Parquet export (`data/ml_exports/dataset_v1.0.0/`).
- **Phase 11B (Google Colab):** Model training (`Majority`, `Trend`, `Logistic Regression`, `Random Forest`, `Gradient Boosting`, `XGBoost`, `LightGBM`, optional `Ensemble`), expanding-window walk-forward validation, probability calibration (`sigmoid` / `isotonic`), and model artifact export.
- **Phase 11C (Local FastAPI + React):** Versioned model registry (`ml_experiments`, `model_versions`), SHA-256 artifact verification, causal local inference (`NOT_TRAINED` until Colab training completes), drift monitoring, and `/ml` dashboard.

## Safety & Separation
- ML predicts future NIFTY underlying movement (`UP`, `DOWN`, `SIDEWAYS`) and does **not** copy Phase 10 `BUY_CE` / `BUY_PE` / `NO_TRADE` rules.
- `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, FYERS remains deferred.
