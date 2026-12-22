# Execution Simulation Rules (`v1.0.0`)

- **Virtual Long CE/PE Only:** Orders are eligible at `available_at + latency_seconds` (`5s`).
- **Side-Aware Fills (`fill_engine.py`):** `BUY` fills at `ask * (1 + entry_slippage_pct)`; `SELL` fills at `bid * (1 - exit_slippage_pct)`. Partial fills occur only when `available_volume < requested_qty` and `allow_partial_fills_only_with_liquidity_evidence = true`.
- **Ambiguous OHLC Bars (`exit_engine.py`):** When both stop-loss and target are crossed in the same bar, `CONSERVATIVE_STOP_FIRST` triggers `STOP_LOSS_AMBIGUOUS_BAR` (never assuming the more profitable sequence).
- **Gap & Missing Exit Handling:** Gap-through stop-losses fill at `min(bar_open, stop_loss_price, bar_bid)`. Missing exit quotes return `UNRESOLVED_MISSING_EXIT_QUOTE` without fabricating a close.
