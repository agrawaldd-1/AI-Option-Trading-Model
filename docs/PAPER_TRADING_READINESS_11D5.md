# Phase 11D.5 — Final Research Candidate Freezing, Registration & Paper-Trading Readiness

**Policy Version:** `11d5.1.0`  
**Status:** `RESEARCH_ONLY` (`INDEPENDENT_HOLDOUT_PENDING`, `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, FYERS deferred, Phase 12 not started)

---

## 1. Verified Research Results & Candidate Retention
- Verified `nifty_ml_11d3_11d4_research_results.zip` (SHA-256 `371a9f4bf2aafb718fb1e198385d1036b339ceae9e89faba52cb71f8d63cb433`).
- Independently reconciled all `32` rows of `candidate_comparison_report.csv` against `matched_row_predictions.parquet` (`2,693` rows across `eval_fold` 2 and 3).
- **Retained Primary Candidate:** `full_99_baseline_control_binary_lr_906a5473` (`NO_COMBINED_POLICY_DEMONSTRATED_ROBUST_INCREMENTAL_IMPROVEMENT`).
- **Preserved Challengers:** Models A, B, C, D and all 6 registered `RESEARCH_CANDIDATE` models remain preserved without retraining.

## 2. Frozen Research Prediction Policy (`configs/frozen_research_policy_11d5.json`)
- **Raw Movement-Score Artifact (Policy Decision):** `binary_movement_pipeline.joblib` (SHA-256 `acc2c97787e0fcb4c6ac51481745dab3fb12e630e6c83d65aeac7e39ac598bd1`).
- **Calibrated Movement-Probability Artifact (Audit / Reference Only):** `binary_movement_calibrator_sigmoid.joblib` (SHA-256 `906a5473700e41daa1c9054a249745fa02a9273cb18874a7286ac02f226a23d3`).
- **Canonical Feature Schema:** `feature_schema.json` (`99` features, SHA-256 `e61c5a5e5b529675c072d6fdf38d76faaa808457c29372021d9b0b4a54c96a21`).
- **Dataset & Dependencies:** `dataset_v1.1.1_15m_spot_directional_737715a001`, `meta_dataset_v1.0.1`, Python `3.13.18`, NumPy `2.4.6`, pandas `2.2.3`, scikit-learn `1.6.1`, joblib `1.6.0`.
- **Single Frozen Operating Point (Nominal 30% Target Coverage):**
  - `score_type = "RAW_MOVEMENT_SCORE"` (`binary_movement_pipeline.joblib`)
  - `threshold_value = 0.35357199572141323` (70th percentile on `meta_dataset_v1.0.1/validation.parquet`, `2,193` rows, `2024-12-05T04:35:00+00:00` to `2025-08-21T09:05:00+00:00`)
  - Verified model training ended `2024-12-04T09:40:00+00:00` strictly before the development scoring period (`fitted_before_scoring_period = true`, `calibrated_threshold_reused = false`, `holdout_inspected = false`).

## 3. Inference & Audit Readiness
- `evaluate_frozen_research_decision` (`backend/app/services/ml/inference/__init__.py`) and `GET /api/v1/ml/research-decision/latest` / `POST /api/v1/ml/research-decision/evaluate` emit auditable decisions with `model_uid`, `policy_version`, artifact checksums, `decision_timestamp`, `available_at`, `feature_availability`, `raw_movement_score`, `calibrated_movement_probability`, `threshold_value`, `strategy_direction`, and `rejection_reasons`.
- Incomplete, stale (`> 10m`), pre-candle-close, future-available, non-finite (`NaN`/`inf`), or schema-incompatible inputs are fail-closed with `decision = "REJECTED"`.
- Every response includes `interpretation_notice`: *"Movement score/probability is not directional accuracy and not an options win probability."*

## 4. Independent Holdout Protocol (Post-`2026-11-09`)
- **Eligibility Gate:** Requires `>= 60` genuinely unseen post-`2026-11-09` IST trading sessions (`eligible_sessions_available = 0` currently in DB -> `INDEPENDENT_HOLDOUT_PENDING`).
- **Strict Non-Tuning Rule:** Holdout labels must not be inspected or used for threshold/model tuning (`tune_on_holdout_allowed = false`).
- **Acceptance Criteria:** Positive paired per-eligible-opportunity direction-adjusted return difference vs `strategy_alone`, movement precision lift over `strategy_alone`, zero leakage violations, and `<= 5%` rejected/missing feature rate.
- **Limitations:** Spot movement ranking does not prove options contract profitability; live options chain, bid-ask spreads, and FYERS feed remain deferred.

## 5. Paper-Trading Monitoring, Drift, Versioning & Phase 12 Interfaces
- **Prediction Logging:** Every inference call logs `model_uid`, `policy_version`, `decision_timestamp`, `available_at`, `raw_movement_score`, `calibrated_movement_probability`, `decision`, and `rejection_reasons` to `model_predictions`.
- **Feature & Score Drift Detection:** `compute_score_and_feature_drift` (`backend/app/services/ml/monitoring/__init__.py`) computes Population Stability Index (PSI) and mean shift against the frozen development baseline (`WARN` at `PSI >= 0.10`, `ALERT` at `PSI >= 0.25`).
- **Model-Version Tracking & Rollback:** `configs/frozen_research_policy_11d5.json` pins exact SHA-256 checksums; `rollback_target = "STRATEGY_ONLY_NO_ML_FILTER"` disables ML filtering cleanly without altering Phase 10.3 strategy evaluation.
- **Phase 12 Interface Contract (Deferred Until Approval):** Downstream risk management, options backtesting, and simulated paper execution consume `evaluate_frozen_research_decision` outputs (`decision`, `strategy_direction`, `raw_movement_score`, `threshold_value`, `execution_authorized=false`) alongside Phase 8.1 options chain & contract selection, without assuming options win probability or enabling live orders.

## 6. Risk Management Engine Interface Contract (Pre-Phase 12)
- **Authoritative Input Endpoints:**
  - `GET /api/v1/ml/research-decision/latest` — server-UTC latest-market frozen decision (`STALE_FEATURE_VECTOR` fail-closed when latest candle exceeds `10m` staleness).
  - `POST /api/v1/ml/research-decision/replay` — causal historical replay requiring explicit `as_of_timestamp`.
  - `POST /api/v1/ml/research-decision/evaluate` — **diagnostic-only** (`diagnostic_only: true`, `authoritative: false`, not persisted to `ml_research_decision_logs`).
- **Audit Persistence:** Authoritative calls log idempotently to `ml_research_decision_logs` (`mode`, `as_of_timestamp`, `inference_timestamp`, `model_uid`, `policy_version`, `raw_movement_score`, `calibrated_movement_probability`, `threshold_value`, `strategy_direction`, `strategy_name`, `decision`, `rejection_reasons_json`, `feature_provenance_json`).
- **Operational Honesty:** `logging_operational = true`; `rollback_operational = false` until automated filter bypass is wired and verified in Phase 12+.
- **Risk Engine Consumption Rules:** Downstream risk management must check `decision == "ALLOW_RESEARCH_SIGNAL"`, `authoritative is True`, `execution_authorized is False` (for research/paper mode), and independently enforce capital, daily loss, max-positions, spread, and contract-eligibility gates before any simulated paper trade.
