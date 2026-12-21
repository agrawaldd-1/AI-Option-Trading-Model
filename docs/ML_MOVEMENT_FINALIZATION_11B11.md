# Phase 11B.11 — Movement Probability Model Research Finalization

**Status:** Notebook & Research Protocol Ready (`RESEARCH_ONLY`, Awaiting Review Before Colab Execution)  
**Holdout Status:** `INDEPENDENT_HOLDOUT_PENDING`  
**Safety State:** `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `model_status="NOT_TRAINED"`, FYERS integration deferred, Phase 12 not started.

---

## 1. Finalized Candidate Set (`15m` Unweighted Logistic Regression)

1. **`top20_baseline`** (`20` features): Fold-local top-20 univariate baseline features (`unweighted`, `class_weight=None`).
2. **`full_99_baseline_control`** (`99` features): Full Phase 11A.1 spot baseline feature set to isolate directional enrichment contribution.
3. **`compact_48_sector_enriched`** (`48` features — **Primary Compact Candidate**): Fold-local top-20 baseline features + `28` causal `sec_*` sector participation features.
4. **`challenger_148_all_enriched`** (`148` features — **Movement-Ranking Challenger**): Full spot + breadth + sector + directional-price feature set.

Each configuration is evaluated under identical 3 expanding-window training-only folds (with label-horizon purging `label_end_time <= val_start` and `embargo_bars = 6`), comparing:
- **Multiclass movement score:** `P(UP) + P(DOWN)` from 3-class Logistic Regression (`['DOWN', 'SIDEWAYS', 'UP']`)
- **Binary movement model:** `P(MOVE)` from binary Logistic Regression (`y_move = (movement_label != 'SIDEWAYS')`)

---

## 2. Derivatives Matched-Split Alignment Correction (`nifty_options_ai_directional_ablation.ipynb`)

- **Issue:** `SPOT_DIRECTIONAL_ENRICHED_RESEARCH` (`2022–2026`) and `DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH` (`2023–2026`) are split independently (`60/15/10/15` of each dataset's own sessions). Intersecting `s_va` and `d_va` directly could misalign or shrink validation samples.
- **Fix Applied:** Concatenated `train + validation + calibration` for spot into `s_pool`, aligned strictly to `d_tr` and `d_va` by exact `decision_timestamp`, and asserted 100% timestamp and `movement_label` equality before fitting/evaluating.

---

## 3. Out-of-Fold Strategy Integration Research

- `notebooks/nifty_options_ai_movement_finalization.ipynb` generates strictly out-of-fold (`oof_p_move_multiclass`, `oof_p_move_binary`) predictions across the 3 expanding folds (never using in-sample predictions).
- Exports `oof_movement_predictions.parquet` and `oof_strategy_context_evaluation.csv` comparing unfiltered vs top-30%/bottom-30% OOF `P(MOVE)` buckets on spot movement rate and `|forward_return|`.
- **Disclaimer:** All evaluations reflect NIFTY 50 spot outcomes only; options contract profitability is not claimed from spot outcomes.

---

## 4. Independent Holdout Collection & Evaluation Plan (Post-`2026-11-09`)

- **Holdout Status:** `INDEPENDENT_HOLDOUT_PENDING` (the existing `test.parquet` through `2026-11-09` was previously examined during Phase 11B and must never be used as independent holdout evidence).
- **Collection Window:** Genuinely unseen chronological NSE 5M sessions strictly **after `2026-11-09`** (minimum 60 regular NSE trading sessions, collected via approved market data feed once authorized, with identical regular-session filtering and `available_at <= t` causality).
- **Freeze Rule:** Candidate feature schemas, preprocessing pipelines, calibrators (`nifty_ml_11b11_research_candidates.zip`), and acceptance thresholds (`movement_ap_lift`, `binary_log_loss`, `binary_brier_score`, `movement_ece <= 0.08`) must be frozen **before** any post-`2026-11-09` holdout data is inspected or evaluated.
- **Single-Shot Evaluation:** Run the frozen `RESEARCH_ONLY` candidates once on the post-`2026-11-09` holdout; do not re-tune or re-select after viewing holdout metrics.
