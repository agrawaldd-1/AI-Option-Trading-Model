# Risk Management Specification — NIFTY Options AI

## 1. Independence & Authority

The Risk Management Engine (Module 14) is **completely independent** of the ML Engine and Signal Fusion Engine. Neither an ML probability score nor an LLM sentiment output can override or relax a hard risk limit. Every rejected trade must log the exact violated rule in `risk_decisions`.

---

## 2. Mandatory Pre-Trade Safety Gates

A trade is automatically forced to `NO_TRADE` if any of the following fail:

1. **Data Quality Gate:** Underlying spot, India VIX, or option-chain status is `DELAYED`, `INCOMPLETE`, `INVALID`, or `UNAVAILABLE`.
2. **Session Gate:** Current time is outside configured intraday entry windows or past forced square-off time.
3. **Daily Loss & Trade Count Gate:** Daily realized + unrealized loss has reached `max_daily_loss`, or `max_trades_per_day` / `max_open_positions` is reached.
4. **Consecutive Loss Cooldown:** Configured consecutive-loss circuit breaker is active.
5. **Kill Switch:** Manual or automated emergency kill switch is engaged.
6. **Contract Liquidity Gate:** Selected CE/PE contract fails bid-ask spread, volume, OI, or theta/expiry-cutoff checks.

---

## 3. Position Sizing & Trade Controls

All parameters are stored in versioned `configs/risk.yaml` (never hardcoded):

- **Capital & Risk Per Trade:** Maximum rupee risk per trade = `capital * risk_per_trade_pct`.
- **Effective-Dated Lot Sizing:** Quantity is floored to valid multiples of the NIFTY lot size active on that date, accounting for option premium, stop-loss distance, estimated slippage, and transaction charges.
- **Stop-Loss & Target Validation:** Every approved trade must have a defined structural/price stop-loss, target, and minimum required reward-to-risk ratio before order simulation.
- **Live Trading Lock:** V1 enforces `live_trading_enabled: false` at both configuration and code-boundary levels.
