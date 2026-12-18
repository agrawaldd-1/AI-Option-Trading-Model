from datetime import datetime
from typing import Any

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.market_data.schemas.candle import SupportedTimeframe
from app.market_data.services.data_access import HistoricalDataAccessService
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.services.features.alignment import build_point_in_time_mtf_dataset
from app.services.indicators.breadth import (
    compute_available_universe_breadth,
    compute_sector_relative_strength,
)
from app.services.indicators.registry import REGISTRY

router = APIRouter(prefix="/technical-analysis", tags=["Technical Analysis"])


def _resolve_instrument(db: Session, symbol: str) -> Instrument:
    inst = db.execute(
        select(Instrument).where(Instrument.symbol == symbol).limit(1)
    ).scalar_one_or_none()
    if inst is None:
        raise HTTPException(status_code=404, detail=f"Instrument '{symbol}' not found.")
    return inst


@router.get("/indicators")
def list_indicators(category: str | None = None) -> dict[str, Any]:
    items = REGISTRY.list_definitions(category=category)
    return {"count": len(items), "items": items}


@router.get("/snapshot")
def get_technical_snapshot(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "5m",
    feature_version: str | None = None,
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = _resolve_instrument(db, symbol)
    stmt = select(MarketFeature).where(
        MarketFeature.instrument_id == inst.id,
        MarketFeature.timeframe == timeframe,
    )
    if feature_version:
        stmt = stmt.where(MarketFeature.feature_version == feature_version)
    if as_of_timestamp is not None:
        stmt = stmt.where(MarketFeature.available_at <= as_of_timestamp)
    stmt = stmt.order_by(MarketFeature.timestamp.desc(), MarketFeature.computed_at.desc()).limit(1)
    feat = db.execute(stmt).scalar_one_or_none()
    if feat is None:
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "available": False,
            "message": "No computed features found for this instrument/timeframe.",
        }
    return {
        "symbol": symbol,
        "instrument_id": inst.id,
        "timeframe": timeframe,
        "available": True,
        "timestamp": feat.timestamp.isoformat(),
        "candle_close_time": feat.candle_close_time.isoformat(),
        "available_at": feat.available_at.isoformat(),
        "feature_version": feat.feature_version,
        "quality_status": feat.quality_status,
        "unavailable_features": feat.unavailable_features,
        "values": feat.features_json,
    }


