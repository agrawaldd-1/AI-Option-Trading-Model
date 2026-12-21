# Phase 11B.10A / 11B.10A.1 — Directional Feature Engineering & Dataset Preparation (`dataset_v1.1.1`)

**Status:** Dataset Preparation & Correctness Patch Complete (`dataset_v1.1.1`; `dataset_v1.1.0` preserved)  
**Holdout Status:** `INDEPENDENT_HOLDOUT_PENDING` (test split through `2026-11-09` was previously examined during Phase 11B; independent holdout requires untouched chronological data after `2026-11-09`)  
**Safety State:** `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `model_status="NOT_TRAINED"`, FYERS integration deferred.

---

## 1. Historical Data Coverage Audit (Task 1)

Inspected PostgreSQL (`market_candles` / `instruments`) and original Parquet datasets (`128` Parquet files in `historical/`):

- **Instrument counts:** `INDEX: 7`, `EQUITY: 57`, `OPTION: 35,468`.
- **NIFTY 50 Index (`NSE:NIFTY50-INDEX`):** `89,775` valid 5M candles (`2022-01-03` to `2026-11-09`), `1,452` valid 1D candles (`2021-01-01` to `2026-11-09`), `volume = 0` (spot index).
- **India VIX (`NSE:INDIAVIX`):** `89,775` valid 5M candles, `1,452` valid 1D candles, `volume = 0`.
- **Available NSE Sector Indices (`5`):** `NSE:NIFTY_AUTO`, `NSE:NIFTY_BANK`, `NSE:NIFTY_FMCG`, `NSE:NIFTY_IT`, `NSE:NIFTY_METAL` — `89,834` valid 5M candles each (`2022-01-03` to `2026-11-09`) and `1,452` valid 1D candles each (`2021-01-01` to `2026-11-09`), `volume = 0`.
- **Available Individual Equities (`57`):** `~89,841–89,842` valid 5M candles each (`2022-01-03` to `2026-11-09`) and `1,452` valid 1D candles each (`2021-01-01` to `2026-11-09`) with genuine non-zero stock volume (`vol > 0`).
- **Index Membership, Corporate-Action & Survivorship Provenance:** No effective-dated historical NIFTY 50 constituent membership table exists in PostgreSQL or the source datasets. Accordingly, all breadth features are explicitly labeled **`available-stock-universe breadth`** (computed across the static retrospective 57-equity universe, where `JIOFIN` starts later in 2023) and **not** historical NIFTY 50 constituent breadth. Corporate-action adjustment provenance is inherited as-is from the ingested Upstox Parquet files without independent split/bonus verification; survivorship bias and retrospective universe-selection limitations apply.
- **Regular-Session Reconciliation:** Equity, sector, and VIX 5M candles are explicitly filtered by `is_nse_trading_day(date_ist)` and regular session open time `09:15 <= time_ist <= 15:25`, deterministically resolving identical duplicates by sorted `source_version` and rejecting conflicting close prices. This explicitly excluded `16,701` non-regular equity candles, `1,465` non-regular sector candles, and `225` non-regular VIX candles (e.g., `2024-03-02`, `2024-05-18`, `2025-10-21`, `2026-11-08`).

---

## 2. New Causal Feature Groups (`+49` Features)

All `99` baseline spot features (`SPOT_RESEARCH_BASELINE`) and `108` derivatives-enriched baseline features (`DERIVATIVES_ENRICHED_RESEARCH`) remain preserved. Two new directional-enrichment profiles add **49** non-duplicate causal features:

### 2.1 Available-Stock-Universe Breadth (`ml.features.breadth`, `13` features)
- **Module:** `backend/app/services/ml/features/breadth.py` (`precompute_universe_breadth_matrix`)
- **Features:** `breadth_advance_count`, `breadth_decline_count`, `breadth_unchanged_count`, `breadth_ad_ratio`, `breadth_momentum_3`, `breadth_pct_above_ema20`, `breadth_pct_above_ema50`, `breadth_pct_pos_5m`, `breadth_pct_pos_15m`, `breadth_pct_pos_30m`, `breadth_confirming_nifty_pct`, `breadth_divergence_score`, `breadth_valid_coverage_ratio`.
- **Causality & Missingness Rules:**
  - Indexed by `candle_close_time = timestamp + 5m` (`available_at <= t`).
  - Same-session returns only (`300s`, `900s`, `1800s` exact bar spacing); overnight/gap bars yield `NaN` (no cross-session contamination).
  - Missing/stale equities are excluded from active denominators (`breadth_valid_coverage_ratio`), never fabricated as unchanged or declining.
  - Warm-up: `50` 5m bars (`breadth_pct_above_ema50`); missing policy `PRESERVE_FLAG`.

### 2.2 Sector Participation & Relative Strength (`ml.features.sector`, `28` features)
- **Module:** `backend/app/services/ml/features/sector.py` (`precompute_sector_participation_matrix`)
- **Per-Sector (`20` features across `auto`, `bank`, `fmcg`, `it`, `metal`):** `sec_<slug>_ret_5m`, `sec_<slug>_ret_15m`, `sec_<slug>_ret_30m`, `sec_<slug>_rel_ret_15m`.
- **Cross-Sector (`8` features):** `sec_cross_agreement_5m`, `sec_cross_agreement_15m`, `sec_strength_dispersion_15m`, `sec_leader_ret_15m`, `sec_laggard_ret_15m`, `sec_leader_laggard_spread_15m`, `sec_momentum_accel`, `sec_divergence_vs_nifty`.
- **Causality & Missingness Rules:** Indexed by `candle_close_time <= t`, same-session bar spacing checks, no fabricated sector weights or missing sectors. Warm-up: `6` 5m bars; missing policy `PRESERVE_FLAG`.

### 2.3 Non-Duplicate Directional Price Features (`ml.features.directional`, `8` features)
- **Module:** `backend/app/services/ml/features/directional.py` (`extract_directional_price_features`)
- **Features:** `dir_atr_norm_ret_1_5m`, `dir_atr_norm_ret_3_5m`, `dir_atr_norm_ret_6_5m`, `dir_trend_slope_5_21`, `dir_return_persistence_6`, `dir_body_pressure_3`, `dir_vix_nifty_divergence_5m`, `dir_mtf_agreement_score`.
- **Causality, Gap & VIX Return Rules:**
  - Computed strictly from completed bars `<= idx` within the same IST session and point-in-time Phase 4/9.1 features (`available_at <= t`).
  - `dir_body_pressure_3` enforces consecutive `300s` bar spacing across all 3 bars.
  - `dir_vix_nifty_divergence_5m` compares timestamp-aligned, same-session 5-minute NIFTY return against genuine 5-minute India VIX return (`NSE:INDIAVIX` 5M close-to-close). By contrast, the existing baseline feature `vix_intraday_change_pct` (`VolatilitySnapshot.vix_pct_change`) retains its previous-session-close-based semantics.
  - Warm-up: `21` bars; missing policy `PRESERVE_FLAG`.

---

## 3. Exported `dataset_v1.1.1` Summary, Parity & Quality Audit

All `dataset_v1.0.0`, `dataset_v1.0.1`, and `dataset_v1.1.0` exports remain untouched. The following `dataset_v1.1.1` Parquet datasets were generated and audited:

| Dataset UID | Profile | Horizon | Source Rows | Accepted | Rejected | Features | Quality & Leakage |
|---|---|---|---:|---:|---:|---:|---|
| `dataset_v1.1.1_15m_spot_327c3c7286` | `SPOT_RESEARCH_BASELINE` | `15m` | 89,775 | 83,337 | 6,438 | 99 | PASSED |
| `dataset_v1.1.1_30m_spot_5f28642b8f` | `SPOT_RESEARCH_BASELINE` | `30m` | 89,775 | 79,764 | 10,011 | 99 | PASSED |
| `dataset_v1.1.1_15m_spot_directional_737715a001` | `SPOT_DIRECTIONAL_ENRICHED_RESEARCH` | `15m` | 89,775 | 83,337 | 6,438 | 148 | PASSED |
| `dataset_v1.1.1_30m_spot_directional_0419511e41` | `SPOT_DIRECTIONAL_ENRICHED_RESEARCH` | `30m` | 89,775 | 79,764 | 10,011 | 148 | PASSED |
| `dataset_v1.1.1_15m_derivatives_directional_92afed73df` | `DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH` | `15m` | 89,775 | 49,840 | 39,935 | 157 | PASSED |
| `dataset_v1.1.1_30m_derivatives_directional_051488b9df` | `DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH` | `30m` | 89,775 | 47,704 | 42,071 | 157 | PASSED |

### Parity, Redundancy & Stability (`dataset_v1.1.1`)
- **Baseline-vs-Directional Parity:** `100%` matched `decision_timestamp`, `movement_label`, `forward_return`, and all `99` baseline feature values across all 4 splits (`train`, `validation`, `calibration`, `test`) for both `15m` (`83,337` accepted) and `30m` (`79,764` accepted).
- **Export Sanity Check (All 6 `dataset_v1.1.1` Datasets):** `60/60` `checksums.sha256` entries verified; `spot_close > 0` and finite across all splits; `0` off-grid 5m times (`09:15–15:25` IST, `minute % 5 == 0`). Only 3 approved NSE full-day special sessions (`2024-01-20`, `2025-02-01`, `2026-02-01`) appear as non-weekday dates in NIFTY exports (`210` of `83,337` rows); existing `dataset_v1.1.1` exports preserved.
- **Leakage Audit:** `0` availability violations (including directional equity/sector/VIX `candle_close_time <= t` in `max_source_available_at`), `0` chronological violations, `0` split overlaps, `0` purge boundary violations.
- **Train-Only Redundancy Audit:** `12` high-correlation pairs (`|r| >= 0.95`) identified strictly on the `train` split (never inspecting `test`).
- **Colab Ablation Notebook:** `notebooks/nifty_options_ai_directional_ablation.ipynb` (`15m` and `30m` horizons, Top-20 LR baseline, breadth-only, sector-only, directional-price, and combined ablation with `INDEPENDENT_HOLDOUT_PENDING`).
