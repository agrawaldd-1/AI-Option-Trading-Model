# Phase 5 — Candlestick Pattern Recognition Engine

## 1. Architecture
- **23 Deterministic Detectors:** 8 Bullish (`HAMMER`, `BULLISH_ENGULFING`, `MORNING_STAR`, `THREE_WHITE_SOLDIERS`, `PIERCING_LINE`, `BULLISH_MARUBOZU`, `TWEEZER_BOTTOM`, `BULLISH_HARAMI`), 8 Bearish (`SHOOTING_STAR`, `BEARISH_ENGULFING`, `EVENING_STAR`, `THREE_BLACK_CROWS`, `DARK_CLOUD_COVER`, `BEARISH_MARUBOZU`, `TWEEZER_TOP`, `BEARISH_HARAMI`), and 7 Neutral (`DOJI`, `DRAGONFLY_DOJI`, `GRAVESTONE_DOJI`, `SPINNING_TOP`, `INSIDE_BAR`, `OUTSIDE_BAR`, `HARAMI_CROSS`).
- **Configuration (`configs/patterns/candlestick.yaml`):** Versioned (`1.0.0`), Pydantic-validated, pinned to Phase 4 `feature_version: "1.0.1"`, with explicit `gap_policy: "intraday_relaxed"` and `session_boundary_policy: "strict_same_session"`.
- **Context & Lifecycle:** Geometry is evaluated independently of Phase 4 `v1.0.1` context (`SUPPORTIVE`, `CONFLICTING`, `NEUTRAL`, `UNAVAILABLE`). Lifecycle transitions (`PENDING_CONFIRMATION` -> `CONFIRMED` / `INVALIDATED` / `EXPIRED`) are persisted as immutable `pattern_lifecycle_events` and reconstructed point-in-time at `as_of_timestamp`.
- **Safety:** `confidence_probability` remains `null` until empirical validation and calibration in later phases; `LIVE_TRADING_ENABLED=false`.
