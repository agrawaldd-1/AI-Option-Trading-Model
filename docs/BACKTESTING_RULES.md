# Backtesting Rules (`configs/backtesting.yaml` `v1.0.0`)

- **Isolation:** Each backtest run uses an isolated `IsolatedPortfolioState` and never mutates operational `risk_capital_accounts` or `risk_kill_switch_states`.
- **Holdout Exclusion:** `validate_point_in_time_timestamps` blocks any timestamp after `2026-11-09` (`INDEPENDENT_HOLDOUT_EXCLUDED`).
- **Fail-Closed Data Policy:** `HISTORICAL_OPTIONS_BACKTEST` returns `INSUFFICIENT_EXECUTION_DATA` whenever `intraday_executable_option_quotes_count == 0`. Synthetic or EOD prices are never substituted for genuine intraday execution.
- **Pinned Upstream Versions:** Strategy `1.0.3` (`SPOT_RESEARCH_BASELINE`), Frozen ML `11d5.1.0` (`full_99_baseline_control_binary_lr_906a5473`, raw threshold `0.35357199572141323`), Risk `1.0.1`.
