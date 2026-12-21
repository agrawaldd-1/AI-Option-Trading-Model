# ML Labeling Rules (`label_schema_version: 1.0.0`)

- **Target:** Underlying NIFTY 5M future return `r_{t,H} = (P_{t+H} - P_t) / P_t`.
- **Horizons:**
  - `15m` (`3` bars, `FIXED_PCT` neutral band `±0.10%`)
  - `30m` (`6` bars, `FIXED_PCT` neutral band `±0.15%`)
  - `60m` (`12` bars, `FIXED_PCT` neutral band `±0.20%`)
- **Safeguards:** Consecutive valid 5M bars required; horizons crossing the `15:30 IST` session close or missing future intervals are rejected (`HORIZON_CROSSES_SESSION_CLOSE`, `MISSING_FUTURE_INTERVAL`). Future targets (`forward_return`, `movement_label`, `mfe`, `mae`, `future_range_pct`, `label_start_time`, `label_end_time`) are excluded from the feature matrix.
