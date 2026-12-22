# Performance Metrics Specification (`performance_metrics.py`)

- **Undefined Metrics:** When `closed_trades == 0`, all return/ratio metrics return `null` with `undefined_reason = "NO_CLOSED_TRADES_AVAILABLE"` (never `0%` win rate or `0` profit factor).
- **Minimum Sample & Annualization:** Sharpe, Sortino, and Calmar require `closed_trades >= 5` and use `sqrt(252)` trading-days annualization (`SQRT_252_TRADING_DAYS`).
- **Metrics Computed:** Gross/Net P&L, Total Return, Win/Loss Rate, Avg Win/Loss, Profit Factor, Expectancy, Payoff Ratio, Max Drawdown, Recovery Factor, Sharpe, Sortino, Calmar, Total Charges & Slippage, Avg Holding Duration, Max Consecutive Losses, plus Strategy/Regime/Exit breakdowns (marking subgroups `< 30` as `insufficient_sample = true`).
