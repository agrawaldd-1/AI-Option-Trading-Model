# Volatility & Regime Rules (v1.0.1)

- **Realized Volatility:** Session-aware log returns `ln(close_t / close_t-1)` excluding overnight gaps, irregular intervals, and `15:15-15:30` partial `1h` bars. Annualized HV computes over trailing `window` valid intra-session uniform returns (`[5, 10, 20, 30, 60]`, `trading_days_per_year=252.0`, `5` uniform `1h` returns/day) without bridging gaps.
- **India VIX Analysis:** Completed/available VIX candles only; uses `09:15 IST` session-open VIX for intraday change, aligns NIFTY/VIX return pairs by exact timestamp for correlation, and strictly excludes stale VIX from regime classification.
- **Implied Volatility & IV/RV:** Consumes Phase 8.1 `v1.0.1` EOD ATM IV filtered against `as_of_ts` expiry, preserving original valuation `reference_spot` and maturity buckets (`WEEKLY_NEAR`, `WEEKLY_NEXT`, `MONTHLY`, `LONG`).
- **Regime Classifier:** Past-only rolling quantiles (`low_percentile=20`, `high_percentile=80`, `extreme_percentile=95`) -> `LOW_VOLATILITY`, `NORMAL_VOLATILITY`, `HIGH_VOLATILITY`, `EXTREME_VOLATILITY`, `EVENT_DRIVEN_VOLATILITY` (requires both event risk and volatility expansion), `UNCERTAIN`, `UNAVAILABLE`.
