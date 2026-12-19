import math
from datetime import datetime, time
from typing import Any, Callable, Sequence

import app.services.intraday_setups  # noqa: F401
from app.services.intraday_setups.base import SetupDefinition, SetupDetectionResult, SetupLifecycleEventRecord
from app.services.intraday_setups.configuration import IntradaySetupsConfig
from app.services.intraday_setups.lifecycle import update_pending_setup
from app.services.intraday_setups.registry import SETUP_REGISTRY
from app.services.market_structure.base import StructureEventRecord, StructureSnapshotRecord
from app.services.patterns.geometry import IST, CandleBar
from app.services.patterns.validation import is_valid_candle_bar, validate_pattern_inputs

FeatureFn = Callable[[datetime], dict[str, Any] | None]

_NON_FEATURE_REQS = {"structure_breaks", "liquidity_sweeps", "genuine_volume", "vwap"}


def _has_required_features(defn: SetupDefinition, feats: dict[str, Any] | None) -> bool:
    for req in defn.required_data:
        if req in _NON_FEATURE_REQS:
            continue
        if not feats:
            return False
        val = feats.get(req)
        if val is None:
            return False
        if isinstance(val, (int, float)):
            if not math.isfinite(float(val)):
                return False
            if req == "atr_14" and float(val) <= 0.0:
                return False
    return True


