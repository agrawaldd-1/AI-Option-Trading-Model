# Phase 11D.1 / 11D.1.1 — Strategy-Specific ML Dataset Engineering & Meta-Labeling (`meta_dataset_v1.0.1`)

**Status:** Targeted Corrections Complete (`meta_dataset_v1.0.1`; `meta_dataset_v1.0.0` preserved)  
**Holdout Status:** `INDEPENDENT_HOLDOUT_PENDING` (existing `test` split excluded; post-`2026-11-09` unseen data reserved)  
**Safety State:** `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, FYERS deferred, Phase 12 not started.

---

## 1. Upstream Provenance
- **Strategy Ledger:** `strategy_decision_ledger_v1.0.3.parquet` (`SPOT_RESEARCH_BASELINE` `v1.0.3`, `pg_strat_41fa91b6913b`, `89,775` rows, SHA-256 `f83fb59de77ca05cad45005b75c3b0b8fac75f7de5158e50faf1323f3afba7a0`).
- **Features & Labels:** `dataset_v1.1.1_15m_spot_directional_737715a001` (`train`, `validation`, `calibration` only; `test` excluded).
- **OOF Movement Scores:** `oof_99_baseline_binary.parquet` (`22,540` rows, SHA-256 `4bacce30243c014c4bef19f79b82a4e1a7722dff68e39da42fc39ddf322b36ab`).
- **Main Commit Reference:** `405e112d2756a0d3ae4d3a77258380b966eebb82`.

## 2. Opportunity & Meta-Label Summary
- **Source Ledger Records:** `89,775` (`NO_TRADE = 74,762` retained separately for reconciliation)
- **Eligible Opportunities (`BUY_CE` + `BUY_PE`):** `15,013`
- **Accepted Opportunities (in development splits):** `12,559` (`rejected = 2,454`, primarily `test`-period opportunities excluded to preserve holdout separation, plus `12` purge/embargo boundary exclusions across splits -> `8,903 + 2,193 + 1,451 = 12,547` exported split rows).
- **Meta-Label Distribution (`12,559` accepted):**
  - `NO_MOVEMENT`: `8,786` (`69.96%`)
  - `CORRECT_DIRECTION`: `1,901` (`15.14%`)
  - `WRONG_DIRECTION`: `1,872` (`14.91%`)
- **OOF Coverage (`oof_99_baseline_binary.parquet`):** `3,995 / 12,559` (`31.81%`, concentrated in `train` Folds 1–3 where `3,989` rows have strictly out-of-fold movement scores; `validation` and `calibration` have `0` OOF rows and are never filled with in-sample predictions).

## 3. Feature Configurations & Colab Bundle (`meta_dataset_v1.0.1`)
- **Model A (`model_a_strategy_context_only`):** `23` unique features
- **Model B (`model_b_spot_99_plus_strategy`):** `126` unique features (deduplicated overlap with 99 spot features)
- **Model C (`model_c_movement_oof_plus_strategy`):** `24` unique features (strictly OOF-covered rows, Folds 1–2 dev -> Fold 3 eval; no fabricated calibration)
- **Model D (`model_d_enriched_148_plus_strategy`):** `178` unique features (deduplicated overlap with 148 enriched features)
- **Colab Notebook:** `notebooks/nifty_options_ai_strategy_meta_learning.ipynb`
- **Colab Bundle:** `nifty_ml_strategy_meta_colab_bundle.zip` (`10,705,833` bytes / `10.21 MB`, SHA-256 `a30230f73dc0feb8b8695f1865ae84102d370b5367f55f0d427f81a4d21eb824`)
