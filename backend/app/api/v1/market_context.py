from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.market_data.schemas.candle import SupportedTimeframe
from app.models.phase9_intelligence import MarketContextSnapshot, VolatilityQualityReport

router = APIRouter(prefix="/market-context", tags=["Market Context Fusion"])


@router.get("/snapshot")
def get_market_context_snapshot(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(MarketContextSnapshot).where(
        MarketContextSnapshot.underlying == underlying,
        MarketContextSnapshot.timeframe == timeframe,
        MarketContextSnapshot.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(MarketContextSnapshot.dataset_version == dataset_version)
    if as_of_timestamp is not None:
        stmt = stmt.where(MarketContextSnapshot.as_of <= as_of_timestamp)
    snap = db.execute(stmt.order_by(MarketContextSnapshot.as_of.desc()).limit(1)).scalar_one_or_none()
    if snap is None:
        return {
            "item": {
                "underlying": underlying,
                "timeframe": timeframe,
                "as_of": as_of_timestamp.isoformat() if as_of_timestamp else None,
                "volatility_regime": "UNCERTAIN",
                "vix_trend": "UNKNOWN",
                "news_sentiment": "UNKNOWN",
                "event_risk": "UNKNOWN",
                "data_quality": "UNAVAILABLE",
                "confidence_probability": None,
                "execution_authorized": False,
            }
        }
    return {
        "item": {
            "underlying": snap.underlying,
            "timeframe": snap.timeframe,
            "as_of": snap.as_of.isoformat(),
            "volatility_regime": snap.volatility_regime,
            "vix_value": snap.vix_value,
            "vix_trend": snap.vix_trend,
            "realized_volatility": snap.realized_volatility,
            "atm_iv": snap.atm_iv,
            "iv_percentile": snap.iv_percentile,
            "iv_rv_ratio": snap.iv_rv_ratio,
            "expected_move_points": snap.expected_move_points,
            "news_sentiment": snap.news_sentiment,
            "event_risk": snap.event_risk,
            "data_quality": snap.data_quality,
            "freshness_metadata": snap.freshness_metadata_json,
            "evidence": snap.evidence_json,
            "unavailable_features": snap.unavailable_features_json,
            "configuration_version": snap.configuration_version,
            "dataset_version": snap.dataset_version,
            "confidence_probability": None,
            "execution_authorized": False,
        }
    }


@router.get("/history")
def get_market_context_history(
    underlying: str = "NIFTY",
    timeframe: SupportedTimeframe = "1d",
    as_of_timestamp: datetime | None = None,
    configuration_version: str = "1.0.1",
    dataset_version: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(MarketContextSnapshot).where(
        MarketContextSnapshot.underlying == underlying,
        MarketContextSnapshot.timeframe == timeframe,
        MarketContextSnapshot.configuration_version == configuration_version,
    )
    if dataset_version is not None:
        stmt = stmt.where(MarketContextSnapshot.dataset_version == dataset_version)
    if as_of_timestamp is not None:
        stmt = stmt.where(MarketContextSnapshot.as_of <= as_of_timestamp)
    rows = list(db.execute(stmt.order_by(MarketContextSnapshot.as_of.desc()).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "as_of": r.as_of.isoformat(),
                "volatility_regime": r.volatility_regime,
                "vix_value": r.vix_value,
                "realized_volatility": r.realized_volatility,
                "atm_iv": r.atm_iv,
                "news_sentiment": r.news_sentiment,
                "event_risk": r.event_risk,
                "data_quality": r.data_quality,
            }
            for r in rows
        ],
    }


@router.get("/quality")
def get_market_context_quality(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(VolatilityQualityReport).order_by(VolatilityQualityReport.id.desc()).limit(10)).scalars().all())
    return {
        "volatility_quality_reports": len(rows),
        "latest_status": rows[0].quality_audit_status if rows else "PENDING",
        "news_coverage": "HISTORICAL_NEWS_UNAVAILABLE",
        "event_coverage": "ECONOMIC_EVENT_COVERAGE_UNKNOWN",
    }
