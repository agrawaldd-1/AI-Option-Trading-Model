from collections import Counter
from datetime import datetime, timedelta

from app.services.news.configuration import NewsConfig
from app.services.news.schemas import AggregatedNewsSentiment, CanonicalNewsArticle, SentimentLabel


def aggregate_news_sentiment(
    articles: list[CanonicalNewsArticle],
    as_of: datetime,
    window_minutes: int,
    config: NewsConfig,
    provider_available: bool = False,
) -> AggregatedNewsSentiment:
    """
    Aggregate unique relevant articles available at <= as_of within [as_of - window_minutes, as_of].
    Explicitly distinguishes missing/unavailable news from NEUTRAL sentiment.
    Avoids double-weighting near-duplicate syndicated stories.
    """
    if not provider_available and not articles:
        return AggregatedNewsSentiment(
            as_of=as_of,
            window_minutes=window_minutes,
            feed_status="HISTORICAL_NEWS_UNAVAILABLE",
            aggregate_sentiment_label="UNKNOWN",
        )

    start_ts = as_of - timedelta(minutes=window_minutes)
    eligible = [
        a
        for a in articles
        if a.available_at <= as_of
        and a.available_at >= start_ts
        and a.relevance_status == "RELEVANT"
        and not a.is_near_duplicate
    ]

    if not eligible:
        return AggregatedNewsSentiment(
            as_of=as_of,
            window_minutes=window_minutes,
            feed_status="NO_RELEVANT_ARTICLES" if provider_available else "HISTORICAL_NEWS_UNAVAILABLE",
            aggregate_sentiment_label="UNKNOWN",
        )

    pos = sum(1 for a in eligible if a.sentiment == "POSITIVE")
    neg = sum(1 for a in eligible if a.sentiment == "NEGATIVE")
    neu = sum(1 for a in eligible if a.sentiment == "NEUTRAL")
    mix = sum(1 for a in eligible if a.sentiment == "MIXED")
    unk = sum(1 for a in eligible if a.sentiment == "UNKNOWN")
    high_imp = sum(1 for a in eligible if a.impact_level == "HIGH")
    cats = [c for c, _ in Counter(a.event_category for a in eligible).most_common(3)]

    scored = [a.sentiment_score for a in eligible if a.sentiment_score is not None]
    if not scored:
        return AggregatedNewsSentiment(
            as_of=as_of,
            window_minutes=window_minutes,
            feed_status="SENTIMENT_UNKNOWN",
            unique_relevant_count=len(eligible),
            unknown_count=unk,
            high_impact_count=high_imp,
            dominant_categories=cats,
            aggregate_sentiment_label="UNKNOWN",
            aggregate_research_score=None,
        )

    avg_score = round(sum(scored) / len(scored), 4)
    if avg_score >= config.aggregation.positive_threshold:
        agg_label: SentimentLabel = "POSITIVE"
    elif avg_score <= config.aggregation.negative_threshold:
        agg_label = "NEGATIVE"
    elif pos > 0 and neg > 0:
        agg_label = "MIXED"
    else:
        agg_label = "NEUTRAL"

    return AggregatedNewsSentiment(
        as_of=as_of,
        window_minutes=window_minutes,
        feed_status="AVAILABLE_WITH_ARTICLES",
        unique_relevant_count=len(eligible),
        positive_count=pos,
        negative_count=neg,
        neutral_count=neu,
        mixed_count=mix,
        unknown_count=unk,
        high_impact_count=high_imp,
        dominant_categories=cats,
        aggregate_sentiment_label=agg_label,
        aggregate_research_score=avg_score,
    )
