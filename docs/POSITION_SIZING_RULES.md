# Position Sizing Rules (`configs/risk.yaml` `v1.0.0`)

- **Simulated Research Capital:** `initial_simulated_capital = 500,000.00 INR` (`SIMULATED_RESEARCH_SETTINGS`, `risk_per_trade_pct = 1%` -> `5,000.00 INR` per-trade risk budget, bounded by `available_cash` and `remaining_daily_loss_budget_inr`).
- **Effective-Dated Verified Lot Size:** Only `lot_size_verified = true` and `lot_size > 0` contracts are eligible (`UNVERIFIED_CONTRACT_LOT_SIZE` otherwise).
- **Per-Unit & Per-Lot Risk:**
  - `stop_distance = entry_price - stop_loss_price`
  - `risk_per_unit = stop_distance + entry_slippage_per_unit + exit_slippage_per_unit (+ adverse_gap_buffer)`
  - `permissible_lots` is iteratively decremented until `(stop_distance * qty) + estimated_charges + estimated_slippage <= effective_risk_budget_inr` AND `(entry_price * qty) + estimated_charges <= min(available_cash, remaining_premium_exposure_inr)`.
- **Zero-Lot Rejection:** Proposals with `permissible_lots == 0` are rejected with `ZERO_PERMISSIBLE_LOTS`.
- **Max Premium-at-Risk:** Reported separately (`entry_price * quantity`) from estimated stop-loss risk.
