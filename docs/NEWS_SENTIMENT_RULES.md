# News & Sentiment Rules (v1.0.0)

- **Provider Architecture:** `NewsProvider` interface with `DisabledExternalNewsProvider` (`HISTORICAL_NEWS_UNAVAILABLE`) and `load_offline_news_records` JSON/CSV importer. No external scraping or fabricated historical articles.
- **Normalization & Deduplication:** Requires timezone-aware `published_at` and `available_at`, sanitizes untrusted HTML, removes exact `(source_name, article_id)` duplicates, and flags near-duplicate syndicated stories via headline Jaccard similarity (`>= 0.75`) so they are not double-weighted.
- **Classification & Aggregation:** Topic relevance (`NIFTY50`, `MONETARY_POLICY`, `INFLATION`, etc.), rule-based baseline sentiment (`POSITIVE`, `NEGATIVE`, `NEUTRAL`, `MIXED`, `UNKNOWN`), and impact (`LOW`, `MEDIUM`, `HIGH`). Missing news explicitly returns `HISTORICAL_NEWS_UNAVAILABLE` / `UNKNOWN`, never `NEUTRAL`.
