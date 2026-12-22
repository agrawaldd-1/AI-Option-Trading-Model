# Backtest Data Requirements

## Current Availability (`check_historical_execution_data_readiness`)
- **NIFTY 5M Spot Candles:** `5,719,446` valid rows (`market_candles`).
- **Phase 10.3 Directional Signals:** `15,013` rows (`strategy_decision_ledger`).
- **Offline EOD Options Records:** `26,568` `option_chain_snapshots` (`1,230,237` EOD contract rows) — **lagged EOD context only, NOT executable intraday premiums**.
- **Intraday Executable Option Quotes:** `0` (`historical_backtest_status = INSUFFICIENT_EXECUTION_DATA`).

## Required Future Feeds (Phase 14)
1. Genuine historical/live intraday CE/PE bid/ask quotes with `quote_timestamp` availability.
2. Verified effective-dated NIFTY lot sizes.
