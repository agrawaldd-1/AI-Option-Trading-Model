# Market Context Fusion Rules (v1.0.0)

- **Canonical `MarketContextSnapshot`:** Combines India VIX, NIFTY realized volatility, Phase 8.1 IV/RV/expected move, volatility regime, news sentiment, and economic event risk with separate freshness metadata and `unavailable_features` tracking.
- **Strict Non-Execution Guarantees:** `confidence_probability=null`, `execution_authorized=false`, no arbitrary combined indicator score, and no `BUY CE` / `BUY PE` signal generation.
