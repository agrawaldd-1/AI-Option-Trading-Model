import hashlib
from bisect import bisect_right
from collections import Counter
from datetime import datetime, time, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.market_data.services.trading_calendar import is_nse_trading_day
from app.models.chart_patterns import ChartPatternLifecycleEvent, DetectedChartPattern
from app.models.features import MarketFeature
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import StructureStateSnapshot
from app.models.options_analysis import OptionChainAnalysis
from app.models.patterns import DetectedPattern
from app.models.phase9_intelligence import MarketContextSnapshot, VolatilitySnapshot
from app.models.setups import DetectedSetup
from app.services.ml.configuration import ForecastHorizonConfig, MLConfig
from app.services.ml.feature_registry import build_feature_registry
from app.services.ml.features.derivatives import extract_derivatives_features
from app.services.ml.features.patterns import extract_pattern_features
from app.services.ml.features.price import extract_price_features
from app.services.ml.features.breadth import precompute_universe_breadth_matrix
from app.services.ml.features.directional import extract_directional_price_features
from app.services.ml.features.sector import precompute_sector_participation_matrix
from app.services.ml.features.session import extract_session_features
from app.services.ml.features.setups import extract_setup_features
from app.services.ml.features.structure import extract_structure_features
from app.services.ml.features.technical import extract_technical_features
from app.services.ml.features.volatility import extract_volatility_features
from app.services.ml.labels.direction import classify_movement_label
from app.services.ml.labels.excursions import compute_excursions
from app.services.ml.labels.forward_returns import compute_forward_return
from app.services.patterns.geometry import IST, CandleBar
from app.services.patterns.validation import is_valid_candle_bar
from app.services.strategies.data_quality_filters import _trading_days_between


