# Backtest Stress Testing & Benchmarks

- **Benchmarks (`benchmark.py`):** Evaluates `STRATEGY_ONLY_COMPARATOR`, `STRATEGY_PLUS_FROZEN_ML`, and `STRATEGY_PLUS_ML_PLUS_RISK` on identical timestamps without introducing any operational strategy-only fallback.
- **Hypothetical Stress Scenarios (`stress_testing.py`):** `HIGHER_SLIPPAGE_2X`, `WIDER_SPREAD_2X`, `DELAYED_FILL_AND_GAP` (explicitly labelled `hypothetical = true`, or `NOT_APPLICABLE_INSUFFICIENT_DATA` when `net_pnl_inr` is `null`).
