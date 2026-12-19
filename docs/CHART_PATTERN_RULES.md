# Chart Pattern Rules (v1.0.0)

All 18 chart patterns are deterministic, causal geometric formations consuming Phase 6 `v1.0.1` confirmed swings (`available_at <= bar.candle_close_time`), Phase 4 `v1.0.1` ATR/indicators, and Phase 5 `v1.0.0` candlestick patterns. Volume confirmation is explicitly `UNAVAILABLE` on zero-volume NIFTY spot.

## Reversals (8)
1. **DOUBLE_TOP** (`BEARISH`, `15m/1h/1d`, >=3 swings): `H1 -> L1 -> H2` with `pct_diff(H1, H2) <= 0.8%`, `height >= 1.0*ATR`. Confirms on close below neckline `L1 - 0.1*ATR`.
2. **DOUBLE_BOTTOM** (`BULLISH`, `15m/1h/1d`, >=3 swings): `L1 -> H1 -> L2` with `pct_diff(L1, L2) <= 0.8%`, `height >= 1.0*ATR`. Confirms on close above neckline `H1 + 0.1*ATR`.
3. **HEAD_AND_SHOULDERS** (`BEARISH`, `15m/1h/1d`, >=5 swings): `LS -> T1 -> HEAD -> T2 -> RS` with `HEAD >= max(LS, RS) + 0.5*ATR`, `pct_diff(LS, RS) <= 1.2%`. Confirms on close below fitted neckline.
4. **INVERSE_HEAD_AND_SHOULDERS** (`BULLISH`, `15m/1h/1d`, >=5 swings): Mirror of Head & Shoulders.
5. **RISING_WEDGE** (`BEARISH`, `15m/1h/1d`, >=4 swings): `u_slope > 0`, `l_slope > u_slope`, convergence >= `0.15`. Confirms on close below lower trendline.
6. **FALLING_WEDGE** (`BULLISH`, `15m/1h/1d`, >=4 swings): `u_slope < 0`, `l_slope < 0`, `u_slope < l_slope`, convergence >= `0.15`. Confirms on close above upper trendline.
7. **ROUNDING_TOP** (`BEARISH`, `1h/1d`, >=5 swings, 20–140 bars): Quadratic fit `a < 0`, vertex inside middle 60%, `rmse <= 0.8*ATR`.
8. **ROUNDING_BOTTOM** (`BULLISH`, `1h/1d`, >=5 swings, 20–140 bars): Quadratic fit `a > 0`, vertex inside middle 60%, `rmse <= 0.8*ATR`.

## Continuation (7)
9. **BULL_FLAG** (`BULLISH`, `5m/15m/1h`): Impulse `>= 2.0*ATR`, flag retracement `<= 50%`.
10. **BEAR_FLAG** (`BEARISH`, `5m/15m/1h`): Mirror of Bull Flag.
11. **ASCENDING_TRIANGLE** (`BULLISH`, `15m/1h/1d`): Horizontal resistance (`<= 0.5%`), rising lower trendline, convergence >= `0.15`.
12. **DESCENDING_TRIANGLE** (`BEARISH`, `15m/1h/1d`): Horizontal support (`<= 0.5%`), falling upper trendline, convergence >= `0.15`.
13. **SYMMETRICAL_TRIANGLE** (`NEUTRAL`, `15m/1h/1d`): `u_slope < 0`, `l_slope > 0`, apex strictly ahead of current bar.
14. **RECTANGLE** (`NEUTRAL`, `15m/1h/1d`): Horizontal support and resistance (`<= 0.6%`), `height >= 0.8*ATR`.
15. **CUP_AND_HANDLE** (`BULLISH`, `1h/1d`): Equal rims (`<= 1.2%`), concave-up cup (`a > 0`), handle retracement `<= 45%`.

## Advanced (3)
16. **BROADENING_FORMATION** (`NEUTRAL`, `15m/1h/1d`): Diverging rising highs and falling lows (`divergence > 0.10`).
17. **DIAMOND_TOP** (`BEARISH`, `1h/1d`, >=6 swings): Broadening segment followed by converging segment.
18. **DIAMOND_BOTTOM** (`BULLISH`, `1h/1d`, >=6 swings): Mirror of Diamond Top.

*Known limitations:* `confidence_probability` remains `null` until empirical calibration (Phase 11); NIFTY spot volume is `0` (`volume_confirmation_status=UNAVAILABLE`).
