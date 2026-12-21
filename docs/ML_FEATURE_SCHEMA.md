# ML Feature Schema (`feature_schema_version: 1.0.1`)

- **Model A (`SPOT_RESEARCH_BASELINE`):** `99` features across `10` active groups (`price_action`, `trend` including `15m`/`1h`/`1d`, `momentum`, `price_levels`, `volatility`, `candlestick_patterns`, `chart_patterns`, `market_structure`, `intraday_setups`, `session_context`). `market_breadth` is disabled (`false`).
- **Model B (`DERIVATIVES_ENRICHED_RESEARCH`):** `108` features (`99` Model A features + `9` lagged EOD derivatives features: `deriv_pcr_oi`, `deriv_pcr_volume`, `deriv_pcr_oi_change`, `deriv_atm_iv`, `deriv_expected_move_pct`, `deriv_max_pain_dist_pct`, `deriv_days_to_expiry`, `deriv_age_trading_sessions`, `deriv_available_flag`).
- **Model C (`LIVE_ENRICHED_RESEARCH`):** Disabled/unavailable while FYERS live feeds are deferred.

Full machine-readable schemas are exported in `feature_schema.json` alongside each Parquet dataset.
