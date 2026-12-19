# Phase 9 — Volatility, News & Event Intelligence Engine

## Architecture
- **Configs (`v1.0.1`):** [volatility.yaml](file:///configs/volatility.yaml), [news.yaml](file:///configs/news.yaml), [events.yaml](file:///configs/events.yaml), [market_context.yaml](file:///configs/market_context.yaml) consuming `features=1.0.1` and `options_analysis=1.0.1` (isolated by `dataset_version`).
- **Services:** `backend/app/services/volatility/`, `backend/app/services/news/`, `backend/app/services/events/`, and `backend/app/services/market_context/`.
- **Database (`4bd51af7224b`):** 13 tables (`volatility_snapshots`, `volatility_regime_events`, `volatility_computation_jobs`, `volatility_quality_reports`, `news_articles`, `news_article_versions`, `news_classifications`, `news_provider_ingestion_jobs`, `news_sentiment_snapshots`, `economic_events`, `economic_event_versions`, `event_risk_snapshots`, `market_context_snapshots`).
- **APIs & Frontend:** `/api/v1/volatility/*`, `/api/v1/news/*`, `/api/v1/events/*`, `/api/v1/market-context/*`, and `/intelligence` (`MarketIntelligence.jsx`).
- **Safety & External Data Gate:** `LIVE_TRADING_ENABLED=false`, `execution_authorized=false`, `confidence_probability=null`, `HISTORICAL_NEWS_UNAVAILABLE`, and `ECONOMIC_EVENT_COVERAGE_UNKNOWN` (external news & event calendars remain deferred until verified licensed sources are configured).
