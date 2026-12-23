from datetime import datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.strategies import StrategyDecisionLedger
from app.services.live_data.feature_updates import compute_incremental_live_features

ONLINE_STRATEGY_DATASET_IDENTITY = "ONLINE_LIVE_STRATEGY_V1"
IST = ZoneInfo("Asia/Kolkata")


def evaluate_live_strategy_on_completed_candle(
    db: Session,
    *,
    horizon_minutes: int = 15,
    max_staleness_seconds: float = 900.0,
    candle_timestamp: datetime | None = None,
    bypass_safety_gate_for_test: bool = False,
) -> dict[str, Any]:
    """
    Evaluate causal live strategy rules on a completed 5m candle and persist an
    isolated StrategyDecisionLedger record (`ONLINE_LIVE_STRATEGY_V1`).
    Remains disabled unless LIVE_PIPELINE_INFERENCE_ENABLED=true.
    """
    if not bypass_safety_gate_for_test and not get_settings().LIVE_PIPELINE_INFERENCE_ENABLED:
        return {
            "status": "DISABLED_BY_SAFETY_LOCK",
            "reason": "LIVE_PIPELINE_INFERENCE_ENABLED is false until causal parity is verified.",
            "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
            "execution_authorized": False,
        }
    feat_res = compute_incremental_live_features(
        db,
        horizon_minutes=horizon_minutes,
        max_staleness_seconds=max_staleness_seconds,
        candle_timestamp=candle_timestamp,
        bypass_safety_gate_for_test=bypass_safety_gate_for_test,
    )
    if feat_res.get("status") != "READY":
        return {
            "status": "FAILED_CLOSED",
            "reason": feat_res.get("reason", "UPSTREAM_FEATURES_NOT_READY"),
            "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
            "decision_timestamp": feat_res.get("decision_timestamp"),
            "execution_authorized": False,
        }

    dec_ts = datetime.fromisoformat(feat_res["decision_timestamp"])
    avail_ts = datetime.fromisoformat(feat_res["available_at"])
    ind = feat_res.get("indicators", {})
    ema_20 = ind.get("ema_20")
    rsi_14 = ind.get("rsi_14")

    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one()
    candle = db.execute(
        select(MarketCandle).where(
            MarketCandle.instrument_id == inst.id,
            MarketCandle.timeframe == "5m",
            MarketCandle.timestamp == dec_ts,
        )
    ).scalar_one()
    close_px = float(candle.close)

    ist_time = dec_ts.astimezone(IST).time()
    decision = "NO_TRADE"
    strategy_name = "LIVE_EMA_RSI_FILTER"
    daily_trend = "NEUTRAL"
    htf_bias = "NEUTRAL"
    rejections: list[str] = []

    if ist_time < time(9, 20) or ist_time > time(15, 15):
        rejections.append("OUTSIDE_STRATEGY_ENTRY_WINDOW")
    elif ema_20 is None or rsi_14 is None:
        rejections.append("INSUFFICIENT_WARMUP_INDICATORS")
    elif close_px > ema_20 and 52.0 <= rsi_14 <= 72.0:
        decision = "BUY_CE"
        daily_trend = "BULLISH"
        htf_bias = "BULLISH"
    elif close_px < ema_20 and 28.0 <= rsi_14 <= 48.0:
        decision = "BUY_PE"
        daily_trend = "BEARISH"
        htf_bias = "BEARISH"
    else:
        rejections.append("NO_DIRECTIONAL_EDGE")

    episode_key = f"live:{dec_ts.isoformat()}:{strategy_name}"
    stmt = (
        pg_insert(StrategyDecisionLedger)
        .values(
            underlying="NIFTY",
            timeframe="5m",
            research_profile=ONLINE_STRATEGY_DATASET_IDENTITY,
            strategy_version="1.0.2-live",
            dataset_version=ONLINE_STRATEGY_DATASET_IDENTITY,
            decision_timestamp=dec_ts,
            available_at=avail_ts,
            decision=decision,
            strategy_name=strategy_name,
            source_episode_key=episode_key,
            rejection_reasons_json=rejections,
            daily_trend=daily_trend,
            htf_bias=htf_bias,
            volatility_regime="NORMAL",
            confidence_probability=None,
            execution_authorized=False,
        )
        .on_conflict_do_nothing(constraint="uq_strat_ledger_ts")
    )
    db.execute(stmt)
    db.commit()

    return {
        "status": "READY",
        "dataset_identity": ONLINE_STRATEGY_DATASET_IDENTITY,
        "decision_timestamp": dec_ts.isoformat(),
        "available_at": avail_ts.isoformat(),
        "decision": decision,
        "strategy_name": strategy_name,
        "source_episode_key": episode_key,
        "rejection_reasons": rejections,
        "execution_authorized": False,
    }


__all__ = ["ONLINE_STRATEGY_DATASET_IDENTITY", "evaluate_live_strategy_on_completed_candle"]
