# Phase 11D.3 & 11D.4 — Strategy/Regime Optimization & Combined ML Research

**Status:** Evaluation Framework & Colab Notebook Ready (`RESEARCH_ONLY`, Awaiting Colab Execution & Independent Review)  
**Holdout Status:** `INDEPENDENT_HOLDOUT_PENDING` (post-`2026-11-09` unseen data reserved; previous folds treated as development data only)  
**Safety State:** `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, FYERS deferred, Phase 12 not started.

---

## 1. Combined Policy Comparison Design
Evaluated on **identical eligible timestamps** using `meta_dataset_v1.0.1` (`Folds 1 -> 2` and `Folds 1..2 -> 3` with label-horizon purging and `embargo_bars = 6`), across target signal coverages **`20%`**, **`30%`**, and **`40%`** (thresholds learned strictly on earlier development predictions):
1. `strategy_alone` (100% coverage)
2. `movement_filter_alone` (`oof_p_move_binary`)
3. `meta_model_b_alone` (`Model B` — 126 features)
4. `model_c_alone` (`Model C` — 24 features)
5. `sequential_move_then_meta_b` (movement prefilter -> Model B rank threshold, without assuming independence)
6. `bounded_combined_rank_blend` (`0.5 * rank_pct(move) + 0.5 * rank_pct(meta_b)`, evaluated as ranking score only — `brier_score`, `log_loss`, and `ece` intentionally omitted so rank blends are never misinterpreted as calibrated joint probabilities).

## 2. Subgroup & Pooled Fallback Policy
- `build_subgroup_stability_report` (`backend/app/services/ml/combined_research.py`) evaluates across all 9 strategies, volatility regimes, trend regimes, `BUY_CE` vs `BUY_PE` direction, and session periods (`OPENING`, `MIDDLE`, `CLOSING`).
- Subgroups with `< 100` samples are flagged `pooled_fallback_applied = true` — no strategies are disabled and no separate subgroup models are fit on small historical subsets.

## 3. Candidate Selection & Limitations
- **Retention Rule:** Retain the existing 99-feature binary movement model (`full_99_baseline_control_binary_lr_906a5473`) if combined approaches fail to demonstrate robust incremental improvement across coverages and chronological folds.
- **Limitations:** OOF movement coverage is `31.81%` (`train` Folds 1–3 only); direction-adjusted spot returns do not prove options contract profitability; independent post-`2026-11-09` holdout remains `INDEPENDENT_HOLDOUT_PENDING`.

## 4. Pre-Colab Correctness Patch (v1.1)
- **Frozen Empirical CDF (`fit_empirical_cdf`, `transform_empirical_cdf`):** Replaced evaluation-batch percentile ranking in `bounded_combined_rank_blend` with empirical CDFs fitted exclusively on earlier development scores (`sub_thr`), verified via `test_empirical_cdf_prefix_vs_full_batch_invariance`.
- **Shared Module in Colab Bundle:** `notebooks/nifty_options_ai_combined_11d3_11d4.ipynb` imports `app.services.ml.combined_research` directly from `nifty_ml_strategy_meta_colab_bundle.zip` (`10,713,313` bytes, SHA-256 `6fcf2f50d9920b26e01524d90be196367274df494bcae205ffe859316a6c5a1b`).
- **Session-Based Dev/Threshold Splits & Frozen Meta-Models:** Uses session-based chronological `sub_tr` / `sub_thr` splits with label-horizon purging and `embargo_bars = 6`; scores `sub_thr` and `f_eval` using the same frozen fitted `pipe_b` / `pipe_c`.
- **Zero-Selection Session Paired CIs & Diagnostics:** `_paired_session_ci95` evaluates all common sessions (including zero-selection sessions with `0.0` per-opportunity contribution), distinguishing `per_eligible_opp_dir_adj_return` from `selected_signal_mean_dir_adj_return`; `evaluate_combined_policies_on_fold` exports per-row selection flags/thresholds (`matched_row_predictions.parquet`), `conditional_dir_accuracy`, `wrong_dir_rejection_rate`, `sideways_rejection_rate`, comparable probability metrics (`is_comparable_prob=True`), policy-specific subgroup stability (`validated_subgroup`), and `select_retained_candidate`.
