# Phase 7 — Chart Pattern Recognition Engine

## Architecture
- **Configuration:** `configs/chart_patterns.yaml` (`v1.0.0`) consuming `features=1.0.1`, `candlestick_patterns=1.0.0`, `market_structure=1.0.1`.
- **Services (`backend/app/services/chart_patterns/`):** Geometry & trendline OLS/quadratic math, causal swing sequence processor, 18 pattern detectors (`reversals/`, `continuation/`, `advanced/`), `confirmation.py` (close-only breakout + retest + post-confirmation failure), `lifecycle.py`, `context.py`, `quality.py`, `historical_replay.py`.
- **Database:** Migration `1bad266e80a5` adds 7 tables (`chart_pattern_definitions`, `detected_chart_patterns`, `chart_pattern_anchors`, `chart_pattern_boundaries`, `chart_pattern_lifecycle_events`, `chart_pattern_detection_jobs`, `chart_pattern_quality_reports`).
- **APIs & Frontend:** `/api/v1/chart-patterns/*` and `/chart-patterns` (`ChartPatterns.jsx`) rendering swing anchors and frozen boundaries.
- **Safety:** `LIVE_TRADING_ENABLED=false`, FYERS live integration deferred, `confidence_probability=null`.
