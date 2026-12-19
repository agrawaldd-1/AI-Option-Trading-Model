from datetime import datetime
from typing import Any

from app.services.events.schemas import EventRiskAssessment
from app.services.market_context.schemas import MarketContextSnapshotSchema
from app.services.news.schemas import AggregatedNewsSentiment
from app.services.volatility.schemas import (
    ImpliedVolatilityContext,
    RealizedVolatilityResult,
    VixAnalysisResult,
    VolatilityRegimeResult,
)


def fuse_market_context(
    *,
    underlying: str,
    timeframe: str,
    as_of: datetime,
    vix: VixAnalysisResult,
    rv: RealizedVolatilityResult,
    iv: ImpliedVolatilityContext,
    regime: VolatilityRegimeResult,
    news: AggregatedNewsSentiment | None,
    event_risk: EventRiskAssessment | None,
    configuration_version: str = "1.0.0",
    dataset_version: str | None = None,
) -> MarketContextSnapshotSchema:
    """
    Fuse volatility, options IV, news sentiment, and economic event risk into a single
    point-in-time MarketContextSnapshot without creating an arbitrary combined score or trade signal.
    """
    evidence: list[str] = [*regime.supporting_evidence]
    unavailable: list[str] = [*regime.missing_features]

    news_label = news.aggregate_sentiment_label if news is not None else "UNKNOWN"
    if news is None or news.feed_status in ("HISTORICAL_NEWS_UNAVAILABLE", "PROVIDER_UNAVAILABLE"):
        if "news_sentiment" not in unavailable:
            unavailable.append("news_sentiment")
        evidence.append("news_status=HISTORICAL_NEWS_UNAVAILABLE")
    else:
        evidence.append(f"news_sentiment={news_label} (n={news.unique_relevant_count})")

    ev_level = event_risk.risk_level if event_risk is not None else "UNKNOWN"
    if event_risk is None or event_risk.coverage_status == "ECONOMIC_EVENT_COVERAGE_UNKNOWN":
        if "economic_events" not in unavailable:
            unavailable.append("economic_events")
        evidence.append("event_coverage=ECONOMIC_EVENT_COVERAGE_UNKNOWN")
    else:
        evidence.append(f"event_risk={ev_level}")

    freshness: dict[str, Any] = {
        "vix_available_at": vix.vix_available_at.isoformat() if vix.vix_available_at else None,
        "vix_is_stale": vix.is_stale,
        "iv_available_at": iv.iv_available_at.isoformat() if iv.iv_available_at else None,
        "iv_is_lagged_eod": iv.is_lagged_eod,
        "news_feed_status": news.feed_status if news else "HISTORICAL_NEWS_UNAVAILABLE",
        "event_coverage_status": event_risk.coverage_status if event_risk else "ECONOMIC_EVENT_COVERAGE_UNKNOWN",
    }

    if regime.data_quality_status == "UNAVAILABLE":
        dq = "UNAVAILABLE"
    elif vix.is_stale:
        dq = "STALE"
    elif not unavailable:
        dq = "COMPLETE"
    else:
        dq = "INCOMPLETE"

    return MarketContextSnapshotSchema(
        underlying=underlying,
        timeframe=timeframe,
        as_of=as_of,
        volatility_regime=regime.regime,
        vix_value=vix.vix_value,
        vix_trend=vix.trend_state,
        realized_volatility=rv.primary_rv,
        atm_iv=iv.atm_iv,
        iv_percentile=iv.iv_percentile,
        iv_rv_ratio=iv.iv_rv_ratio,
        expected_move_points=iv.expected_move_points,
        news_sentiment=news_label,
        event_risk=ev_level,
        data_quality=dq,
        freshness_metadata=freshness,
        evidence=evidence,
        unavailable_features=unavailable,
        configuration_version=configuration_version,
        dataset_version=dataset_version,
        confidence_probability=None,
        execution_authorized=False,
    )
