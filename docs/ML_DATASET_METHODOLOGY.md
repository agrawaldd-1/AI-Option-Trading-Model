# ML Dataset Methodology (`dataset_v1.0.0`)

- **Decision Timeline:** Completed NIFTY `5m` candles (`NSE:NIFTY50-INDEX`).
- **Point-in-Time Alignment:** Every upstream record (`MarketFeature`, `StructureStateSnapshot`, `DetectedPattern`, `DetectedChartPattern`, `DetectedSetup`, `MarketContextSnapshot`, `VolatilitySnapshot`, `OptionChainAnalysis`) is queried strictly with `available_at <= decision_timestamp`.
- **1H Coverage:** Both `agg_5m_to_1h` (`7,182`) and `agg_5m_to_1h_session_end` (`1,198`) records (`8,380` total) are included.
- **Chronological Splitting:** Ordered IST trading sessions (`60%` train, `15%` validation, `10%` calibration, `15%` test) with label-window purging (`label_end_time <= next_split_start`) and `6`-bar embargo.
- **Assumptions & Limitations:** EOD options availability assumes `18:00 IST` publication time (documented assumption, not independently verified exchange timestamps). Genuine NIFTY spot volume is unavailable (`vwap_available_flag=0`).
