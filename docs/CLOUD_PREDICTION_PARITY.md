# Cloud Prediction Parity Report

## Frozen Model & Thresholds (Preserved Unchanged)
- Model: `full_99_baseline_control_binary_lr_906a5473` (Policy `11d5.1.0`, 99 features, 15m horizon, raw threshold `0.35357199572141323`).
- SHA-256 checksums verified:
  - `binary_movement_calibrator_sigmoid.joblib`: `906a5473700e41daa1c9054a249745fa02a9273cb18874a7286ac02f226a23d3`
  - `binary_movement_pipeline.joblib`: `acc2c97787e0fcb4c6ac51481745dab3fb12e630e6c83d65aeac7e39ac598bd1`
  - `feature_schema.json`: `e61c5a5e5b529675c072d6fdf38d76faaa808457c29372021d9b0b4a54c96a21`

## Development Parity Gate (`<= 2026-11-08`, No Holdout Inspection)
- **Dataset**: `1,000` eligible development `5m` `MarketFeature` vectors from `LOCAL_RESEARCH` (`99` canonical features), tested inside the 512 MiB `aioptiontrading-backend:prod` container.
- **Tolerances**: `rtol=1e-8`, `atol=1e-10`.
- **Results**:
  - `max_raw_diff`: `0.0`
  - `max_cal_diff`: `0.0`
  - `decision_differences`: `0`
  - `allclose`: `true`
- **Opening-Session Feature Policy**: Preserved unchanged (`NON_FINITE_FEATURES` rejects `NaN` in `ret_3_5m`/`ret_6_5m`/`ret_12_5m` until ~10:20 IST). Any policy alignment to use the fitted `SimpleImputer` during opening warm-up requires separate owner approval.
