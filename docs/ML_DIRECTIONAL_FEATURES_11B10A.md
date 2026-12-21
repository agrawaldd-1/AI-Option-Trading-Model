# Phase 11B.10A — Directional Feature Engineering & Dataset Preparation (`dataset_v1.1.0`)

**Status:** Dataset Preparation Complete (No Model Training Executed)  
**Safety State:** `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `training_authorized=false`, `model_status="NOT_TRAINED"`, FYERS integration deferred.

---

## 1. Historical Data Coverage Audit (Task 1)

Inspected PostgreSQL (`market_candles` / `instruments`) and original Parquet datasets (`128` Parquet files in `historical/`):

- **Instrument counts:** `INDEX: 7`, `EQUITY: 57`, `OPTION: 35,468`.
- **NIFTY 50 Index (`NSE:NIFTY50-INDEX`):** `89,775` valid 5M candles (`2022-01-03` to `2026-11-09`), `1,452` valid 1D candles (`2021-01-01` to `2026-11-09`), `volume = 0` (spot index).
- **India VIX (`NSE:INDIAVIX`):** `89,775` valid 5M candles, `1,452` valid 1D candles, `volume = 0`.
- **Available NSE Sector Indices (`5`):** `NSE:NIFTY_AUTO`, `NSE:NIFTY_BANK`, `NSE:NIFTY_FMCG`, `NSE:NIFTY_IT`, `NSE:NIFTY_METAL` — `89,834` valid 5M candles each (`2022-01-03` to `2026-11-09`) and `1,452` valid 1D candles each (`2021-01-01` to `2026-11-09`), `volume = 0`.
- **Available Individual Equities (`57`):** `~89,841–89,842` valid 5M candles each (`2022-01-03` to `2026-11-09`) and `1,452` valid 1D candles each (`2021-01-01` to `2026-11-09`) with genuine non-zero stock volume (`vol > 0`).
- **Index Membership Provenance:** No effective-dated historical NIFTY 50 constituent membership table exists in PostgreSQL or the source datasets. Accordingly, all breadth features are explicitly labeled **`available-stock-universe breadth`** (computed across the 57 available NSE equities) and **not** historical NIFTY 50 constituent breadth.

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
- **Causality & Missingness Rules:** Computed strictly from completed bars `<= idx` within the same IST session and point-in-time Phase 4/9.1 features (`available_at <= t`). Warm-up: `21` bars; missing policy `PRESERVE_FLAG`.

---

## 3. Exported `dataset_v1.1.0` Summary & Quality Audit

All `dataset_v1.0.0` and `dataset_v1.0.1` exports remain untouched. The following `dataset_v1.1.0` Parquet datasets were generated and audited:

| Dataset UID | Profile | Horizon | Source Rows | Accepted | Rejected | Features | Quality & Leakage |
|---|---|---|---:|---:|---:|---:|---|
| `dataset_v1.1.0_15m_spot_1e0a99a816` | `SPOT_RESEARCH_BASELINE` | `15m` | 89,775 | 83,337 | 6,438 | 99 | PASSED |
| `dataset_v1.1.0_30m_spot_8391742bfa` | `SPOT_RESEARCH_BASELINE` | `30m` | 89,775 | 79,764 | 10,011 | 99 | PASSED |
| `dataset_v1.1.0_15m_spot_directional_56c883a654` | `SPOT_DIRECTIONAL_ENRICHED_RESEARCH` | `15m` | 89,775 | 83,337 | 6,438 | 148 | PASSED |
| `dataset_v1.1.0_30m_spot_directional_5639ce3540` | `SPOT_DIRECTIONAL_ENRICHED_RESEARCH` | `30m` | 89,775 | 79,764 | 10,011 | 148 | PASSED |
| `dataset_v1.1.0_15m_derivatives_directional_b7124cedfa` | `DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH` | `15m` | 89,775 | 49,840 | 39,935 | 157 | PASSED |
| `dataset_v1.1.0_30m_derivatives_directional_0f18fd87d4` | `DERIVATIVES_DIRECTIONAL_ENRICHED_RESEARCH` | `30m` | 89,775 | 47,704 | 42,071 | 157 | PASSED |

### Quality, Missingness, Redundancy & Stability (`15m` Spot Directional)
- **Leakage Audit:** `0` availability violations, `0` chronological violations, `0` split overlaps, `0` purge boundary violations.
- **Missingness on new features:** `0.00%` on 5m breadth features (`breadth_advance_count`, `breadth_ad_ratio`, `breadth_pct_above_ema20`, `breadth_pct_above_ema50`, `breadth_valid_coverage_ratio`); `1.43%–5.73%` on 15m/30m same-session return features (expected session-open bars).
- **High-Correlation Pairs (`|r| >= 0.95`):** `11` pairs detected (e.g., `minutes_since_open` / `minutes_until_close` / `session_progress`, `ret_1_5m` / `log_ret_1_5m`, `breadth_advance_count` / `breadth_pct_pos_5m` `0.9998`, `sec_strength_dispersion_15m` / `sec_leader_laggard_spread_15m` `0.9924`).
- **Non-Holdout Split Stability (`train` vs `validation` / `calibration`, `test` untouched):** `2` features shifted `>= 0.5 std` in validation (`breadth_valid_coverage_ratio`, `is_expiry_day`) and `5` in calibration (`vix_close`, `breadth_valid_coverage_ratio`, `rv_1d`, `is_expiry_day`, `rv_1h`).
