from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.chart_patterns import DetectedChartPattern
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureStateSnapshot
from app.models.patterns import DetectedPattern
from app.models.phase9_intelligence import MarketContextSnapshot, VolatilitySnapshot
from app.models.setups import DetectedSetup
from app.services.chart_patterns.configuration import load_chart_patterns_config
from app.services.chart_patterns.engine import scan_chart_patterns
from app.services.features.engine import compute_all_indicators_for_frame
from app.services.intraday_setups.configuration import load_intraday_setups_config
from app.services.intraday_setups.engine import scan_intraday_setups
from app.services.live_data.candle_aggregator import _resolve_instrument
from app.services.market_structure.configuration import load_market_structure_config
from app.services.market_structure.engine import run_market_structure_engine
from app.services.patterns.configuration import load_candlestick_config
from app.services.patterns.engine import scan_candlestick_patterns
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.volatility.configuration import load_volatility_config
from app.services.volatility.engine import compute_volatility_series

LIVE_UPSTREAM_FEATURE_VERSION = "ONLINE_LIVE_FEATURES_V1"
LIVE_UPSTREAM_PATTERN_VERSION = "1.0.0-live"
LIVE_UPSTREAM_STRUCT_VERSION = "1.0.1-live"
LIVE_UPSTREAM_SETUP_VERSION = "1.0.1-live"
LIVE_UPSTREAM_CP_VERSION = "1.0.1-live"
LIVE_UPSTREAM_VOL_VERSION = "1.0.1-live"


def _load_recent_bars(
    db: Session,
    *,
    instrument_id: int,
    timeframe: str,
    as_of_ts: datetime,
    limit: int = 250,
) -> tuple[list[CandleBar], pd.DataFrame]:
    rows = list(
        db.execute(
            select(
                MarketCandle.timestamp,
                MarketCandle.open,
                MarketCandle.high,
                MarketCandle.low,
                MarketCandle.close,
                MarketCandle.volume,
                MarketCandle.quality_status,
                MarketCandle.source_version,
            )
            .where(
                MarketCandle.instrument_id == instrument_id,
                MarketCandle.timeframe == timeframe,
                MarketCandle.quality_status == "VALID",
                MarketCandle.timestamp <= as_of_ts,
            )
            .order_by(MarketCandle.timestamp.desc())
            .limit(limit)
        ).all()
    )
    tf_delta = {"5m": 5, "15m": 15, "1h": 60, "1d": 375}.get(timeframe, 5)
    bars: list[CandleBar] = []
    df_rows: list[dict[str, Any]] = []
    for r in reversed(rows):
        b = CandleBar(
            timestamp=r[0],
            candle_close_time=r[0] + timedelta(minutes=tf_delta),
            open=float(r[1]),
            high=float(r[2]),
            low=float(r[3]),
            close=float(r[4]),
            volume=int(r[5]),
            quality_status=r[6],
            source_version=r[7],
        )
        if is_valid_candle_bar(b, timeframe):
            bars.append(b)
            df_rows.append(
                {
                    "timestamp": r[0],
                    "open": float(r[1]),
                    "high": float(r[2]),
                    "low": float(r[3]),
                    "close": float(r[4]),
                    "volume": int(r[5]),
                    "quality_status": r[6],
                    "source_version": r[7],
                }
            )
    return bars, pd.DataFrame(df_rows)


