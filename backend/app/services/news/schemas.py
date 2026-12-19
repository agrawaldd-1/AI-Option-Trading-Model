from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SentimentLabel = Literal["POSITIVE", "NEGATIVE", "NEUTRAL", "MIXED", "UNKNOWN"]
ImpactLevel = Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]
RelevanceStatus = Literal["RELEVANT", "IRRELEVANT", "UNKNOWN"]
NewsFeedStatus = Literal[
    "AVAILABLE_WITH_ARTICLES",
    "NO_RELEVANT_ARTICLES",
    "PROVIDER_UNAVAILABLE",
    "HISTORICAL_NEWS_UNAVAILABLE",
    "SENTIMENT_UNKNOWN",
]


class CanonicalNewsArticle(BaseModel):
    article_id: str
    headline: str
    summary: str | None = None
    source_name: str
    source_url: str | None = None
    published_at: datetime | None = None
    first_observed_at: datetime | None = None
    available_at: datetime
    updated_at: datetime | None = None
    language: str = "en"
    relevance_status: RelevanceStatus = "UNKNOWN"
    topics: list[str] = Field(default_factory=list)
    sentiment: SentimentLabel = "UNKNOWN"
    sentiment_score: float | None = None
    impact_level: ImpactLevel = "UNKNOWN"
    event_category: str = "OTHER"
    is_near_duplicate: bool = False
    cluster_id: str | None = None


class AggregatedNewsSentiment(BaseModel):
    as_of: datetime
    window_minutes: int
    feed_status: NewsFeedStatus
    unique_relevant_count: int = 0
    positive_count: int = 0
    negative_count: int = 0
    neutral_count: int = 0
    mixed_count: int = 0
    unknown_count: int = 0
    high_impact_count: int = 0
    dominant_categories: list[str] = Field(default_factory=list)
    aggregate_sentiment_label: SentimentLabel = "UNKNOWN"
    aggregate_research_score: float | None = None
    classifier_version: str = "rule_v1.0.0"
