# Volatility & Regime Rules (v1.0.0)

- **Realized Volatility:** Session-aware log returns `ln(close_t / close_t-1)` excluding overnight gaps, irregular intervals, and `15:15-15:30` partial `1h` bars. Annualized HV over `[5, 10, 20, 30, 60]` observation windows (`trading_days_per_year=252.0`).
- **India VIX Analysis:** Completed/available VIX candles only; tracks level, previous-session close, abs/pct/intraday change, MAs, momentum/acceleration, rolling Z-score/percentile, `RISING`/`FALLING`/`STABLE`/`UNKNOWN` trend, and rolling NIFTY/VIX return correlation.
- **Implied Volatility & IV/RV:** Consumes Phase 8.1 `v1.0.1` EOD ATM IV with `max_eod_iv_lagged_sessions=3` staleness enforcement. Computes IV Percentile, IV Rank, Term Structure spread, and `IV_RELATIVELY_LOW` (`<=0.85`), `IV_RELATIVELY_NORMAL`, `IV_RELATIVELY_HIGH` (`>=1.25`).
- **Regime Classifier:** Past-only rolling quantiles (`low_percentile=20`, `high_percentile=80`, `extreme_percentile=95`) -> `LOW_VOLATILITY`, `NORMAL_VOLATILITY`, `HIGH_VOLATILITY`, `EXTREME_VOLATILITY`, `EVENT_DRIVEN_VOLATILITY` (requires both event risk and volatility expansion), `UNCERTAIN`, `UNAVAILABLE`.
