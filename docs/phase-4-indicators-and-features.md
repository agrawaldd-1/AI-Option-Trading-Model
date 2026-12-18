# Phase 4 — Technical Indicator Engine & Feature Engineering

## 1. Conventions & Mathematical Guarantees
- **EMA Initialization (`ema_series`):** Causal SMA-seeded recursive EMA (`alpha = 2 / (period + 1)`), matching TA-Lib / TradingView.
- **Wilder Smoothing (`wilder_rma`):** Causal SMA-seeded recursive RMA (`alpha = 1 / period`) used in RSI (14), ATR (14), ADX/+DI/-DI (14), and Supertrend (ATR 10, mult 3).
- **Historical Volatility (`hv_10`, `hv_20`, `hv_30`):** Annualized log-return standard deviation using timeframe-aware bars-per-year (`1d: 252`, `1h: 252*7`, `15m: 252*25`, `5m: 252*75`).
- **Volume Indicators:** Strictly causal cumulative volume check (`vol.cumsum() > 0`). On spot indices (`NSE:NIFTY50-INDEX`, `NSE:INDIAVIX`) where `volume == 0`, all volume-dependent indicators (`vwap`, `obv`, `mfi_14`, `volume_sma_*`, `relative_volume`, `volume_zscore_20`) remain `NaN` / `Unavailable` and are never fabricated.
- **Market Structure:** Right-confirmed swings (`swing_left=2, swing_right=2`) are exposed **only** at `pivot_idx + swing_right`, never retrospectively.
- **Price Levels:** `PDH/PDL/PDC/CPR/Pivots` use the previous completed NSE trading session; `ORH15/ORL15` and `ORH30/ORL30` strictly require `5m` bars with all expected opening-range candles (`3` for OR15, `6` for OR30, no higher-timeframe fallback) and are exposed at `candle_close_time >= 09:30 IST` / `09:45 IST`.
- **Point-in-Time Alignment & EOD Policy:** `available_at = candle_close_time` (with `15:15–15:30 IST` session-end partial `1H` bars closing at `15:30 IST`). Daily NSE Bhavcopy EOD options settlement data uses an assumed `18:00 IST` (`15:30 + 2h30m`) publication availability policy (`EOD_PUBLICATION_DELAY`), explicitly preventing intra-day or pre-publication access.
- **Full-History Incremental Parity:** Incremental and date-range computations evaluate indicators over full history up to `end_ts` and upsert only the target slice, guaranteeing exact parity for recursive and cumulative features (`EMA 45`, `OBV`, `PWH/PWL`, `market_structure`).
- **Breadth:** Explicitly labeled `available_stock_universe_breadth` to document survivorship-bias limitations when historical index constituent membership is unavailable.