@router.get("/series")
def get_technical_series(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "5m",
    start_ts: datetime | None = None,
    end_ts: datetime | None = None,
    as_of_timestamp: datetime | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    inst = _resolve_instrument(db, symbol)
    dal = HistoricalDataAccessService(db)
    candles = dal.get_candles(
        instrument_id=inst.id,
        timeframe=timeframe,
        start_ts=start_ts,
        end_ts=end_ts,
        as_of_timestamp=as_of_timestamp,
        limit=limit,
    )
    if not candles:
        return {"symbol": symbol, "timeframe": timeframe, "count": 0, "items": []}

    ts_list = [c.timestamp for c in candles]
    feat_rows = {
        f.timestamp: f
        for f in db.execute(
            select(MarketFeature).where(
                MarketFeature.instrument_id == inst.id,
                MarketFeature.timeframe == timeframe,
                MarketFeature.timestamp.in_(ts_list),
            )
        )
        .scalars()
        .all()
    }

    items = []
    for c in candles:
        f = feat_rows.get(c.timestamp)
        items.append(
            {
                "timestamp": c.timestamp.isoformat(),
                "open": float(c.open),
                "high": float(c.high),
                "low": float(c.low),
                "close": float(c.close),
                "volume": int(c.volume),
                "features": f.features_json if f else {},
                "unavailable_features": f.unavailable_features if f else [],
            }
        )
    return {"symbol": symbol, "timeframe": timeframe, "count": len(items), "items": items}


@router.get("/levels")
def get_price_levels(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "5m",
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = get_technical_snapshot(symbol=symbol, timeframe=timeframe, as_of_timestamp=as_of_timestamp, db=db)
    if not snap.get("available"):
        return snap
    vals = snap["values"]
    level_keys = (
        "pdh", "pdl", "pdc", "pwh", "pwl", "day_open", "opening_gap", "opening_gap_pct",
        "orh_15", "orl_15", "orh_30", "orl_30", "pivot", "cpr_bc", "cpr_tc", "cpr_top",
        "cpr_bottom", "r1", "r2", "r3", "s1", "s2", "s3",
        "dist_pdh_pct", "dist_pdl_pct", "dist_pdc_pct", "dist_pivot_pct",
    )
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "timestamp": snap["timestamp"],
        "levels": {k: vals.get(k) for k in level_keys if k in vals},
    }


@router.get("/structure")
def get_market_structure(
    symbol: str = "NSE:NIFTY50-INDEX",
    timeframe: SupportedTimeframe = "5m",
    as_of_timestamp: datetime | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    snap = get_technical_snapshot(symbol=symbol, timeframe=timeframe, as_of_timestamp=as_of_timestamp, db=db)
    if not snap.get("available"):
        return snap
    vals = snap["values"]
    struct_keys = (
        "rolling_high_20", "rolling_low_20", "confirmed_swing_high", "confirmed_swing_low",
        "swing_high_event_ts", "swing_low_event_ts", "structure_label", "market_bias",
        "bos_event", "choch_event", "nearest_resistance", "nearest_support",
    )
    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "timestamp": snap["timestamp"],
        "structure": {k: vals.get(k) for k in struct_keys if k in vals},
    }


@router.get("/breadth")
def get_market_breadth(
    limit_days: int = Query(default=30, ge=5, le=252),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute available-stock-universe daily breadth & sector relative strength."""
    equities = list(
        db.execute(select(Instrument).where(Instrument.instrument_type == "EQUITY")).scalars().all()
    )
    if not equities:
        return {"available": False, "message": "No equity datasets imported yet."}

    eq_ids = [e.id for e in equities]
    id_to_sym = {e.id: e.symbol for e in equities}
    rows = db.execute(
        select(MarketCandle.instrument_id, MarketCandle.timestamp, MarketCandle.close)
        .where(
            MarketCandle.instrument_id.in_(eq_ids),
            MarketCandle.timeframe == "1d",
            MarketCandle.quality_status == "VALID",
        )
        .order_by(MarketCandle.timestamp.asc())
    ).all()

    if not rows:
        return {"available": False, "message": "No 1d equity candles found."}

    df_eq = pd.DataFrame(
        [{"ts": r[1], "sym": id_to_sym[r[0]], "close": float(r[2])} for r in rows]
    )
    wide_eq = df_eq.pivot_table(index="ts", columns="sym", values="close", aggfunc="last").tail(220)
    breadth_df = compute_available_universe_breadth(wide_eq, total_universe_count=len(equities)).tail(limit_days)

    latest = breadth_df.iloc[-1].to_dict() if not breadth_df.empty else {}
    return {
        "available": True,
        "universe_label": "available_stock_universe_breadth",
        "survivorship_bias_caveat": "Computed over available imported equities; historical index constituent membership is not assumed.",
        "latest_timestamp": breadth_df.index[-1].isoformat() if not breadth_df.empty else None,
        "latest": {k: (None if pd.isna(v) else v) for k, v in latest.items()},
    }


@router.get("/mtf-snapshot")
def get_multi_timeframe_snapshot(
    feature_version: str = "1.0.1",
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    nifty = _resolve_instrument(db, "NSE:NIFTY50-INDEX")
    vix = db.execute(select(Instrument).where(Instrument.symbol == "NSE:INDIAVIX").limit(1)).scalar_one_or_none()
    df = build_point_in_time_mtf_dataset(
        db=db,
        nifty_id=nifty.id,
        vix_id=vix.id if vix else None,
        feature_version=feature_version,
        limit_5m=50,
    )
    if df.empty:
        return {"available": False, "message": "No multi-timeframe features computed for this version."}
    last = df.iloc[-1].to_dict()
    return {
        "available": True,
        "feature_version": feature_version,
        "row": {k: (v.isoformat() if hasattr(v, "isoformat") else (None if pd.isna(v) else v)) for k, v in last.items()},
    }
