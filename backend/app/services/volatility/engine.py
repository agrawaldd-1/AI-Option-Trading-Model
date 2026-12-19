from collections import deque
from datetime import datetime
from typing import Any, Callable, Sequence

from app.market_data.services.normalization import to_ist
from app.services.events.schemas import EventRiskLevel
from app.services.patterns.geometry import CandleBar
from app.services.volatility.configuration import VolatilityConfig
from app.services.volatility.expected_move import build_implied_volatility_context
from app.services.volatility.realized_volatility import (
    analyze_realized_volatility,
    compute_session_aware_log_returns,
)
from app.services.volatility.regime_classifier import classify_volatility_regime
from app.services.volatility.vix_analysis import analyze_vix_series


def compute_volatility_series(
    *,
    nifty_bars: Sequence[CandleBar],
    vix_bars: Sequence[CandleBar],
    timeframe: str,
    config: VolatilityConfig,
    feature_lookup: Callable[[datetime], dict[str, Any] | None] | None = None,
    iv_lookup: Callable[[datetime], tuple[list[dict[str, Any]], list[float], datetime | None, bool]] | None = None,
    event_risk_lookup: Callable[[datetime], EventRiskLevel] | None = None,
    dataset_version: str = "v1",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Chronological, strictly causal Volatility & Regime evaluation over completed NIFTY & VIX bars.
    Uses identical historical and incremental computation paths.
    """
    if not nifty_bars:
        return [], []

    nifty_rets = compute_session_aware_log_returns(nifty_bars, timeframe)
    vix_rets_raw = compute_session_aware_log_returns(vix_bars, timeframe)

    vix_idx = 0
    vix_closes_hist: deque[float] = deque(maxlen=max(config.windows.percentile_lookback + 5, 300))
    vix_opens_hist: deque[float] = deque(maxlen=16)
    vix_ret_by_ts: dict[datetime, float] = {}
    vix_avail_last: datetime | None = None
    prev_session_vix_close: float | None = None
    session_open_vix: float | None = None
    last_vix_date = None

    max_rv_w = max(config.windows.rv_windows)
    valid_nifty_rets: deque[float] = deque(maxlen=max_rv_w + 5)
    rv_history: deque[float] = deque(maxlen=config.windows.percentile_lookback + 5)
    aligned_pairs: deque[tuple[float, float]] = deque(maxlen=config.windows.correlation_window + 5)
    snapshots: list[dict[str, Any]] = []
    regime_events: list[dict[str, Any]] = []
    prev_regime: str | None = None

    for i, bar in enumerate(nifty_bars):
        as_of = bar.candle_close_time
        r_i = nifty_rets[i]
        if r_i is not None:
            valid_nifty_rets.append(r_i)

        # Advance VIX strictly up to as_of
        while vix_idx < len(vix_bars) and vix_bars[vix_idx].candle_close_time <= as_of:
            vb = vix_bars[vix_idx]
            v_date = to_ist(vb.timestamp).date()
            if last_vix_date is None or v_date != last_vix_date:
                if vix_closes_hist:
                    prev_session_vix_close = vix_closes_hist[-1]
                session_open_vix = vb.open
            last_vix_date = v_date
            vix_closes_hist.append(vb.close)
            vix_opens_hist.append(vb.open)
            vr = vix_rets_raw[vix_idx]
            if vr is not None:
                vix_ret_by_ts[vb.timestamp] = vr
            vix_avail_last = vb.candle_close_time
            vix_idx += 1

        if r_i is not None and bar.timestamp in vix_ret_by_ts:
            aligned_pairs.append((r_i, vix_ret_by_ts[bar.timestamp]))

        feats = feature_lookup(as_of) if feature_lookup is not None else None
        atr_14 = feats.get("atr_14") if feats else None
        bb_bw = feats.get("bb_bandwidth") if feats else None

        rv_res = analyze_realized_volatility(
            log_returns=list(valid_nifty_rets) if r_i is not None else [*list(valid_nifty_rets), None],
            rv_history=list(rv_history),
            close_price=bar.close,
            timeframe=timeframe,
            config=config,
            atr_14=atr_14,
            bb_bandwidth=bb_bw,
        )
        if rv_res.primary_rv is not None:
            rv_history.append(rv_res.primary_rv)

        vix_res = analyze_vix_series(
            vix_closes=list(vix_closes_hist),
            vix_opens=list(vix_opens_hist),
            vix_available_at=vix_avail_last,
            previous_session_close=prev_session_vix_close,
            nifty_returns=[],
            vix_returns=[],
            as_of_ts=as_of,
            timeframe=timeframe,
            config=config,
            session_open_vix=session_open_vix,
            aligned_return_pairs=list(aligned_pairs),
        )

        if iv_lookup is not None:
            ts_rows, iv_hist, iv_avail, is_lagged = iv_lookup(as_of)
        else:
            ts_rows, iv_hist, iv_avail, is_lagged = [], [], None, False

        iv_ctx = build_implied_volatility_context(
            term_structure_rows=ts_rows,
            comparable_iv_history=iv_hist,
            realized_vol=rv_res.primary_rv,
            as_of_ts=as_of,
            iv_available_at=iv_avail,
            is_lagged_eod=is_lagged,
            config=config,
        )

        ev_risk: EventRiskLevel = event_risk_lookup(as_of) if event_risk_lookup is not None else "UNKNOWN"
        reg_res = classify_volatility_regime(
            as_of_ts=as_of,
            vix=vix_res,
            rv=rv_res,
            iv=iv_ctx,
            event_risk=ev_risk,
            config=config,
            dataset_version=dataset_version,
        )

        snap = {
            "underlying": config.underlying,
            "timeframe": timeframe,
            "timestamp": bar.timestamp,
            "available_at": as_of,
            "vix_value": vix_res.vix_value,
            "vix_pct_change": vix_res.pct_change,
            "vix_trend": vix_res.trend_state,
            "vix_percentile": vix_res.rolling_percentile,
            "realized_volatility": rv_res.primary_rv,
            "rv_percentile": rv_res.rv_percentile,
            "atr_pct": rv_res.atr_pct,
            "atm_iv": iv_ctx.atm_iv,
            "iv_percentile": iv_ctx.iv_percentile,
            "iv_rank": iv_ctx.iv_rank,
            "iv_rv_ratio": iv_ctx.iv_rv_ratio,
            "iv_rv_classification": iv_ctx.iv_rv_classification,
            "expected_move_points": iv_ctx.expected_move_points,
            "volatility_regime": reg_res.regime,
            "data_quality_status": reg_res.data_quality_status,
            "vix_json": vix_res.model_dump(mode="json"),
            "rv_json": rv_res.model_dump(mode="json"),
            "iv_json": iv_ctx.model_dump(mode="json"),
            "regime_json": reg_res.model_dump(mode="json"),
        }
        snapshots.append(snap)

        if prev_regime is not None and reg_res.regime != prev_regime:
            regime_events.append(
                {
                    "underlying": config.underlying,
                    "timeframe": timeframe,
                    "timestamp": bar.timestamp,
                    "available_at": as_of,
                    "previous_regime": prev_regime,
                    "new_regime": reg_res.regime,
                    "supporting_evidence": reg_res.supporting_evidence,
                    "conflicting_evidence": reg_res.conflicting_evidence,
                }
            )
        prev_regime = reg_res.regime

    return snapshots, regime_events
