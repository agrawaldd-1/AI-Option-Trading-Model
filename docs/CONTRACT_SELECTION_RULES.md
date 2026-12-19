# Contract Selection Rules (v1.0.0)

- **Hard-Gate Eligibility (`contract_eligibility.py`):** Evaluates underlying (`NIFTY`), requested option type (`CE`/`PE`), unexpired status, DTE bounds (`0..45`), `available_at <= decision_timestamp`, positive traded premium, `volume >= 100`, `open_interest >= 500`, `|delta| in [0.15, 0.85]`, `iv in [0.03, 2.50]`, and live bid/ask spread (`<= 5%`) & staleness (`<= 15s`) in `LIVE_QUOTE_ANALYSIS` mode.
- **Research vs. Execution Eligibility:** In `HISTORICAL_EOD_RESEARCH`, contracts passing EOD gates are labeled `RESEARCH_ELIGIBLE` (never `EXECUTION_ELIGIBLE`) due to `CONTEMPORANEOUS_INTRADAY_QUOTE_UNAVAILABLE`. Execution eligibility also requires verified `lot_size` and known `affordability_status`.
- **Ranking & Safety:** Weighted normalized suitability score (`[0, 1]`) ranks eligible contracts only; `confidence_probability` is always `null` and `execution_authorized` is always `false`.
