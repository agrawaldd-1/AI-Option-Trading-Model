# Stop-Loss and Target Rules (`v1.0.0`)

## Stop-Loss Methods (`stop_loss.py`)
Explicitly separates **NIFTY spot invalidation levels** from **option premium stop-loss prices**:
1. `FIXED_PCT` / `OPTION_PREMIUM`: `entry_price * (1 - fixed_pct)` (`fixed_pct = 0.20`).
2. `ATR`: `entry_price - (atr_5m * atr_multiplier * delta_estimate)`.
3. `MARKET_STRUCTURE`: Derived from `structure_invalidation_level`.
4. `SWING`: Derived from `swing_low` (`BUY_CE`) or `swing_high` (`BUY_PE`).
5. `HYBRID` (default): Tightest valid candidate clamped to `[min_premium_stop_pct=10%, max_premium_stop_pct=35%]`.
6. `TIME_BASED`: Premium stop paired with `max_holding_minutes = 60`.

> Stop-loss levels do **not** guarantee maximum realized losses under overnight/intraday gaps or illiquidity.

## Target Methods & Future Interfaces (`targets.py`)
- Supports `RISK_MULTIPLE` (`2.0x`), `ATR_EXPANSION` (`2.5x`), `SWING`, `SUPPORT_RESISTANCE`, `LIQUIDITY_ZONE`, and `OPTION_PREMIUM`.
- Emits structured interfaces for `multiple_targets` (`T1_PARTIAL` at 50% booking ratio, `T2_FINAL`), `breakeven_stop_interface`, and `trailing_stop_interface` (actual exit execution belongs to a later phase).

## Net Risk-to-Reward (`risk_reward.py`)
- `Estimated Net Reward = Gross Potential Reward - (Estimated Charges + Estimated Slippage)`
- `Estimated Net Risk = Stop-Loss Loss + (Estimated Charges + Estimated Slippage)`
- `Net Risk-to-Reward = Estimated Net Reward / Estimated Net Risk` (must be `>= 1.5`).
