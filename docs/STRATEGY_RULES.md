# Phase 10 — Strategy Rules Reference (`v1.0.0`)

All 9 strategies are defined in `configs/strategies.yaml` and registered in `STRATEGY_REGISTRY` (`backend/app/services/strategies/evaluators.py`).

| Strategy Name | Category | Upstream Source (`setup_types` / Chart Patterns) | HTF Alignment Required | 5M Confirmation Required | Min Quality |
| --- | --- | --- | --- | --- | --- |
| `OPENING_RANGE_BREAKOUT` | `BREAKOUT` | `OPENING_RANGE_BREAKOUT` | Yes | Yes | `0.40` |
| `PDH_PDL_BREAKOUT` | `BREAKOUT` | `PDH_BREAKOUT`, `PDL_BREAKDOWN` | Yes | Yes | `0.40` |
| `BREAKOUT_RETEST` | `CONTINUATION` | `BREAKOUT_RETEST` | Yes | Yes | `0.40` |
| `TREND_PULLBACK` | `TREND` | `TREND_PULLBACK` | Yes | Yes | `0.40` |
| `FALSE_BREAKOUT_REVERSAL` | `REVERSAL` | `FALSE_BREAKOUT` | No | Yes | `0.45` |
| `CHART_PATTERN_BREAKOUT` | `PATTERN` | Confirmed Phase 7.1 `15m`/`1h` Chart Patterns | Yes | Yes | `0.50` |
| `GAP_FADE_OR_CONTINUATION` | `GAP` | `GAP_FILL`, `GAP_UP_REVERSAL`, `GAP_DOWN_REVERSAL` | No | Yes | `0.40` |
| `CPR_PIVOT_REACTION` | `MEAN_REVERSION` | `CPR_BREAKOUT`, `PDC_REJECTION`, `PIVOT_POINT_REJECTION` | No | Yes | `0.40` |
| `RANGE_BREAKOUT` | `BREAKOUT` | `RANGE_BREAKOUT` | Yes | Yes | `0.40` |

## Session & Quality Gate Policies
- `strict_intraday_expiry_ist`: `15:30`
- `signal_ttl_bars`: `6` (30 minutes on `5m` bars)
- `cooldown_bars_same_direction`: `3` (15 minutes on `5m` bars)
- `block_on_extreme_volatility`: `true`
- `block_on_critical_event_risk`: `true`
- `require_valid_bar`: `true`


## Phase 10.1 Eligibility & Conflict Rules (`v1.0.1`)
- **Mandatory HTF Alignment:** Strategies with `require_htf_alignment: true` require both `1d` trend and `1h` bias to match the signal direction (`UNCERTAIN` or `NEUTRAL` is rejected).
- **Countertrend Strategies:** `FALSE_BREAKOUT_REVERSAL`, `GAP_FADE_OR_CONTINUATION`, and `CPR_PIVOT_REACTION` allow `NEUTRAL` or opposing HTF when `allow_countertrend_neutral_htf: true`, but still reject `UNCERTAIN` HTF.
- **Intra-Strategy Conflict Resolution:** `BULLISH` and `BEARISH` setups are evaluated separately inside each strategy before global conflict resolution; simultaneous opposing candidates resolve to `NO_TRADE`.
- **Deterministic Priority:** `1=OPENING_RANGE_BREAKOUT`, `2=PDH_PDL_BREAKOUT`, `3=BREAKOUT_RETEST`, `4=TREND_PULLBACK`, `5=CHART_PATTERN_BREAKOUT`, `6=RANGE_BREAKOUT`, `7=FALSE_BREAKOUT_REVERSAL`, `8=GAP_FADE_OR_CONTINUATION`, `9=CPR_PIVOT_REACTION`.


## Phase 10.2 Freshness & Derivatives Rules (`v1.0.2`)
- `max_daily_feature_age_trading_days`: `3`
- `max_1h_feature_age_minutes`: `90` (with morning allowance for previous session close before `10:20 IST`)
- `max_5m_feature_age_minutes`: `10`
- `max_market_context_age_minutes`: `15`
- `max_eod_derivatives_lag_trading_sessions`: `2` (unexpired contracts only, requiring valid `pcr_oi` and `atm_iv`)
