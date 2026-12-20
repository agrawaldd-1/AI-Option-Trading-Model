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
