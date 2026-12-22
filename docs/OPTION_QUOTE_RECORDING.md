# Option Quote Recording

## Purpose
Historical Phase 3/8 options datasets lacked intraday executable bid-ask quotes, preventing genuine historical options backtesting in Phase 13. Phase 14's `option_recorder.py` records live intraday option quotes and market depth during market hours.

## Recorded Fields
- Contract symbol, underlying, expiry, strike, option type (`CE`/`PE`)
- Capture timestamp (UTC and IST), quote availability timestamp
- Best bid price/qty, best ask price/qty, spread, LTP, volume, OI
- Market depth snapshot and liquidity quality flags

## Quality & Usage Rules
- Quotes with crossed/inverted markets (`bid > ask`), missing prices, or stale timestamps are flagged and excluded from executable readiness counts.
- Recorded quotes feed future Phase 13 genuine backtesting readiness checks (`liquidity_covered_quotes_count`, `metadata_provenance_verified`).
