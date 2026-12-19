from bisect import bisect_right
from datetime import datetime
from typing import Any, Callable, Sequence

import app.services.chart_patterns.advanced  # noqa: F401
import app.services.chart_patterns.continuation  # noqa: F401
import app.services.chart_patterns.reversals  # noqa: F401
from app.services.chart_patterns.base import ChartLifecycleEventRecord, ChartPatternResult
from app.services.chart_patterns.candidate_manager import CandidateManager, build_pattern_uid
from app.services.chart_patterns.configuration import ChartPatternsConfig
from app.services.chart_patterns.context import evaluate_chart_context
from app.services.chart_patterns.lifecycle import update_chart_pattern_lifecycle
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.validation import valid_atr, validate_chart_inputs
from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import CandleBar
from app.services.patterns.validation import is_valid_candle_bar

FeatureFn = Callable[[datetime], dict[str, Any] | None]


def scan_chart_patterns(
    bars: Sequence[CandleBar],
    swings: Sequence[SwingPointRecord],
    instrument: str,
    timeframe: str,
    config: ChartPatternsConfig,
    feature_lookup: FeatureFn | None = None,
    htf_lookup: FeatureFn | None = None,
    vix_lookup: FeatureFn | None = None,
    structure_state_lookup: Callable[[datetime], str] | None = None,
    patterns_lookup: Callable[[datetime], list[Any]] | None = None,
    dataset_version: str = "v1",
) -> tuple[list[ChartPatternResult], list[ChartLifecycleEventRecord]]:
    """
    Chronological, strictly causal Chart Pattern Recognition Engine across all 18 detectors.
    Swings are exposed ONLY when swing.available_at <= bar.candle_close_time.
    """
    if not bars:
        return [], []
    validate_chart_inputs(bars, timeframe)
    if timeframe not in config.supported_timeframes:
        raise ValueError(f"Timeframe {timeframe} not enabled in chart_patterns config.")

    cfg_hash = config.config_hash
    enabled_rules = [
        (ptype, rcfg, rcfg.model_dump(), CHART_PATTERN_REGISTRY.get_definition(ptype), CHART_PATTERN_REGISTRY.get_detector(ptype))
        for ptype, rcfg in config.patterns.items()
        if rcfg.enabled and timeframe in rcfg.supported_timeframes
    ]

    sorted_swings = sorted(swings, key=lambda s: s.available_at)
    swing_avail = [s.available_at for s in sorted_swings]
    prev_avail_count = 0

    mgr = CandidateManager()
    all_patterns: list[ChartPatternResult] = []
    all_events: list[ChartLifecycleEventRecord] = []

    for i, bar in enumerate(bars):
        if not is_valid_candle_bar(bar, timeframe):
            continue

        feats = feature_lookup(bar.candle_close_time) if feature_lookup is not None else None
        atr = valid_atr(feats.get("atr_14") if feats else None)

        # 1. Update active candidates on completed candle i
        still_active: list[ChartPatternResult] = []
        for pat in mgr.active:
            rcfg = config.patterns[pat.pattern_type]
            ev = update_chart_pattern_lifecycle(
                pat, bar, i, atr, rcfg.breakout_buffer_atr, config.session_boundary_policy
            )
            if ev is not None:
                all_events.append(ev)
            if pat.status in ("PENDING_CONFIRMATION", "CONFIRMED") and (i - pat.detected_bar_index) <= pat.retest_window + pat.confirmation_window:
                still_active.append(pat)
        mgr.active = still_active

        # 2. Expose newly confirmed swings up to bar.candle_close_time
        avail_end = bisect_right(swing_avail, bar.candle_close_time)
        new_swing_confirmed = avail_end > prev_avail_count
        prev_avail_count = avail_end
        avail_swings = sorted_swings[max(0, avail_end - 20) : avail_end]

        if atr is None:
            continue

        htf_f = htf_lookup(bar.candle_close_time) if htf_lookup is not None else None
        vix_f = vix_lookup(bar.candle_close_time) if vix_lookup is not None else None
        st_state = structure_state_lookup(bar.candle_close_time) if structure_state_lookup is not None else "UNCERTAIN"
        cand_pats = patterns_lookup(bar.candle_close_time) if patterns_lookup is not None else None

        det_ctx = {
            "bars": bars,
            "bar_idx": i,
            "swings": avail_swings,
            "timeframe": timeframe,
            "atr": atr,
            "session_policy": config.session_boundary_policy,
        }

        for ptype, rcfg, sparams, defn, detector in enabled_rules:
            # Bar-based flags/cup-handle can trigger on any bar; swing-based patterns run on newly confirmed swings
            if not new_swing_confirmed and ptype not in ("BULL_FLAG", "BEAR_FLAG", "CUP_AND_HANDLE", "ROUNDING_TOP", "ROUNDING_BOTTOM"):
                continue

            res = detector(det_ctx, sparams)
            if not res:
                continue

            anchors = res["anchors"]
            uid = build_pattern_uid(instrument, timeframe, ptype, anchors, cfg_hash, config.version)
            if mgr.is_duplicate(uid):
                continue

            ev_list, conf_list, vol_status = evaluate_chart_context(
                res["direction_hypothesis"], feats, htf_f, vix_f, st_state, cand_pats
            )

            pat = ChartPatternResult(
                pattern_uid=uid,
                pattern_type=ptype,
                category=defn.category,
                instrument=instrument,
                timeframe=timeframe,
                direction_hypothesis=res["direction_hypothesis"],
                status="PENDING_CONFIRMATION",
                formation_start=res["formation_start"],
                formation_end=res["formation_end"],
                detected_at=bar.candle_close_time,
                available_at=bar.candle_close_time,
                reference_boundary=res.get("reference_boundary"),
                invalidation_level=res.get("invalidation_level"),
                pattern_height=res.get("pattern_height"),
                geometry_score=res.get("geometry_score"),
                confidence_probability=None,
                volume_confirmation_status=vol_status,
                anchors=anchors,
                boundaries=res.get("boundaries", []),
                evidence=[*res.get("evidence", []), *ev_list],
                conflicting_evidence=conf_list,
                pattern_version=config.version,
                feature_version=config.source_versions.features,
                structure_version=config.source_versions.market_structure,
                configuration_hash=cfg_hash,
                dataset_version=dataset_version,
                detected_bar_index=i,
                confirmation_window=rcfg.confirmation_window,
                retest_window=rcfg.retest_window,
                max_formation_age_bars=rcfg.max_formation_age_bars,
            )
            if mgr.register(pat):
                all_patterns.append(pat)
                all_events.append(
                    ChartLifecycleEventRecord(
                        pattern_uid=uid,
                        event_type="DETECTED",
                        event_timestamp=bar.timestamp,
                        available_at=bar.candle_close_time,
                        previous_status=None,
                        new_status="PENDING_CONFIRMATION",
                        trigger_close=bar.close,
                        reference_boundary=pat.reference_boundary,
                        evidence=pat.evidence,
                    )
                )

    return all_patterns, all_events
