from datetime import date, datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class BrokerTokenSession(Base):
    __tablename__ = "broker_token_sessions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="fyers")
    state_nonce: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_AUTH")
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    encrypted_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    access_token_masked: Mapped[str | None] = mapped_column(String(32), nullable=True)
    plan_tier: Mapped[str] = mapped_column(String(24), nullable=False, default="STANDARD")
    permissions_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    state_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class LiveIngestionJob(Base):
    __tablename__ = "live_ingestion_jobs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    job_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    job_type: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RUNNING")
    symbols_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    candles_persisted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quotes_persisted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gaps_detected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    queue_overflow_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LiveFeedHealth(Base):
    __tablename__ = "live_feed_health"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="fyers")
    feed_status: Mapped[str] = mapped_column(String(32), nullable=False, default="DISCONNECTED")
    ws_connected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delay_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    reconnect_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class WebSocketSessionRecord(Base):
    __tablename__ = "websocket_session_records"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    subscribed_symbols_json: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    messages_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicates_dropped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    out_of_order_dropped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DataGapRecord(Base):
    __tablename__ = "data_gap_records"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_symbol: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(16), nullable=False)
    gap_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    gap_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recovered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DETECTED")
    recovery_source: Mapped[str | None] = mapped_column(String(48), nullable=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class ExpiredOptionsDownloadCheckpoint(Base):
    __tablename__ = "expired_options_checkpoints"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    checkpoint_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    daily_requests_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class HoldoutCollectionReport(Base):
    __tablename__ = "holdout_collection_reports"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_date_ist: Mapped[date] = mapped_column(Date, unique=True, nullable=False)
    calendar_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    expected_5m_bars: Mapped[int] = mapped_column(Integer, nullable=False, default=75)
    observed_5m_bars: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    feature_coverage_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    options_quote_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    session_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
