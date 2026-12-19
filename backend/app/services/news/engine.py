from typing import Any

from app.services.news.classification import classify_article
from app.services.news.configuration import NewsConfig, load_news_config
from app.services.news.deduplication import deduplicate_articles
from app.services.news.normalization import normalize_news_record
from app.services.news.schemas import CanonicalNewsArticle


def process_raw_news_batch(
    raw_items: list[dict[str, Any]],
    config: NewsConfig | None = None,
) -> tuple[list[CanonicalNewsArticle], int]:
    """Normalize, deduplicate, and classify a batch of raw news items. Returns (processed, rejected_count)."""
    cfg = config or load_news_config()
    normalized: list[CanonicalNewsArticle] = []
    rejected = 0
    for raw in raw_items:
        art = normalize_news_record(raw)
        if art is None or art.language not in cfg.providers.allowed_languages:
            rejected += 1
            continue
        normalized.append(art)

    deduped = deduplicate_articles(normalized, cfg.relevance.near_duplicate_jaccard_threshold)
    classified = [classify_article(a) for a in deduped]
    return classified, rejected
