# Model Card — NIFTY Options AI Movement Probability Research Candidates

- **Model Status:** `RESEARCH_CANDIDATE` / `RESEARCH_ONLY` (`production_approved = false`, `execution_authorized = false`, `LIVE_TRADING_ENABLED = false`)
- **Holdout Status:** `INDEPENDENT_HOLDOUT_PENDING` (existing `test.parquet` through `2026-11-09` is not used as independent holdout evidence; single-shot evaluation is frozen for post-`2026-11-09` unseen data).
- **Dataset:** `dataset_v1.1.1_15m_spot_directional_737715a001` (`15m` NIFTY 5M spot + causal breadth, sector, and directional-price features).
- **Candidate Hierarchy (15m Unweighted Logistic Regression):**
  - **Primary Candidate:** `full_99_baseline_control` (binary Logistic Regression)
  - **Challenger:** `challenger_148_all_enriched` (binary Logistic Regression)
  - **Compact Benchmark:** `compact_48_sector_enriched`
- **Artifact Bundle Provenance:** `nifty_ml_11b11_research_candidates.zip` (`1,194,653` bytes, SHA-256 `cb12b16225ffa4172164b8ec06bff963aaf8387bb5789e4dbee5d07cc1f42483`), imported into PostgreSQL with all **6** calibrated `RESEARCH_CANDIDATE` models (`binary_movement_calibrator_sigmoid.joblib` and `multiclass_movement_calibrator_sigmoid.joblib` across `full_99_baseline_control`, `compact_48_sector_enriched`, and `challenger_148_all_enriched`).
- **Runtime & Portability:** `scikit-learn==1.6.1`, `joblib==1.5.0`; `MulticlassToBinaryMoveWrapper(ClassifierMixin, BaseEstimator)` in `backend/app/services/ml/wrappers.py`; `predict_research_probabilities` enforces primary model selection (`full_99_baseline_control_binary_lr_`), checksums, canonical feature order, `available_at <= decision_timestamp`, staleness limits, and probability array/class-order validation.
- **Intended Use & Out-of-Scope:** Research-only movement probability estimation and OOF strategy-context filtering (`evaluate_strategy_with_ml_oof`). **Never** claims options contract profitability from underlying NIFTY spot returns; live order execution and Phase 12 remain disabled.