def scan_intraday_setups(
    bars: Sequence[CandleBar],
    instrument: str,
    timeframe: str,
    config: IntradaySetupsConfig,
    feature_lookup: FeatureFn | None = None,
    htf_context_lookup: Callable[[datetime], str] | None = None,
    structure_snapshots: Sequence[StructureSnapshotRecord] | None = None,
    structure_events: Sequence[StructureEventRecord] | None = None,
    confirmed_patterns_lookup: Callable[[datetime], list[Any]] | None = None,
    dataset_version: str = "v1",
) -> tuple[list[SetupDetectionResult], list[SetupLifecycleEventRecord]]:
    """
    Chronological causal scanner for all 15 intraday setups.
    Enforces required_data, episode deduplication, and explicit session-close expiration.
    """
    if not bars:
        return [], []
    validate_pattern_inputs(bars, timeframe)
    if timeframe not in config.supported_timeframes:
        raise ValueError(f"Unsupported timeframe for intraday setups: {timeframe}")

    all_setups: list[SetupDetectionResult] = []
    pending: list[tuple[int, SetupDetectionResult]] = []
    events: list[SetupLifecycleEventRecord] = []

    cfg_hash = config.config_hash
    enabled_setups = [
        (name, rcfg, rcfg.model_dump(), SETUP_REGISTRY.get_definition(name), SETUP_REGISTRY.get_detector(name))
        for name, rcfg in config.setups.items()
        if rcfg.enabled and timeframe in rcfg.supported_timeframes
    ]

    snap_by_ts = {s.available_at: s for s in (structure_snapshots or [])}
    all_breaks = [e for e in (structure_events or []) if e.event_type in ("BOS", "CHOCH")]
    all_sweeps = [e for e in (structure_events or []) if e.event_type == "LIQUIDITY_SWEEP"]

    brk_idx = 0
    swp_idx = 0
    avail_breaks: list[StructureEventRecord] = []
    avail_sweeps: list[StructureEventRecord] = []
    break_bar_indices: dict[str, int] = {}

    current_session_date = None
    orb_active_side: str | None = None
    gap_fill_done = False
    used_retest_break_uids: set[str] = set()
    used_false_break_keys: set[tuple[str, str]] = set()

    for i, bar in enumerate(bars):
        if not is_valid_candle_bar(bar, timeframe):
            continue

        bar_date = bar.timestamp.astimezone(IST).date()
        if current_session_date != bar_date:
            current_session_date = bar_date
            orb_active_side = None
            gap_fill_done = False
            used_false_break_keys.clear()

        # 1. Update pending setups on this newly closed candle
        still_pending: list[tuple[int, SetupDetectionResult]] = []
        for det_idx, st in pending:
            ev = update_pending_setup(
                setup=st,
                bar=bar,
                bars_since_detection=i - det_idx,
                reset_at_session_close=config.setup_lifecycle.reset_at_session_close,
                ambiguous_bar_policy=config.setup_lifecycle.ambiguous_bar_policy,
            )
            if ev is not None:
                events.append(ev)
            else:
                still_pending.append((det_idx, st))
        pending = still_pending

        while brk_idx < len(all_breaks) and all_breaks[brk_idx].available_at <= bar.candle_close_time:
            b_ev = all_breaks[brk_idx]
            avail_breaks.append(b_ev)
            break_bar_indices[b_ev.uid] = i
            brk_idx += 1
        while swp_idx < len(all_sweeps) and all_sweeps[swp_idx].available_at <= bar.candle_close_time:
            avail_sweeps.append(all_sweeps[swp_idx])
            swp_idx += 1

        feats = feature_lookup(bar.candle_close_time) if feature_lookup is not None else None
        htf_ctx = htf_context_lookup(bar.candle_close_time) if htf_context_lookup is not None else "UNCERTAIN"
        snap = snap_by_ts.get(bar.candle_close_time)
        struct_state = snap.structure_state if snap else "UNCERTAIN"
        conf_pats = confirmed_patterns_lookup(bar.candle_close_time) if confirmed_patterns_lookup is not None else []

        # Reset ORB episode if price re-entered the opening range
        if feats and feats.get("orh_15") is not None and feats.get("orl_15") is not None:
            if float(feats["orl_15"]) <= bar.close <= float(feats["orh_15"]):
                orb_active_side = None

        det_ctx = {
            "bars": bars,
            "bar_idx": i,
            "bar": bar,
            "prev_bar": bars[i - 1] if i > 0 else None,
            "timeframe": timeframe,
            "features": feats,
            "structure_state": struct_state,
            "recent_breaks": avail_breaks[-15:],
            "break_bar_indices": break_bar_indices,
            "recent_sweeps": avail_sweeps[-15:],
            "confirmed_patterns": conf_pats,
            "vwap_cfg": config.vwap_setups,
            "orb_active_side": orb_active_side,
            "gap_fill_done": gap_fill_done,
            "used_retest_break_uids": used_retest_break_uids,
            "used_false_break_keys": used_false_break_keys,
        }

        for setup_name, rcfg, sparams, defn, detector in enabled_setups:
            if not _has_required_features(defn, feats):
                continue

            res = detector(det_ctx, sparams)
            if not res:
                continue

            if setup_name == "OPENING_RANGE_BREAKOUT" and res.get("episode_key"):
                orb_active_side = str(res["episode_key"])
                det_ctx["orb_active_side"] = orb_active_side
            elif setup_name == "GAP_FILL":
                gap_fill_done = True
                det_ctx["gap_fill_done"] = True
            elif setup_name == "BREAKOUT_RETEST" and res.get("episode_key"):
                used_retest_break_uids.add(str(res["episode_key"]))
            elif setup_name == "FALSE_BREAKOUT" and res.get("episode_key"):
                used_false_break_keys.add(res["episode_key"])

            status = res["status"]
            detected_at = bar.candle_close_time
            st = SetupDetectionResult(
                instrument=instrument,
                setup_name=setup_name,
                setup_version=config.version,
                timeframe=timeframe,
                direction=res["direction"],
                detected_at=detected_at,
                available_at=detected_at,
                status=status,
                reference_level=res.get("reference_level"),
                confirmation_level=res.get("confirmation_level"),
                invalidation_level=res.get("invalidation_level"),
                confirmed_at=detected_at if status == "CONFIRMED" else None,
                higher_timeframe_context=htf_ctx,
                feature_version=config.source_versions.features,
                configuration_hash=cfg_hash,
                dataset_version=dataset_version,
                confidence_probability=None,
                data_quality="VALID" if status != "UNAVAILABLE" else "UNAVAILABLE",
                evidence=res.get("evidence", []),
                unavailable_reasons=res.get("unavailable_reasons", []),
                confirmation_window=rcfg.confirmation_window,
                origin_timestamp=bar.timestamp,
            )
            all_setups.append(st)
            events.append(
                SetupLifecycleEventRecord(
                    setup_key=(setup_name, detected_at),
                    event_type="UNAVAILABLE" if status == "UNAVAILABLE" else "DETECTED",
                    event_timestamp=bar.timestamp,
                    available_at=detected_at,
                    previous_status=None,
                    new_status=status,
                    evidence=st.evidence,
                )
            )
            if status == "PENDING_CONFIRMATION":
                pending.append((i, st))

        # Explicit session-close expiration at NSE market close (15:30 IST)
        if timeframe != "1d" and config.setup_lifecycle.reset_at_session_close:
            if bar.candle_close_time.astimezone(IST).time() >= time(15, 30) and pending:
                for _, st in pending:
                    prev_s = st.status
                    st.status = "EXPIRED"
                    st.expired_at = bar.candle_close_time
                    events.append(
                        SetupLifecycleEventRecord(
                            setup_key=(st.setup_name, st.detected_at),
                            event_type="EXPIRED",
                            event_timestamp=bar.timestamp,
                            available_at=bar.candle_close_time,
                            previous_status=prev_s,
                            new_status="EXPIRED",
                            evidence=["expired_at_session_close_15_30_IST"],
                        )
                    )
                pending = []

    return all_setups, events
