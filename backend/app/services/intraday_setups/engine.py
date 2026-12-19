from datetime import datetime
from typing import Any, Callable, Sequence

import app.services.intraday_setups  # noqa: F401
from app.services.intraday_setups.base import SetupDetectionResult, SetupLifecycleEventRecord
from app.services.intraday_setups.configuration import IntradaySetupsConfig
from app.services.intraday_setups.lifecycle import update_pending_setup
from app.services.intraday_setups.registry import SETUP_REGISTRY
from app.services.market_structure.base import StructureEventRecord, StructureSnapshotRecord
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar, validate_pattern_inputs

FeatureFn = Callable[[datetime], dict[str, Any] | None]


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
    Consumes only completed candles, point-in-time Phase 4 features, Phase 5 patterns,
    and Phase 6 market structure events available at or before bar.candle_close_time.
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
        (name, rcfg, rcfg.model_dump(), SETUP_REGISTRY.get_detector(name))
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

    for i, bar in enumerate(bars):
        if not is_valid_candle_bar(bar, timeframe):
            continue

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
            avail_breaks.append(all_breaks[brk_idx])
            brk_idx += 1
        while swp_idx < len(all_sweeps) and all_sweeps[swp_idx].available_at <= bar.candle_close_time:
            avail_sweeps.append(all_sweeps[swp_idx])
            swp_idx += 1

        feats = feature_lookup(bar.candle_close_time) if feature_lookup is not None else None
        htf_ctx = htf_context_lookup(bar.candle_close_time) if htf_context_lookup is not None else "UNCERTAIN"
        snap = snap_by_ts.get(bar.candle_close_time)
        struct_state = snap.structure_state if snap else "UNCERTAIN"
        conf_pats = confirmed_patterns_lookup(bar.candle_close_time) if confirmed_patterns_lookup is not None else []

        det_ctx = {
            "bars": bars,
            "bar_idx": i,
            "bar": bar,
            "prev_bar": bars[i - 1] if i > 0 else None,
            "timeframe": timeframe,
            "features": feats,
            "structure_state": struct_state,
            "recent_breaks": avail_breaks[-10:],
            "recent_sweeps": avail_sweeps[-10:],
            "confirmed_patterns": conf_pats,
            "vwap_cfg": config.vwap_setups,
        }

        for setup_name, rcfg, sparams, detector in enabled_setups:
            res = detector(det_ctx, sparams)
            if not res:
                continue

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

    return all_setups, events