def run_upstream_analysis_for_completed_candle(
    db: Session,
    *,
    candle_timestamp: datetime,
    timeframe: str = "5m",
    candle_available_at: datetime | None = None,
    symbol: str = "NSE:NIFTY50-INDEX",
) -> dict[str, Any]:
    """
    Event-driven continuous upstream analysis triggered by a completed, validated
    MarketCandle. Reuses Phase 4, 5, 6, 7, and 9 engines on a bounded causal warm-up
    window and persists isolated live records without backdating `available_at`.
    """
    inst = _resolve_instrument(db, symbol)
    if inst is None:
        return {"status": "UNAVAILABLE", "reason": "INSTRUMENT_NOT_FOUND"}

    bars, df = _load_recent_bars(db, instrument_id=inst.id, timeframe=timeframe, as_of_ts=candle_timestamp, limit=250)
    if not bars or bars[-1].timestamp != candle_timestamp:
        return {"status": "UNAVAILABLE", "reason": "CANDLE_NOT_VALID_OR_MISSING"}

    now_utc = datetime.now(timezone.utc)
    base_avail = candle_available_at or bars[-1].candle_close_time
    if base_avail.tzinfo is None:
        base_avail = base_avail.replace(tzinfo=timezone.utc)
    # Never backdate feature availability to candle_close if computed later
    actual_avail = max(base_avail, now_utc)

    # 1. Phase 4: Technical Indicators
    feat_df, _ = compute_all_indicators_for_frame(df, timeframe=timeframe)
    features_written = 0
    latest_feat_dict: dict[str, Any] = {}
    if not feat_df.empty:
        last_row = feat_df.iloc[-1]
        skip_cols = {"timestamp", "candle_close_time", "available_at", "quality_status", "source_version"}
        def _json_safe(val: Any) -> Any:
            if val is None or pd.isna(val):
                return None
            if isinstance(val, (datetime, date, pd.Timestamp)):
                return val.isoformat()
            if isinstance(val, Decimal):
                return float(val)
            if hasattr(val, "item"):
                val = val.item()
            if isinstance(val, bool):
                return bool(val)
            if isinstance(val, (int, float, str)):
                return float(val) if isinstance(val, (int, float)) else val
            return str(val)

        latest_feat_dict = {
            c: _json_safe(last_row[c])
            for c in feat_df.columns
            if c not in skip_cols
        }
        stmt = (
            pg_insert(MarketFeature)
            .values(
                instrument_id=inst.id,
                timeframe=timeframe,
                timestamp=candle_timestamp,
                candle_close_time=bars[-1].candle_close_time,
                available_at=actual_avail,
                feature_version=LIVE_UPSTREAM_FEATURE_VERSION,
                source_dataset_version=LIVE_UPSTREAM_FEATURE_VERSION,
                quality_status="VALID",
                ema_21=Decimal(str(round(float(last_row["ema_21"]), 6))) if pd.notna(last_row.get("ema_21")) else None,
                rsi_14=Decimal(str(round(float(last_row["rsi_14"]), 6))) if pd.notna(last_row.get("rsi_14")) else None,
                atr_14=Decimal(str(round(float(last_row["atr_14"]), 6))) if pd.notna(last_row.get("atr_14")) else None,
                features_json=latest_feat_dict,
                unavailable_features=[k for k, v in latest_feat_dict.items() if v is None],
            )
            .on_conflict_do_nothing(constraint="uq_market_features_inst_tf_ts_ver")
        )
        db.execute(stmt)
        features_written = 1

    # 2. Phase 5: Candlestick Patterns (5m, 15m)
    patterns_written = 0
    if timeframe in ("5m", "15m"):
        try:
            with db.begin_nested():
                pat_cfg = load_candlestick_config()
                pats, _ = scan_candlestick_patterns(bars, instrument=symbol, timeframe=timeframe, config=pat_cfg)
                for p in pats:
                    if p.candle_timestamp == candle_timestamp or p.confirmed_at == bars[-1].candle_close_time:
                        p_avail = max(p.confirmed_at or actual_avail, actual_avail)
                        db.execute(
                            pg_insert(DetectedPattern)
                            .values(
                                pattern_uid=f"live_{p.pattern_name}_{timeframe}_{p.candle_timestamp.isoformat()}",
                                instrument_id=inst.id,
                                timeframe=timeframe,
                                candle_timestamp=p.candle_timestamp,
                                pattern_name=p.pattern_name,
                                direction=p.direction,
                                confirmation_status=p.confirmation_status,
                                confirmed_at=p.confirmed_at,
                                available_at=p_avail,
                                pattern_version=LIVE_UPSTREAM_PATTERN_VERSION,
                                dataset_version=LIVE_UPSTREAM_PATTERN_VERSION,
                                strength_score=float(getattr(p, "strength_score", 0.5) or 0.5),
                            )
                            .on_conflict_do_nothing(constraint="uq_detected_patterns_uid_ver")
                        )
                        patterns_written += 1
        except Exception:
            pass

    # 3. Phase 6: Market Structure & Intraday Setups
    struct_written = 0
    setups_written = 0
    ms_res = None
    try:
        with db.begin_nested():
            ms_cfg = load_market_structure_config()
            if timeframe in ms_cfg.supported_timeframes:
                ms_res = run_market_structure_engine(bars, instrument=symbol, timeframe=timeframe, config=ms_cfg)
                if ms_res.snapshots:
                    snap = ms_res.snapshots[-1]
                    db.execute(
                        pg_insert(StructureStateSnapshot)
                        .values(
                            instrument_id=inst.id,
                            timeframe=timeframe,
                            timestamp=snap.timestamp,
                            available_at=max(snap.available_at, actual_avail),
                            structure_state=snap.structure_state,
                            last_swing_high=snap.last_swing_high,
                            last_swing_low=snap.last_swing_low,
                            protected_high=snap.protected_high,
                            protected_low=snap.protected_low,
                            premium_discount_zone=snap.premium_discount_zone or "EQUILIBRIUM",
                            range_high=snap.range_high,
                            range_low=snap.range_low,
                            range_midpoint=snap.range_midpoint,
                            range_available_at=snap.range_available_at,
                            structure_version=LIVE_UPSTREAM_STRUCT_VERSION,
                            configuration_hash=getattr(ms_cfg, "config_hash", "live_ms_v1"),
                            dataset_version=LIVE_UPSTREAM_STRUCT_VERSION,
                        )
                        .on_conflict_do_nothing(constraint="uq_structure_snapshots_identity")
                    )
                    struct_written = 1
            if timeframe == "15m":
                st_cfg = load_intraday_setups_config()
                setups, _ = scan_intraday_setups(
                    bars,
                    instrument=symbol,
                    timeframe=timeframe,
                    config=st_cfg,
                    structure_snapshots=ms_res.snapshots if ms_res else None,
                    structure_events=ms_res.events if ms_res else None,
                    dataset_version=LIVE_UPSTREAM_SETUP_VERSION,
                )
                for s in setups:
                    if s.formation_timestamp == candle_timestamp or s.confirmed_at == bars[-1].candle_close_time:
                        db.execute(
                            pg_insert(DetectedSetup)
                            .values(
                                instrument_id=inst.id,
                                timeframe=timeframe,
                                setup_name=s.setup_name,
                                direction=s.direction,
                                formation_timestamp=s.formation_timestamp,
                                confirmed_at=s.confirmed_at,
                                available_at=max(s.available_at, actual_avail),
                                setup_version=LIVE_UPSTREAM_SETUP_VERSION,
                                dataset_version=LIVE_UPSTREAM_SETUP_VERSION,
                                data_quality="VALID",
                            )
                            .on_conflict_do_nothing()
                        )
                        setups_written += 1
    except Exception:
        pass

    # 4. Phase 7: Chart Patterns (15m, 1h)
    cp_written = 0
    if timeframe in ("15m", "1h") and ms_res is not None:
        try:
            with db.begin_nested():
                cp_cfg = load_chart_patterns_config()
                cps, _ = scan_chart_patterns(
                    bars=bars,
                    swings=ms_res.swings,
                    instrument=symbol,
                    timeframe=timeframe,
                    config=cp_cfg,
                )
                for cp in cps:
                    if cp.confirmed_at == bars[-1].candle_close_time:
                        db.execute(
                            pg_insert(DetectedChartPattern)
                            .values(
                                pattern_uid=f"live_cp_{cp.pattern_type}_{timeframe}_{cp.formation_end.isoformat()}",
                                instrument_id=inst.id,
                                timeframe=timeframe,
                                pattern_type=cp.pattern_type,
                                breakout_direction=cp.breakout_direction,
                                formation_start=cp.formation_start,
                                formation_end=cp.formation_end,
                                confirmed_at=cp.confirmed_at,
                                available_at=max(cp.confirmed_at or actual_avail, actual_avail),
                                pattern_version=LIVE_UPSTREAM_CP_VERSION,
                                dataset_version=LIVE_UPSTREAM_CP_VERSION,
                                geometry_score=float(cp.geometry_score or 0.0),
                                invalidation_level=cp.invalidation_level,
                            )
                            .on_conflict_do_nothing()
                        )
                        cp_written += 1
        except Exception:
            pass

    # 5. Phase 9: Volatility & Market Context (5m NIFTY + INDIAVIX)
    vol_written = 0
    if timeframe == "5m" and symbol == "NSE:NIFTY50-INDEX":
        try:
            with db.begin_nested():
                vix_inst = _resolve_instrument(db, "NSE:INDIAVIX-INDEX")
                if vix_inst is not None:
                    vix_bars, _ = _load_recent_bars(db, instrument_id=vix_inst.id, timeframe="5m", as_of_ts=candle_timestamp, limit=250)
                    vol_cfg = load_volatility_config()
                    snaps, _ = compute_volatility_series(
                        nifty_bars=bars,
                        vix_bars=vix_bars,
                        timeframe="5m",
                        config=vol_cfg,
                        dataset_version=LIVE_UPSTREAM_VOL_VERSION,
                    )
                    if snaps:
                        last_s = snaps[-1]

                        def _sval(key: str, default: Any = None) -> Any:
                            if isinstance(last_s, dict):
                                val = last_s.get(key, default)
                            else:
                                val = getattr(last_s, key, default)
                            return default if val is None else val

                        vol_regime = str(_sval("volatility_regime", "NORMAL_VOLATILITY"))
                        vix_trend = str(_sval("vix_trend", "UNAVAILABLE"))
                        vix_val = _sval("vix_value")
                        rv_val = _sval("realized_volatility")
                        db.execute(
                            pg_insert(VolatilitySnapshot)
                            .values(
                                underlying="NIFTY",
                                timeframe="5m",
                                timestamp=candle_timestamp,
                                available_at=actual_avail,
                                vix_value=vix_val,
                                vix_pct_change=_sval("vix_pct_change"),
                                vix_trend=vix_trend,
                                vix_percentile=_sval("vix_percentile"),
                                realized_volatility=rv_val,
                                rv_percentile=_sval("rv_percentile"),
                                atr_pct=_sval("atr_pct"),
                                atm_iv=_sval("atm_iv"),
                                iv_percentile=_sval("iv_percentile"),
                                iv_rank=_sval("iv_rank"),
                                iv_rv_ratio=_sval("iv_rv_ratio"),
                                iv_rv_classification=str(_sval("iv_rv_classification", "UNAVAILABLE")),
                                expected_move_points=_sval("expected_move_points"),
                                volatility_regime=vol_regime,
                                data_quality_status=str(_sval("data_quality_status", "VALID")),
                                vix_json=dict(_sval("vix_json", {})),
                                rv_json=dict(_sval("rv_json", {})),
                                iv_json=dict(_sval("iv_json", {})),
                                regime_json=dict(_sval("regime_json", {})),
                                feature_version=LIVE_UPSTREAM_FEATURE_VERSION,
                                options_version="LIVE_UNAVAILABLE",
                                configuration_version=LIVE_UPSTREAM_VOL_VERSION,
                                dataset_version=LIVE_UPSTREAM_VOL_VERSION,
                            )
                            .on_conflict_do_nothing(constraint="uq_vol_snap_id")
                        )
                        db.execute(
                            pg_insert(MarketContextSnapshot)
                            .values(
                                underlying="NIFTY",
                                timeframe="5m",
                                as_of=actual_avail,
                                volatility_regime=vol_regime,
                                vix_value=vix_val,
                                vix_trend=vix_trend,
                                realized_volatility=rv_val,
                                news_sentiment="UNAVAILABLE",
                                event_risk="UNKNOWN",
                                data_quality="VALID",
                                freshness_metadata_json={
                                    "source": "FYERS_LIVE_V3",
                                    "candle_timestamp": candle_timestamp.isoformat(),
                                },
                                evidence_json={},
                                unavailable_features_json=["news_sentiment", "options_iv"],
                                configuration_version=LIVE_UPSTREAM_VOL_VERSION,
                                dataset_version=LIVE_UPSTREAM_VOL_VERSION,
                                execution_authorized=False,
                            )
                            .on_conflict_do_nothing(constraint="uq_mcs_id")
                        )
                        vol_written = 1
        except Exception:
            pass

    db.commit()
    return {
        "status": "COMPLETED",
        "symbol": symbol,
        "timeframe": timeframe,
        "timestamp": candle_timestamp.isoformat(),
        "available_at": actual_avail.isoformat(),
        "features_written": features_written,
        "patterns_written": patterns_written,
        "structure_written": struct_written,
        "setups_written": setups_written,
        "chart_patterns_written": cp_written,
        "volatility_written": vol_written,
    }
