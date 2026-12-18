from datetime import datetime
from typing import Any, Callable, Sequence

import app.services.patterns.candlestick  # noqa: F401  Ensure all 23 detectors register
from app.services.patterns.base import PatternDetectionResult
from app.services.patterns.configuration import CandlestickConfig
from app.services.patterns.confirmation import LifecycleEventRecord, update_pending_pattern
from app.services.patterns.context import evaluate_pattern_context
from app.services.patterns.geometry import CandleBar, are_consecutive_bars
from app.services.patterns.registry import PATTERN_REGISTRY
from app.services.patterns.validation import is_valid_candle_bar, validate_pattern_inputs

ContextProvider = Callable[[datetime], tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]]


def scan_candlestick_patterns(
    bars: Sequence[CandleBar],
    instrument: str,
    timeframe: str,
    config: CandlestickConfig,
    context_provider: ContextProvider | None = None,
) -> tuple[list[PatternDetectionResult], list[LifecycleEventRecord]]:
    """
    Chronological causal scanner: at bar i, only bars[0..i] are visible.
    Updates pending patterns and detects newly completed patterns.
    """
    if not bars:
        return [], []
    validate_pattern_inputs(bars, timeframe)
    if timeframe not in config.supported_timeframes:
        raise ValueError(f"Timeframe {timeframe} not enabled in config.")

    all_patterns: list[PatternDetectionResult] = []
    pending: list[tuple[int, PatternDetectionResult]] = []
    events: list[LifecycleEventRecord] = []

    rel_lookback = config.relative_body_lookback
    enabled_patterns = [
        (pat_name, pat_cfg, pat_cfg.model_dump(), PATTERN_REGISTRY.get_detector(pat_name), PATTERN_REGISTRY.get_definition(pat_name))
        for pat_name, pat_cfg in config.patterns.items()
        if pat_cfg.enabled
    ]
    cfg_hash = config.config_hash

    for i, bar in enumerate(bars):
        if not is_valid_candle_bar(bar, timeframe):
            continue

        # 1. Update any pending patterns on this newly closed candle
        still_pending: list[tuple[int, PatternDetectionResult]] = []
        for det_idx, pat in pending:
            ev = update_pending_pattern(
                pattern=pat,
                bar=bar,
                bars_since_detection=i - det_idx,
                same_candle_conflict_policy=config.same_candle_conflict_policy,
                confirmation_session_policy=config.confirmation_session_policy,
                missing_interval_policy=config.missing_interval_policy,
            )
            if ev is not None:
                events.append(ev)
            else:
                still_pending.append((det_idx, pat))
        pending = still_pending

        # 2. Check all enabled pattern detectors on trailing window ending at bar i
        for pat_name, pat_cfg, pat_params, detector, defn in enabled_patterns:
            req_n = pat_cfg.required_candles
            if i + 1 < req_n:
                continue

            window = bars[i - req_n + 1 : i + 1]
            if any(not is_valid_candle_bar(b, timeframe) for b in window):
                continue
            if not are_consecutive_bars(window, timeframe, config.session_boundary_policy):
                continue

            trailing_start = max(0, (i - req_n + 1) - rel_lookback)
            trailing = [b for b in bars[trailing_start : i - req_n + 1] if is_valid_candle_bar(b, timeframe)]

            det_ctx = {
                "bars": window,
                "trailing": trailing,
                "timeframe": timeframe,
                "gap_policy": config.gap_policy,
                "prior_trend_lookback": config.prior_trend_lookback,
            }
            res = detector(det_ctx, pat_params)
            if not res or not res[0]:
                continue

            _, geom_score, geom_evidence = res
            pat_high = max(b.high for b in window)
            pat_low = min(b.low for b in window)

            if pat_cfg.direction == "BULLISH":
                conf_lvl, inv_lvl = pat_high, pat_low
            elif pat_cfg.direction == "BEARISH":
                conf_lvl, inv_lvl = pat_low, pat_high
            else:
                conf_lvl, inv_lvl = pat_high, pat_low

            ctx_status = "UNAVAILABLE"
            ctx_evidence: list[str] = []
            if context_provider is not None:
                base_f, h1_f, d1_f, vix_f = context_provider(bar.candle_close_time)
                ctx_status, ctx_evidence = evaluate_pattern_context(
                    direction=pat_cfg.direction,
                    pattern_high=pat_high,
                    pattern_low=pat_low,
                    base_features=base_f,
                    htf_1h_features=h1_f,
                    htf_1d_features=d1_f,
                    vix_features=vix_f,
                    thresholds=config.context_thresholds,
                    timeframe=timeframe,
                    as_of_ts=bar.candle_close_time,
                )

            det = PatternDetectionResult(
                instrument=instrument,
                pattern_name=pat_name,
                pattern_version=config.version,
                feature_version=config.feature_version,
                timeframe=timeframe,
                direction=pat_cfg.direction,
                pattern_start_timestamp=window[0].timestamp,
                pattern_end_timestamp=window[-1].timestamp,
                detected_at=bar.candle_close_time,
                available_at=bar.candle_close_time,
                pattern_high=pat_high,
                pattern_low=pat_low,
                confirmation_level=conf_lvl,
                invalidation_level=inv_lvl,
                confirmation_status="PENDING_CONFIRMATION",
                context_status=ctx_status,  # type: ignore[arg-type]
                geometry_score=geom_score,
                confidence_probability=None,
                data_quality="VALID",
                evidence=[*geom_evidence, *ctx_evidence],
                confirmation_window=pat_cfg.confirmation_window,
                config_hash=cfg_hash,
            )
            all_patterns.append(det)
            pending.append((i, det))
            events.append(
                LifecycleEventRecord(
                    pattern_key=(pat_name, window[-1].timestamp),
                    event_type="DETECTED",
                    event_timestamp=bar.timestamp,
                    available_at=bar.candle_close_time,
                    previous_status=None,
                    new_status="PENDING_CONFIRMATION",
                    evidence=[f"detected {defn.pattern_name} ({config.version})"],
                )
            )

    return all_patterns, events
