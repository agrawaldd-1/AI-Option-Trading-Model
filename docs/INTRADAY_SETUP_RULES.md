# Intraday Setup Rules (v1.0.0)

All 15 setups are research lifecycle detections (`PENDING_CONFIRMATION`, `CONFIRMED`, `INVALIDATED`, `EXPIRED`, `UNAVAILABLE`), never trade executions:

- **Group A (Opening Range & Breakouts):** `OPENING_RANGE_BREAKOUT`, `PDH_BREAKOUT`, `PDL_BREAKDOWN`, `BREAKOUT_RETEST`, `FALSE_BREAKOUT`, `RANGE_BREAKOUT`.
- **Group B (VWAP):** `VWAP_BOUNCE`, `VWAP_REJECTION` — strictly require `bar.volume > 0` and valid `vwap`; return `UNAVAILABLE` on NIFTY spot (zero volume).
- **Group C (Gaps):** `GAP_UP_REVERSAL`, `GAP_DOWN_REVERSAL`, `GAP_FILL`, `PDC_REJECTION` using completed prior session close (`pdc`) and session open (`day_open`).
- **Group D (Trend & Pivots):** `CPR_BREAKOUT`, `PIVOT_POINT_REJECTION`, `TREND_PULLBACK` (combining structure state, EMA21, ATR retracement, and Phase 5 confirmed patterns).
