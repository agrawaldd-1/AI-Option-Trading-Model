from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class VolatilitySnapshot(Base):
    __tablename__ = "volatility_snapshots"
    __table_args__ = (
        UniqueConstraint("underlying", "timeframe", "timestamp", "configuration_version", "dataset_version", name="uq_vol_snap_id"),
        Index("ix_vol_snap_tf_avail", "underlying", "timeframe", "available_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    vix_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    vix_pct_change: Mapped[float | None] = mapped_column(Float, nullable=True)
    vix_trend: Mapped[str] = mapped_column(String(16), nullable=False, default="UNKNOWN")
    vix_percentile: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_volatility: Mapped[float | None] = mapped_column(Float, nullable=True)
    rv_percentile: Mapped[float | None] = mapped_column(Float, nullable=True)
    atr_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    atm_iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv_percentile: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv_rank: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv_rv_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv_rv_classification: Mapped[str] = mapped_column(String(32), nullable=False, default="UNAVAILABLE")
    expected_move_points: Mapped[float | None] = mapped_column(Float, nullable=True)
    volatility_regime: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    data_quality_status: Mapped[str] = mapped_column(String(24), nullable=False)
    vix_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    rv_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    iv_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    regime_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    feature_version: Mapped[str] = mapped_column(String(32), nullable=False)
    options_version: Mapped[str] = mapped_column(String(32), nullable=False)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False)


class VolatilityRegimeEvent(Base):
    __tablename__ = "volatility_regime_events"
    __table_args__ = (
        UniqueConstraint("underlying", "timeframe", "timestamp", "new_regime", "configuration_version", "dataset_version", name="uq_vol_reg_ev"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    previous_regime: Mapped[str] = mapped_column(String(32), nullable=False)
    new_regime: Mapped[str] = mapped_column(String(32), nullable=False)
    supporting_evidence_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    conflicting_evidence_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False)


class VolatilityComputationJob(Base):
    __tablename__ = "volatility_computation_jobs"
    __table_args__ = (
        Index(
            "uq_vol_jobs_active_running",
            "underlying",
            "timeframe",
            "configuration_version",
            unique=True,
            postgresql_where=text("job_status = 'RUNNING'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    job_status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    processed_bars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshots_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    regime_events_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    computation_duration: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_memory_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class VolatilityQualityReport(Base):
    __tablename__ = "volatility_quality_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(Integer, ForeignKey("volatility_computation_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    total_snapshots: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_snapshots: Mapped[int] = mapped_column(Integer, nullable=False)
    timestamp_violations: Mapped[int] = mapped_column(Integer, nullable=False)
    non_finite_values: Mapped[int] = mapped_column(Integer, nullable=False)
    quality_audit_status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class NewsArticle(Base):
    __tablename__ = "news_articles"
    __table_args__ = (UniqueConstraint("source_name", "article_id", name="uq_news_src_art_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    article_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_name: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en")
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    first_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    is_near_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cluster_id: Mapped[str | None] = mapped_column(String(32), nullable=True)


class NewsArticleVersion(Base):
    __tablename__ = "news_article_versions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    article_db_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("news_articles.id", ondelete="CASCADE"), nullable=False, index=True)
    version_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    headline: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NewsClassification(Base):
    __tablename__ = "news_classifications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    article_db_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("news_articles.id", ondelete="CASCADE"), nullable=False, index=True)
    relevance_status: Mapped[str] = mapped_column(String(24), nullable=False)
    topics_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    sentiment: Mapped[str] = mapped_column(String(24), nullable=False)
    sentiment_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    impact_level: Mapped[str] = mapped_column(String(24), nullable=False)
    event_category: Mapped[str] = mapped_column(String(32), nullable=False)
    classifier_version: Mapped[str] = mapped_column(String(32), nullable=False)


class NewsProviderIngestionJob(Base):
    __tablename__ = "news_provider_ingestion_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    job_status: Mapped[str] = mapped_column(String(32), nullable=False)
    ingested_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NewsSentimentSnapshot(Base):
    __tablename__ = "news_sentiment_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    window_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    feed_status: Mapped[str] = mapped_column(String(40), nullable=False)
    unique_relevant_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    aggregate_sentiment_label: Mapped[str] = mapped_column(String(24), nullable=False)
    aggregate_research_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)


class EconomicEvent(Base):
    __tablename__ = "economic_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    event_name: Mapped[str] = mapped_column(String(256), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    schedule_known_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_release_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    expected_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actual_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    impact_level: Mapped[str] = mapped_column(String(24), nullable=False, default="UNKNOWN")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="SCHEDULED")


class EconomicEventVersion(Base):
    __tablename__ = "economic_event_versions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_db_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("economic_events.id", ondelete="CASCADE"), nullable=False, index=True)
    version_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EventRiskSnapshot(Base):
    __tablename__ = "event_risk_snapshots"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    risk_level: Mapped[str] = mapped_column(String(24), nullable=False)
    coverage_status: Mapped[str] = mapped_column(String(40), nullable=False)
    reasons_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)


class MarketContextSnapshot(Base):
    __tablename__ = "market_context_snapshots"
    __table_args__ = (
        UniqueConstraint("underlying", "timeframe", "as_of", "configuration_version", "dataset_version", name="uq_mcs_id"),
        Index("ix_mcs_tf_asof", "underlying", "timeframe", "as_of"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    underlying: Mapped[str] = mapped_column(String(32), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    volatility_regime: Mapped[str] = mapped_column(String(32), nullable=False)
    vix_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    vix_trend: Mapped[str] = mapped_column(String(16), nullable=False)
    realized_volatility: Mapped[float | None] = mapped_column(Float, nullable=True)
    atm_iv: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv_percentile: Mapped[float | None] = mapped_column(Float, nullable=True)
    iv_rv_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_move_points: Mapped[float | None] = mapped_column(Float, nullable=True)
    news_sentiment: Mapped[str] = mapped_column(String(24), nullable=False)
    event_risk: Mapped[str] = mapped_column(String(24), nullable=False)
    data_quality: Mapped[str] = mapped_column(String(24), nullable=False)
    freshness_metadata_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    evidence_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    unavailable_features_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    configuration_version: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence_probability: Mapped[float | None] = mapped_column(Float, nullable=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
