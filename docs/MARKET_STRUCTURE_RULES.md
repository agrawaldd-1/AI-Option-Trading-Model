# Market Structure Rules (v1.0.0)

1. **Swing High / Swing Low:** Pivot at `i - right_bars` confirmed strictly at `i` close; `min_prominence_atr=0.25`, `min_separation_bars=2`, `session_boundary_policy=strict_same_session`.
2. **HH / HL / LH / LL / EQH / EQL:** Classified against prior confirmed same-type swing using `max(pct_tol, atr_tol)`.
3. **BOS / CHoCH:** Closing-price breaks only (`close > swing + min_break`), wick breaches rejected, broken swings deduplicated.
4. **Liquidity Sweeps:** High/low breaches prior available level (`SWING_HIGH/LOW`, `EQH/EQL`, `PDH/PDL`, `PWH/PWL`, `ORH/ORL`) and closes back inside; single-candle vs multi-candle failed breakout distinguished.
5. **Supply & Demand Zones:** Compact base (`<= 4` candles) + displacement (`>= 1.5 * ATR`), exposed only after displacement closes.
6. **Order Blocks:** Last opposing candle before displacement + BOS (`require_bos=true`).
7. **Fair Value Gaps (FVG):** Consecutive 3-candle imbalance (`c3.low > c1.high` or `c3.high < c1.low`), tracking `fill_percentage`, `unfilled_high/low`, `PARTIALLY_FILLED`, `FILLED`, `INVALIDATED`, `EXPIRED`.
8. **Premium & Discount:** Confirmed `[L, H]` range midpoint `M = (H + L) / 2` with `5%` equilibrium band.
9. **Inducement & Rejection Blocks:** Narrow V1 objective definitions (internal swing breach + reclaim; level excursion + rejection wick `>= 45%` of range).