def build_regular_5m_close_matrix(
    rows: list[tuple[str, datetime, Any, str | None]],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Deterministically filter regular-session 5m candles, reject conflicting duplicates,
    and pivot closes indexed by candle_close_time (timestamp + 5m).
    """
    excluded_non_regular = 0
    duplicate_resolved = 0
    source_versions: Counter[str] = Counter()
    seen: dict[tuple[str, datetime], tuple[float, str]] = {}

    sorted_rows = sorted(rows, key=lambda r: (str(r[0]), r[1], str(r[3] or "")))
    for sym, ts, close_val, src_ver in sorted_rows:
        ts_ist = ts.astimezone(IST)
        if not is_nse_trading_day(ts_ist.date()) or not (time(9, 15) <= ts_ist.time() <= time(15, 25)):
            excluded_non_regular += 1
            continue
        c_float = float(close_val)
        src_str = str(src_ver or "unknown")
        key = (str(sym), ts)
        if key in seen:
            prev_c, prev_src = seen[key]
            if abs(prev_c - c_float) > 1e-6:
                raise ValueError(
                    f"Conflicting duplicate 5m candle for {sym} at {ts.isoformat()}: "
                    f"{prev_src}={prev_c} vs {src_str}={c_float}"
                )
            duplicate_resolved += 1
            continue
        seen[key] = (c_float, src_str)
        source_versions[src_str] += 1

    if not seen:
        return pd.DataFrame(), {
            "source_versions": {},
            "content_hash": None,
            "excluded_non_regular_candles": excluded_non_regular,
            "duplicate_resolved_count": duplicate_resolved,
            "min_timestamp": None,
            "max_timestamp": None,
        }

    h = hashlib.sha256()
    records = []
    min_ts: datetime | None = None
    max_ts: datetime | None = None
    for (sym, ts), (c_float, src_str) in sorted(seen.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        close_time = ts + timedelta(minutes=5)
        records.append((close_time, sym, c_float))
        h.update(f"{sym}|{ts.isoformat()}|{c_float:.6f}|{src_str};".encode("utf-8"))
        if min_ts is None or ts < min_ts:
            min_ts = ts
        if max_ts is None or ts > max_ts:
            max_ts = ts

    raw_df = pd.DataFrame(records, columns=["close_time", "symbol", "close"])
    mat = raw_df.pivot(index="close_time", columns="symbol", values="close").sort_index()
    mat.index = pd.to_datetime(mat.index, utc=True)
    return mat, {
        "source_versions": dict(source_versions),
        "content_hash": h.hexdigest()[:24],
        "excluded_non_regular_candles": excluded_non_regular,
        "duplicate_resolved_count": duplicate_resolved,
        "min_timestamp": min_ts.isoformat() if min_ts else None,
        "max_timestamp": max_ts.isoformat() if max_ts else None,
    }


def assemble_point_in_time_dataset(
    *,
    db: Session,
    config: MLConfig,
    research_profile: str,
    horizon: ForecastHorizonConfig,
    target_timestamps: set[datetime] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Assemble a strictly causal point-in-time ML dataset from PostgreSQL for NIFTY 5M bars.
    Returns (accepted_dataframe, metadata_summary).
    """
    inst = db.execute(select(Instrument).where(Instrument.symbol == "NSE:NIFTY50-INDEX").limit(1)).scalar_one_or_none()
    if inst is None:
        raise ValueError("NSE:NIFTY50-INDEX instrument not found in PostgreSQL.")

    prof = config.research_profiles[research_profile]
    include_deriv = prof.require_derivatives
    include_dir = prof.require_directional_enrichment
    reg = build_feature_registry(
        include_derivatives=include_deriv,
        include_directional=include_dir,
        schema_version=config.feature_schema_version,
    )
    required_cols = [f.feature_name for f in reg if f.required]
    optional_cols = [f.feature_name for f in reg if not f.required]
    breadth_cols = [f.feature_name for f in reg if f.source_module == "ml.features.breadth"]
    sector_cols = [f.feature_name for f in reg if f.source_module == "ml.features.sector"]

    # 1. Load valid NIFTY 5M bars
    c_rows = list(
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
                MarketCandle.instrument_id == inst.id,
                MarketCandle.timeframe == "5m",
                MarketCandle.quality_status == "VALID",
            )
            .order_by(MarketCandle.timestamp.asc())
        ).all()
    )
    bars: list[CandleBar] = []
    for r in c_rows:
        b = CandleBar(
            timestamp=r[0],
            candle_close_time=r[0] + timedelta(minutes=5),
            open=float(r[1]),
            high=float(r[2]),
            low=float(r[3]),
            close=float(r[4]),
            volume=int(r[5]),
            quality_status=r[6],
            source_version=r[7],
        )
        if is_valid_candle_bar(b, "5m"):
            bars.append(b)

    # 2. Load MarketFeatures (including BOTH regular and session-end 1H records)
    def _load_feats(tf: str):
        rows = list(
            db.execute(
                select(
                    MarketFeature.available_at,
                    MarketFeature.quality_status,
                    MarketFeature.source_dataset_version,
                    MarketFeature.features_json,
                )
                .where(
                    MarketFeature.instrument_id == inst.id,
                    MarketFeature.timeframe == tf,
                    MarketFeature.feature_version == config.upstream_versions.features,
                )
                .order_by(MarketFeature.available_at.asc())
            ).all()
        )
        av = [r[0] for r in rows]
        objs = [{"_available_at": r[0], "_quality_status": r[1], "_src": r[2], **(r[3] or {})} for r in rows]
        src_counts = Counter(str(r[2]) for r in rows)
        return av, objs, dict(src_counts)

    av_1d, f_1d_list, src_1d = _load_feats("1d")
    av_1h, f_1h_list, src_1h = _load_feats("1h")
    av_15m, f_15m_list, src_15m = _load_feats("15m")
    av_5m, f_5m_list, src_5m = _load_feats("5m")

    # 3. Load StructureStateSnapshots
    def _load_struct(tf: str):
        rows = list(
            db.execute(
                select(
                    StructureStateSnapshot.available_at,
                    StructureStateSnapshot.structure_state,
                    StructureStateSnapshot.last_swing_high,
                    StructureStateSnapshot.last_swing_low,
                    StructureStateSnapshot.premium_discount_zone,
                    StructureStateSnapshot.dataset_version,
                )
                .where(
                    StructureStateSnapshot.instrument_id == inst.id,
                    StructureStateSnapshot.timeframe == tf,
                    StructureStateSnapshot.structure_version == config.upstream_versions.market_structure,
                )
                .order_by(StructureStateSnapshot.available_at.asc())
            ).all()
        )
        av = [r[0] for r in rows]
        objs = [
            {
                "available_at": r[0],
                "structure_state": r[1],
                "last_swing_high": r[2],
                "last_swing_low": r[3],
                "premium_discount_zone": r[4],
                "dataset_version": r[5],
            }
            for r in rows
        ]
        ds = rows[-1][5] if rows else None
        return av, objs, ds

    sav_5m, s_5m_list, sds_5m = _load_struct("5m")
    sav_15m, s_15m_list, sds_15m = _load_struct("15m")
    sav_1h, s_1h_list, sds_1h = _load_struct("1h")
    sav_1d, s_1d_list, sds_1d = _load_struct("1d")

    # 4. Load Candlestick patterns (5m/15m), Chart patterns (15m/1h), Setups (15m)
    cand_avail_col = func.greatest(DetectedPattern.available_at, DetectedPattern.confirmed_at)
    cand_rows = list(
        db.execute(
            select(cand_avail_col, DetectedPattern.direction, DetectedPattern.invalidated_at)
            .where(
                DetectedPattern.instrument_id == inst.id,
                DetectedPattern.timeframe.in_(["5m", "15m"]),
                DetectedPattern.pattern_version == config.upstream_versions.candlestick_patterns,
                DetectedPattern.confirmed_at.is_not(None),
            )
            .order_by(cand_avail_col.asc())
        ).all()
    )
    cand_av = [r[0] for r in cand_rows]
    cand_objs = [{"confirmed_at": r[0], "direction": r[1], "expired_at": None, "invalidated_at": r[2]} for r in cand_rows]

    # Load causal RETEST_CONFIRMED lifecycle events (never read terminal retest_status)
    retest_rows = list(
        db.execute(
            select(ChartPatternLifecycleEvent.chart_pattern_id, ChartPatternLifecycleEvent.available_at)
            .where(
                (ChartPatternLifecycleEvent.event_type == "RETEST_CONFIRMED")
                | (ChartPatternLifecycleEvent.new_status == "RETEST_CONFIRMED")
            )
            .order_by(ChartPatternLifecycleEvent.available_at.asc())
        ).all()
    )
    retest_map: dict[int, datetime] = {}
    for cp_id, r_av in retest_rows:
        if cp_id not in retest_map:
            retest_map[int(cp_id)] = r_av

    cp_avail_col = func.greatest(DetectedChartPattern.available_at, DetectedChartPattern.confirmed_at)
    cp_rows = list(
        db.execute(
            select(
                DetectedChartPattern.id,
                cp_avail_col,
                DetectedChartPattern.breakout_direction,
                DetectedChartPattern.geometry_score,
                DetectedChartPattern.invalidation_level,
                DetectedChartPattern.expired_at,
                DetectedChartPattern.invalidated_at,
            )
            .where(
                DetectedChartPattern.instrument_id == inst.id,
                DetectedChartPattern.timeframe.in_(["15m", "1h"]),
                DetectedChartPattern.pattern_version == config.upstream_versions.chart_patterns,
                DetectedChartPattern.confirmed_at.is_not(None),
            )
            .order_by(cp_avail_col.asc())
        ).all()
    )
    cp_av = [r[1] for r in cp_rows]
    cp_objs = [
        {
            "id": r[0],
            "confirmed_at": r[1],
            "breakout_direction": r[2],
            "retest_confirmed_at": retest_map.get(int(r[0])),
            "geometry_score": r[3],
            "invalidation_level": r[4],
            "expired_at": r[5],
            "invalidated_at": r[6],
        }
        for r in cp_rows
    ]

    st_avail_col = func.greatest(DetectedSetup.available_at, DetectedSetup.confirmed_at)
    st_rows = list(
        db.execute(
            select(
                st_avail_col,
                DetectedSetup.setup_name,
                DetectedSetup.direction,
                DetectedSetup.expired_at,
                DetectedSetup.invalidated_at,
            )
            .where(
                DetectedSetup.instrument_id == inst.id,
                DetectedSetup.timeframe == "15m",
                DetectedSetup.setup_version == config.upstream_versions.intraday_setups,
                DetectedSetup.confirmed_at.is_not(None),
                DetectedSetup.data_quality == "VALID",
            )
            .order_by(st_avail_col.asc())
        ).all()
    )
    st_av = [r[0] for r in st_rows]
    st_objs = [{"confirmed_at": r[0], "setup_name": r[1], "direction": r[2], "expired_at": r[3], "invalidated_at": r[4]} for r in st_rows]

    # 5. Load Volatility / MarketContextSnapshots
    mcs_rows = list(
        db.execute(
            select(
                MarketContextSnapshot.as_of,
                MarketContextSnapshot.vix_value,
                MarketContextSnapshot.vix_trend,
                MarketContextSnapshot.realized_volatility,
                MarketContextSnapshot.volatility_regime,
                MarketContextSnapshot.data_quality,
                MarketContextSnapshot.dataset_version,
            )
            .where(
                MarketContextSnapshot.underlying == config.underlying,
                MarketContextSnapshot.timeframe == "5m",
                MarketContextSnapshot.configuration_version == config.upstream_versions.volatility,
            )
            .order_by(MarketContextSnapshot.as_of.asc())
        ).all()
    )
    mcs_av = [r[0] for r in mcs_rows]
    mcs_objs = [
        {
            "as_of": r[0],
            "vix_value": r[1],
            "vix_trend": r[2],
            "realized_volatility": r[3],
            "volatility_regime": r[4],
            "data_quality": r[5],
        }
        for r in mcs_rows
    ]
    mcs_ds = mcs_rows[-1][6] if mcs_rows else None

    def _load_rv(tf: str):
        rows = list(
            db.execute(
                select(VolatilitySnapshot.available_at, VolatilitySnapshot.realized_volatility, VolatilitySnapshot.vix_pct_change)
                .where(
                    VolatilitySnapshot.underlying == config.underlying,
                    VolatilitySnapshot.timeframe == tf,
                    VolatilitySnapshot.configuration_version == config.upstream_versions.volatility,
                )
                .order_by(VolatilitySnapshot.available_at.asc())
            ).all()
        )
        return [r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows]

    rv5m_av, _, vix_pct_5m_vals = _load_rv("5m")
    rv1h_av, rv1h_vals, _ = _load_rv("1h")
    rv1d_av, rv1d_vals, _ = _load_rv("1d")

    # 5b. Load causal available-stock-universe breadth, sector indices & 5m VIX (only if include_dir)
    breadth_df = pd.DataFrame()
    sector_df = pd.DataFrame()
    vix_ret_5m_s = pd.Series(dtype="float64")
    eq_meta: dict[str, Any] = {}
    sec_meta: dict[str, Any] = {}
    vix_meta: dict[str, Any] = {}
    eq_count = 0
    sec_syms: list[str] = []
    if include_dir and bars:
        nifty_closes_s = pd.Series(
            [b.close for b in bars],
            index=pd.DatetimeIndex([b.candle_close_time for b in bars]),
            dtype="float64",
        )
        eq_rows = list(
            db.execute(
                select(Instrument.symbol, MarketCandle.timestamp, MarketCandle.close, MarketCandle.source_version)
                .join(Instrument, MarketCandle.instrument_id == Instrument.id)
                .where(
                    Instrument.instrument_type == "EQUITY",
                    MarketCandle.timeframe == "5m",
                    MarketCandle.quality_status == "VALID",
                )
            ).all()
        )
        stock_closes, eq_meta = build_regular_5m_close_matrix(eq_rows)
        if not stock_closes.empty:
            eq_count = len(stock_closes.columns)
            breadth_df = precompute_universe_breadth_matrix(
                stock_closes=stock_closes,
                nifty_closes=nifty_closes_s,
                total_universe_count=eq_count,
            )

        target_sec_syms = ["NSE:NIFTY_AUTO", "NSE:NIFTY_BANK", "NSE:NIFTY_FMCG", "NSE:NIFTY_IT", "NSE:NIFTY_METAL"]
        sec_rows = list(
            db.execute(
                select(Instrument.symbol, MarketCandle.timestamp, MarketCandle.close, MarketCandle.source_version)
                .join(Instrument, MarketCandle.instrument_id == Instrument.id)
                .where(
                    Instrument.symbol.in_(target_sec_syms),
                    MarketCandle.timeframe == "5m",
                    MarketCandle.quality_status == "VALID",
                )
            ).all()
        )
        sector_closes, sec_meta = build_regular_5m_close_matrix(sec_rows)
        if not sector_closes.empty:
            sec_syms = sorted(sector_closes.columns.tolist())
            sector_df = precompute_sector_participation_matrix(
                sector_closes=sector_closes,
                nifty_closes=nifty_closes_s,
            )

        vix_rows = list(
            db.execute(
                select(Instrument.symbol, MarketCandle.timestamp, MarketCandle.close, MarketCandle.source_version)
                .join(Instrument, MarketCandle.instrument_id == Instrument.id)
                .where(
                    Instrument.symbol == "NSE:INDIAVIX",
                    MarketCandle.timeframe == "5m",
                    MarketCandle.quality_status == "VALID",
                )
            ).all()
        )
        vix_closes_df, vix_meta = build_regular_5m_close_matrix(vix_rows)
        if not vix_closes_df.empty and "NSE:INDIAVIX" in vix_closes_df.columns:
            vs = vix_closes_df["NSE:INDIAVIX"].astype("float64")
            v_idx_s = pd.Series(vs.index, index=vs.index)
            v_same_1 = (v_idx_s - v_idx_s.shift(1)).dt.total_seconds() == 300
            vix_ret_5m_s = vs.pct_change(1, fill_method=None).where(v_same_1, float("nan"))

    # 6. Load lagged EOD derivatives (only if include_deriv)
    oca_av: list[datetime] = []
    oca_objs: list[dict[str, Any]] = []
    oca_ds: str | None = None
    if include_deriv:
        oca_rows = list(
            db.execute(
                select(
                    OptionChainAnalysis.id,
                    OptionChainAnalysis.available_at,
                    OptionChainAnalysis.trading_date,
                    OptionChainAnalysis.expiry,
                    OptionChainAnalysis.pcr_oi,
                    OptionChainAnalysis.pcr_volume,
                    OptionChainAnalysis.pcr_oi_change,
                    OptionChainAnalysis.atm_iv,
                    OptionChainAnalysis.expected_move_points,
                    OptionChainAnalysis.max_pain_strike,
                    OptionChainAnalysis.dataset_version,
                )
                .where(
                    OptionChainAnalysis.underlying == config.underlying,
                    OptionChainAnalysis.configuration_version == config.upstream_versions.options_analysis,
                )
                .order_by(OptionChainAnalysis.available_at.asc(), OptionChainAnalysis.expiry.asc())
            ).all()
        )
        oca_av = [r[1] for r in oca_rows]
        oca_objs = [
            {
                "id": r[0],
                "available_at": r[1],
                "trading_date": r[2],
                "expiry": r[3],
                "pcr_oi": r[4],
                "pcr_volume": r[5],
                "pcr_oi_change": r[6],
                "atm_iv": r[7],
                "expected_move_points": r[8],
                "max_pain_strike": r[9],
            }
            for r in oca_rows
        ]
        oca_ds = oca_rows[-1][10] if oca_rows else None

    # 7. Assemble samples chronologically
    records: list[dict[str, Any]] = []
    rej_counts: Counter[str] = Counter()
    cur_sess_date = None
    sess_open = 0.0
    sess_high = 0.0
    sess_low = 0.0
    prev_day_close: float | None = None

    mvp = config.missing_value_policy
    h_hash = hashlib.sha256()

    for idx, bar in enumerate(bars):
        as_of = bar.candle_close_time
        d_ist = bar.timestamp.astimezone(IST).date()
        if d_ist != cur_sess_date:
            if idx > 0:
                prev_day_close = bars[idx - 1].close
            cur_sess_date = d_ist
            sess_open = bar.open
            sess_high = bar.high
            sess_low = bar.low
        else:
            sess_high = max(sess_high, bar.high)
            sess_low = min(sess_low, bar.low)

        gap_pct = ((sess_open - prev_day_close) / prev_day_close) if (prev_day_close and prev_day_close > 0) else 0.0

        if target_timestamps is not None and bar.timestamp not in target_timestamps:
            continue

        # Target label (future-only when assembling training/eval datasets; skipped in inference-only mode)
        if target_timestamps is None:
            fwd_ret, lbl_rej = compute_forward_return(bars, idx, horizon.bars)
            if lbl_rej is not None or fwd_ret is None:
                rej_counts[lbl_rej or "INVALID_LABEL"] += 1
                continue
        else:
            fwd_ret = 0.0

        # Point-in-time feature lookups (strictly <= as_of)
        i_5m = bisect_right(av_5m, as_of) - 1
        i_15m = bisect_right(av_15m, as_of) - 1
        i_1h = bisect_right(av_1h, as_of) - 1
        i_1d = bisect_right(av_1d, as_of) - 1
        if i_5m < 0 or i_15m < 0 or i_1h < 0 or i_1d < 0:
            rej_counts["MISSING_MANDATORY_FEATURE_HISTORY"] += 1
            continue

        f_5m = f_5m_list[i_5m]
        f_15m = f_15m_list[i_15m]
        f_1h = f_1h_list[i_1h]
        f_1d = f_1d_list[i_1d]

        if (
            f_5m["_quality_status"] == "INVALID"
            or f_15m["_quality_status"] == "INVALID"
            or f_1h["_quality_status"] == "INVALID"
            or f_1d["_quality_status"] == "INVALID"
        ):
            rej_counts["INVALID_UPSTREAM_FEATURE"] += 1
            continue

        if (as_of - f_5m["_available_at"]) > timedelta(minutes=mvp.max_5m_feature_age_minutes):
            rej_counts["STALE_5M_FEATURE"] += 1
            continue
        if (as_of - f_15m["_available_at"]) > timedelta(minutes=mvp.max_15m_feature_age_minutes):
            rej_counts["STALE_15M_FEATURE"] += 1
            continue

        f1h_ist = f_1h["_available_at"].astimezone(IST)
        as_of_ist = as_of.astimezone(IST)
        if f1h_ist.date() == d_ist:
            if (as_of - f_1h["_available_at"]) > timedelta(minutes=mvp.max_1h_feature_age_minutes):
                rej_counts["STALE_1H_FEATURE"] += 1
                continue
        else:
            td_diff_1h = _trading_days_between(f1h_ist.date(), d_ist)
            if td_diff_1h > 1 or (td_diff_1h == 1 and as_of_ist.time() >= time(10, 20)):
                rej_counts["STALE_1H_FEATURE"] += 1
                continue

        if _trading_days_between(f_1d["_available_at"].astimezone(IST).date(), d_ist) > mvp.max_daily_feature_age_trading_days:
            rej_counts["STALE_1D_FEATURE"] += 1
            continue

        # Derivatives lookup for Model B
        deriv_ctx: dict[str, Any] | None = None
        if include_deriv:
            end_o = bisect_right(oca_av, as_of)
            if end_o <= 0:
                rej_counts["MISSING_EOD_DERIVATIVES"] += 1
                continue
            lat_av = oca_av[end_o - 1]
            j = end_o - 1
            cands_o = []
            while j >= 0 and oca_av[j] == lat_av:
                if oca_objs[j]["expiry"] >= d_ist:
                    cands_o.append(oca_objs[j])
                j -= 1
            if not cands_o:
                rej_counts["EXPIRED_EOD_DERIVATIVES"] += 1
                continue
            deriv_ctx = min(cands_o, key=lambda c: (c["expiry"], c["id"]))
            if _trading_days_between(deriv_ctx["trading_date"], d_ist) > mvp.max_eod_derivatives_lag_trading_sessions:
                rej_counts["STALE_EOD_DERIVATIVES"] += 1
                continue
            if deriv_ctx["pcr_oi"] is None or deriv_ctx["atm_iv"] is None:
                rej_counts["INCOMPLETE_EOD_DERIVATIVES"] += 1
                continue

        # Volatility / MarketContext
        i_mcs = bisect_right(mcs_av, as_of) - 1
        m_ctx = mcs_objs[i_mcs] if i_mcs >= 0 else None
        i_r5m = bisect_right(rv5m_av, as_of) - 1
        vix_pct_5m = vix_pct_5m_vals[i_r5m] if i_r5m >= 0 else None
        i_r1h = bisect_right(rv1h_av, as_of) - 1
        i_r1d = bisect_right(rv1d_av, as_of) - 1
        rv_1h = rv1h_vals[i_r1h] if i_r1h >= 0 else None
        rv_1d = rv1d_vals[i_r1d] if i_r1d >= 0 else None

        # Structure
        is_5m = bisect_right(sav_5m, as_of) - 1
        is_15m = bisect_right(sav_15m, as_of) - 1
        is_1h = bisect_right(sav_1h, as_of) - 1
        is_1d = bisect_right(sav_1d, as_of) - 1

        # Patterns & setups windows
        c_end = bisect_right(cand_av, as_of)
        c_start = bisect_right(cand_av, as_of - timedelta(minutes=30))
        cands_win = [p for p in cand_objs[c_start:c_end] if (p["expired_at"] is None or p["expired_at"] > as_of) and (p["invalidated_at"] is None or p["invalidated_at"] > as_of)]

        cp_end = bisect_right(cp_av, as_of)
        cp_start = bisect_right(cp_av, as_of - timedelta(hours=4))
        cp_win = [p for p in cp_objs[cp_start:cp_end] if (p["expired_at"] is None or p["expired_at"] > as_of) and (p["invalidated_at"] is None or p["invalidated_at"] > as_of)]

        st_end = bisect_right(st_av, as_of)
        st_start = bisect_right(st_av, as_of - timedelta(hours=2))
        st_win = [s for s in st_objs[st_start:st_end] if (s["expired_at"] is None or s["expired_at"] > as_of) and (s["invalidated_at"] is None or s["invalidated_at"] > as_of)]

        feat_dict: dict[str, Any] = {}
        price_feats = extract_price_features(bars, idx, sess_open, sess_high, sess_low, gap_pct)
        tech_feats = extract_technical_features(f_5m, f_15m, f_1h, f_1d, bar.close)
        feat_dict.update(price_feats)
        feat_dict.update(tech_feats)
        feat_dict.update(extract_pattern_features(cands_win, cp_win, as_of, bar.close))
        feat_dict.update(
            extract_structure_features(
                s_5m_list[is_5m] if is_5m >= 0 else None,
                s_15m_list[is_15m]["structure_state"] if is_15m >= 0 else None,
                s_1h_list[is_1h]["structure_state"] if is_1h >= 0 else None,
                s_1d_list[is_1d]["structure_state"] if is_1d >= 0 else None,
                f_5m,
                bar.close,
            )
        )
        feat_dict.update(extract_setup_features(st_win))
        feat_dict.update(extract_volatility_features(f_5m, m_ctx, vix_pct_5m, rv_1h, rv_1d, bar.close))
        feat_dict.update(extract_session_features(bar, f_5m))
        dir_avail_times: list[datetime] = []
        if include_dir:
            vix_ret_5m_val: float | None = None
            if as_of in vix_ret_5m_s.index:
                vr = vix_ret_5m_s.loc[as_of]
                if pd.notna(vr):
                    vix_ret_5m_val = float(vr)
                    dir_avail_times.append(as_of)
            feat_dict.update(
                extract_directional_price_features(
                    bars=bars,
                    idx=idx,
                    f_5m=f_5m,
                    tech_feats=tech_feats,
                    price_feats=price_feats,
                    vix_pct_change_5m=vix_ret_5m_val,
                )
            )
            if as_of in breadth_df.index:
                dir_avail_times.append(as_of)
                b_row = breadth_df.loc[as_of]
                for c in breadth_cols:
                    v = b_row.get(c) if c in b_row.index else None
                    feat_dict[c] = float(v) if v is not None and pd.notna(v) else None
            else:
                for c in breadth_cols:
                    feat_dict[c] = None
            if as_of in sector_df.index:
                dir_avail_times.append(as_of)
                s_row = sector_df.loc[as_of]
                for c in sector_cols:
                    v = s_row.get(c) if c in s_row.index else None
                    feat_dict[c] = float(v) if v is not None and pd.notna(v) else None
            else:
                for c in sector_cols:
                    feat_dict[c] = None
        if include_deriv:
            feat_dict.update(extract_derivatives_features(deriv_ctx, as_of, bar.close))

        # Check mandatory feature completeness
        missing_req = [c for c in required_cols if feat_dict.get(c) is None]
        if missing_req:
            rej_counts[f"MISSING_REQ:{missing_req[0]}"] += 1
            continue

        max_src_av = max(
            f_5m["_available_at"],
            f_15m["_available_at"],
            f_1h["_available_at"],
            f_1d["_available_at"],
            deriv_ctx["available_at"] if deriv_ctx else as_of,
            *dir_avail_times,
        )
        if target_timestamps is None:
            mfe, mae, fut_rng = compute_excursions(bars, idx, horizon.bars)
            lbl = classify_movement_label(fwd_ret, horizon.neutral_threshold_pct)
            fut_bar = bars[idx + horizon.bars]
            label_fields = {
                "label_start_time": bar.candle_close_time,
                "label_end_time": fut_bar.candle_close_time,
                "forward_return": round(fwd_ret, 6),
                "movement_label": lbl,
                "mfe": mfe,
                "mae": mae,
                "future_range_pct": fut_rng,
            }
        else:
            lbl = "UNAVAILABLE"
            label_fields = {}

        row = {
            "decision_timestamp": bar.timestamp,
            "available_at": as_of,
            "max_source_available_at": max_src_av,
            "session_date_ist": d_ist.isoformat(),
            "spot_close": bar.close,
            **feat_dict,
            **label_fields,
        }
        records.append(row)
        feat_vals_sig = ",".join(f"{k}={feat_dict[k]}" for k in sorted(feat_dict.keys()))
        h_hash.update(f"{bar.timestamp.isoformat()}:{lbl}:{fwd_ret:.6f}:{feat_vals_sig}|".encode("utf-8"))

    df = pd.DataFrame(records)
    source_identities = {
        "features_1d": src_1d,
        "features_1h": src_1h,
        "features_15m": src_15m,
        "features_5m": src_5m,
        "structure_5m": sds_5m,
        "structure_15m": sds_15m,
        "structure_1h": sds_1h,
        "structure_1d": sds_1d,
        "volatility_5m": mcs_ds,
        "options_eod": oca_ds if include_deriv else None,
        "directional_enrichment": {
            "enabled": include_dir,
            "equity_universe_count": eq_count if include_dir else 0,
            "equity_provenance": eq_meta if include_dir else None,
            "sector_indices": sec_syms if include_dir else [],
            "sector_provenance": sec_meta if include_dir else None,
            "vix_5m_provenance": vix_meta if include_dir else None,
            "availability_assumption": "Completed regular-session 5m candles available at candle_close_time <= t",
            "breadth_definition": "available-stock-universe breadth (not historical NIFTY 50 constituent breadth)" if include_dir else None,
            "corporate_action_provenance": "Source Upstox Parquet files ingested as-is without independent corporate-action adjustment verification" if include_dir else None,
            "universe_selection_limitations": "Static 57-stock retrospective equity universe (no effective-dated constituent membership; JIOFIN starts later; survivorship bias acknowledged)" if include_dir else None,
        },
        "eod_availability_assumption": "18:00 IST assumed (not independently verified historical exchange publication timestamps)",
    }
    h_hash.update(f"config={config.config_hash}:sources={source_identities}".encode("utf-8"))
    meta = {
        "total_source_rows": len(bars),
        "accepted_rows": len(df),
        "rejected_rows": len(bars) - len(df),
        "rejection_reasons": dict(rej_counts.most_common(25)),
        "feature_count": len(required_cols) + len(optional_cols),
        "required_cols": required_cols,
        "optional_cols": optional_cols,
        "content_hash": h_hash.hexdigest()[:24],
        "source_dataset_identities": source_identities,
    }
    return df, meta
