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

## Phase 11C.2 — Inference Parity & OOF Strategy Validation Results
- **Model-Loading Parity (10 Colab Fixtures):** `max_abs_error = 4.82e-07` (`full_99_baseline_control_binary_lr_906a5473` vs `inference_parity_fixtures.json`, SHA-256 `0fc9edb15cf3cd1fa55562fb468c855cd62c6c609c6378a1decb2cfba2de4873`).
- **Feature-Generation Parity (Shared `point_in_time.py` Path):** `max_abs_diff = 0.0` across all 99 features on all 10 fixture timestamps + 5 development-session timestamps (`15/15` reconstructed rows).
- **Timestamp Semantics:** Explicit separation of `decision_timestamp` (candle start) and `available_at` (candle close `>= decision_timestamp + 5m`); predictions before candle close fail closed with `PREDICTION_BEFORE_CANDLE_CLOSE`.
- **OOF Strategy Integration (Fold 3, `1,332` `BUY_CE`/`BUY_PE` signals, `22,540/22,540` ledger join coverage, `RAW_OOF_SCORE` thresholds learned on Folds 1–2):**
  - `STRATEGY_ONLY`: `1,332` signals (`100%`), movement precision `0.2860`, directional agreement `0.1396`, direction-adjusted spot return `+0.000009`.
  - `full_99_baseline_control`: `493` signals (`37.01%`, `839` rejected), movement precision `0.4848` (95% CI `[0.3808, 0.5129]`), directional agreement `0.2454`, direction-adjusted spot return `+0.000058` (`options_profitability_claimed=false`).
  - `challenger_148_all_enriched`: `486` signals (`36.49%`, `846` rejected), movement precision `0.4815`, directional agreement `0.2407`, direction-adjusted spot return `+0.000040`.
  - `compact_48_sector_enriched`: `533` signals (`40.02%`, `799` rejected), movement precision `0.4165`, directional agreement `0.2045`, direction-adjusted spot return `+0.000040`.

## Phase 11D.1 — Strategy-Conditioned Meta-Labeling Dataset (`meta_dataset_v1.0.0`)
- **Complementary Scope:** Strategy-conditioned meta-dataset (`12,559` accepted `BUY_CE`/`BUY_PE` opportunities across all 9 Phase 10.3 strategies) predicting `CORRECT_DIRECTION` / `WRONG_DIRECTION` / `NO_MOVEMENT` over 15m horizon; preserves the 99-feature binary movement model as immutable baseline.
- **Safety & Limitations:** `RESEARCH_ONLY`, `INDEPENDENT_HOLDOUT_PENDING`; OOF movement scores cover `3,995` (`31.81%`) training-period opportunities; spot direction-adjusted returns do not guarantee options contract profitability.
- **Phase 11D.1.1 Update (`meta_dataset_v1.0.1`):** Deduplicated schemas (`A=23`, `B=126`, `C=24`, `D=178`), enforced episode separation and conflict rejection, and separated Model C Fold 3 OOF evaluation from Models A/B/D calibration review.

## Phase 11D.3 & 11D.4 — Strategy/Regime & Combined ML Research
- **Scope:** Added `backend/app/services/ml/combined_research.py` and `notebooks/nifty_options_ai_combined_11d3_11d4.ipynb` to compare `strategy_alone`, `movement_filter_alone`, `meta_model_b_alone`, `model_c_alone`, `sequential_move_then_meta_b`, and `bounded_combined_rank_blend` across `20%`, `30%`, and `40%` target coverages on identical eligible timestamps with paired session-block 95% CIs and subgroup pooled fallback (`min_subgroup_samples=100`).
- **Candidate Rule:** Existing 99-feature binary movement model is retained unless combined policies demonstrate robust incremental improvement; probability multiplication is never treated as a calibrated joint probability; `RESEARCH_ONLY` and `INDEPENDENT_HOLDOUT_PENDING` remain active.
- **Pre-Colab Correctness Patch:** Replaced evaluation-batch rank percentiles with frozen development empirical CDFs (`fit_empirical_cdf`/`transform_empirical_cdf`), wired `notebooks/nifty_options_ai_combined_11d3_11d4.ipynb` directly to `app.services.ml.combined_research` via `nifty_ml_strategy_meta_colab_bundle.zip` (SHA-256 `6fcf2f50d9920b26e01524d90be196367274df494bcae205ffe859316a6c5a1b`), preserved zero-selection sessions in paired session-block CIs, and added `select_retained_candidate`.

## Phase 11D.5 — Frozen Primary Research Candidate & Operating Policy (`11d5.1.0`)
- **Retained Primary Candidate:** `full_99_baseline_control_binary_lr_906a5473` (Models A, B, C, D and all 6 registered candidates preserved as research challengers without retraining).
- **Verified Results Bundle:** `nifty_ml_11d3_11d4_research_results.zip` (SHA-256 `371a9f4bf2aafb718fb1e198385d1036b339ceae9e89faba52cb71f8d63cb433`, `32/32` comparison rows reconciled against `2,693` matched predictions).
- **Frozen Operating Point:** `RAW_MOVEMENT_SCORE` (`binary_movement_pipeline.joblib`, SHA-256 `acc2c97787e0fcb4c6ac51481745dab3fb12e630e6c83d65aeac7e39ac598bd1`), `threshold_value = 0.35357199572141323` (30% nominal coverage on post-train `meta_dataset_v1.0.1/validation.parquet`, `2,193` rows), kept strictly separate from `binary_movement_calibrator_sigmoid.joblib` (SHA-256 `906a5473700e41daa1c9054a249745fa02a9273cb18874a7286ac02f226a23d3`).
- **Holdout & Execution:** `INDEPENDENT_HOLDOUT_PENDING` (`0/60` post-`2026-11-09` sessions available), `RESEARCH_ONLY`, `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`.


## Phase 14.4 — Live Shadow Inference Parity Addendum
- **Frozen Candidate**: `full_99_baseline_control_binary_lr_906a5473` (Policy `11d5.1.0`, 99 canonical features, `RAW_MOVEMENT_SCORE` threshold `0.35357199572141323`)
- **Historical vs. Live Parity (100 Dev Timestamps)**: `max_feature_diff = 0.0`, `strategy_mismatches = 0`, `max_raw_score_diff = 0.0`, `max_calibrated_prob_diff = 0.0`.
- **Execution & Holdout**: `LIVE_PIPELINE_INFERENCE_ENABLED=false` by default; `execution_authorized=false`; `holdout_status=INDEPENDENT_HOLDOUT_PENDING` (`0 / 60` eligible unseen sessions).
