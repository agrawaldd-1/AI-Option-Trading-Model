from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.services.events.calendar import load_events_config
from app.services.events.event_risk import evaluate_event_risk
from app.services.events.schemas import CanonicalEconomicEvent
from app.services.market_context.context_engine import fuse_market_context
from app.services.news.aggregation import aggregate_news_sentiment
from app.services.news.configuration import load_news_config
from app.services.news.engine import process_raw_news_batch
from app.services.news.providers.disabled_provider import DisabledExternalNewsProvider
from app.services.volatility.schemas import (
    ImpliedVolatilityContext,
    RealizedVolatilityResult,
    VixAnalysisResult,
    VolatilityRegimeResult,
)

UTC = ZoneInfo("UTC")


def _pg_available() -> bool:
    if "postgresql" not in get_settings().DATABASE_URL:
        return False
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
        return True
    except Exception:
        return False


def test_news_dedup_sanitization_relevance_and_unavailable_vs_neutral() -> None:
    cfg = load_news_config()
    t0 = datetime(2025, 11, 20, 10, 0, tzinfo=UTC)
    raw = [
        {
            "article_id": "a1",
            "headline": "<b>RBI</b> signals dovish rate cut supporting Nifty rally",
            "source_name": "official_feed",
            "source_url": "https://example.com/a1",
            "published_at": t0.isoformat(),
            "available_at": t0.isoformat(),
        },
        # Near-duplicate syndicated story
        {
            "article_id": "a2",
            "headline": "RBI signals dovish rate cut supporting Nifty rally today",
            "source_name": "syndicated_feed",
            "source_url": "https://example.com/a2",
            "published_at": (t0 + timedelta(minutes=2)).isoformat(),
            "available_at": (t0 + timedelta(minutes=2)).isoformat(),
        },
        # Missing publication timestamp -> rejected
        {"article_id": "bad1", "headline": "No timestamp", "source_name": "s"},
    ]
    processed, rejected = process_raw_news_batch(raw, cfg)
    assert rejected == 1
    assert len(processed) == 2
    assert processed[0].relevance_status == "RELEVANT"
    assert processed[0].sentiment == "POSITIVE"
    assert processed[1].is_near_duplicate is True

    agg = aggregate_news_sentiment(processed, t0 + timedelta(minutes=10), 60, cfg, provider_available=True)
    assert agg.unique_relevant_count == 1  # Near-duplicate not double-weighted
    assert agg.aggregate_sentiment_label == "POSITIVE"

    # Missing news must return HISTORICAL_NEWS_UNAVAILABLE / UNKNOWN, never NEUTRAL
    agg_empty = aggregate_news_sentiment([], t0, 60, cfg, provider_available=False)
    assert agg_empty.feed_status == "HISTORICAL_NEWS_UNAVAILABLE"
    assert agg_empty.aggregate_sentiment_label == "UNKNOWN"

    assert DisabledExternalNewsProvider().get_provider_status()["status"] == "HISTORICAL_NEWS_UNAVAILABLE"


def test_economic_event_masking_risk_windows_and_unknown_empty_calendar() -> None:
    cfg = load_events_config()
    t_sched = datetime(2025, 11, 20, 10, 0, tzinfo=UTC)
    t_known = datetime(2025, 11, 15, 10, 0, tzinfo=UTC)
    ev = CanonicalEconomicEvent(
        event_id="rbi_mpc_nov",
        event_name="RBI MPC Decision",
        category="MONETARY_POLICY",
        scheduled_at=t_sched,
        schedule_known_at=t_known,
        actual_release_at=t_sched,
        available_at=t_sched,
        actual_value="6.25%",
        impact_level="HIGH",
        status="SCHEDULED",
    )

    # Empty unverified calendar -> UNKNOWN risk, never LOW
    r_unk = evaluate_event_risk([], t_sched, cfg, calendar_verified=False)
    assert r_unk.risk_level == "UNKNOWN" and r_unk.coverage_status == "ECONOMIC_EVENT_COVERAGE_UNKNOWN"

    # 30 min before scheduled release -> CRITICAL risk, actual_value masked as None
    r_pre = evaluate_event_risk([ev], t_sched - timedelta(minutes=30), cfg, calendar_verified=True)
    assert r_pre.risk_level == "CRITICAL"
    assert len(r_pre.active_events) == 1
    assert r_pre.active_events[0].actual_value is None

    # Cancelled event -> LOW risk
    ev_cancel = ev.model_copy(update={"status": "CANCELLED"})
    r_can = evaluate_event_risk([ev_cancel], t_sched, cfg, calendar_verified=True)
    assert r_can.risk_level == "LOW"


def test_market_context_fusion_and_safety_flags() -> None:
    ts = datetime(2025, 11, 20, 10, 0, tzinfo=UTC)
    ctx = fuse_market_context(
        underlying="NIFTY",
        timeframe="1d",
        as_of=ts,
        vix=VixAnalysisResult(vix_value=14.0, trend_state="STABLE", vix_available_at=ts),
        rv=RealizedVolatilityResult(primary_rv=0.12),
        iv=ImpliedVolatilityContext(atm_iv=0.15, iv_rv_ratio=1.25),
        regime=VolatilityRegimeResult(regime="NORMAL_VOLATILITY", classification_timestamp=ts, data_quality_status="PARTIAL"),
        news=None,
        event_risk=None,
    )
    assert ctx.execution_authorized is False
    assert ctx.confidence_probability is None
    assert ctx.news_sentiment == "UNKNOWN"
    assert ctx.event_risk == "UNKNOWN"


@pytest.mark.skipif(not _pg_available(), reason="PostgreSQL database not available")
def test_phase9_apis_read_only_and_honest_empty_news_events() -> None:
    client = TestClient(app)
    r_news = client.get("/api/v1/news/coverage")
    assert r_news.status_code == 200
    assert r_news.json()["status"] == "HISTORICAL_NEWS_UNAVAILABLE"

    r_prov = client.get("/api/v1/news/providers/status")
    assert r_prov.status_code == 200
    assert r_prov.json()["providers"][0]["enabled"] is False

    r_ev = client.get("/api/v1/events/risk")
    assert r_ev.status_code == 200
    assert r_ev.json()["risk_level"] == "UNKNOWN"
