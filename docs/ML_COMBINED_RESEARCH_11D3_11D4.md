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
