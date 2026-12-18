import math
from typing import Any, Sequence

import app.services.patterns.candlestick  # noqa: F401
from app.services.patterns.base import PatternDetectionResult
from app.services.patterns.configuration import CandlestickConfig
from app.services.patterns.confirmation import LifecycleEventRecord
from app.services.patterns.engine import scan_candlestick_patterns
from app.services.patterns.geometry import CandleBar


def _detection_fingerprint(p: PatternDetectionResult) -> tuple[Any, ...]:
    return (
        p.pattern_name,
        p.pattern_end_timestamp,
        p.direction,
        round(p.pattern_high, 6),
        round(p.pattern_low, 6),
        round(p.confirmation_level, 6),
        round(p.invalidation_level, 6),
        p.geometry_score,
        p.context_status,
        tuple(p.evidence),
    )


def _event_fingerprint(ev: LifecycleEventRecord) -> tuple[Any, ...]:
    return (
        ev.pattern_key,
        ev.event_type,
        ev.available_at,
        ev.new_status,
    )


def audit_pattern_quality(
    bars: Sequence[CandleBar],
    timeframe: str,
    config: CandlestickConfig,
    full_patterns: list[PatternDetectionResult],
    full_events: list[LifecycleEventRecord] | None = None,
    rejected_candles: int = 0,
    context_provider: Any = None,
) -> dict[str, Any]:
    """Audit timestamps, missing values, duplicates, and multi-cutoff causal prefix parity."""
    seen_keys: set[tuple[str, object]] = set()
    dup_count = 0
    det_violations = 0
    conf_violations = 0
    unexpected_missing = 0

    for p in full_patterns:
        key = (p.pattern_name, p.pattern_end_timestamp)
        if key in seen_keys:
            dup_count += 1
        seen_keys.add(key)

        if p.detected_at is None or p.available_at is None or not p.evidence:
            unexpected_missing += 1
        elif any(
            v is None or not math.isfinite(v)
            for v in (p.pattern_high, p.pattern_low, p.confirmation_level, p.invalidation_level)
        ):
            unexpected_missing += 1
        elif p.geometry_score is not None and not math.isfinite(p.geometry_score):
            unexpected_missing += 1

        if p.detected_at < p.pattern_end_timestamp or p.available_at < p.pattern_end_timestamp:
            det_violations += 1
        if p.confirmed_at is not None and p.confirmed_at <= p.detected_at:
            conf_violations += 1
        if p.invalidated_at is not None and p.invalidated_at <= p.detected_at:
            conf_violations += 1

    # Multi-cutoff prefix-parity check across 25%, 50%, 75% of bars (capped at 300 bars)
    prefix_parity = True
    if len(bars) >= 20:
        max_len = min(len(bars), 300)
        cutoffs = sorted({max(10, int(max_len * frac)) for frac in (0.25, 0.50, 0.75)})
        instrument_sym = full_patterns[0].instrument if full_patterns else "NSE:NIFTY50-INDEX"
        for cutoff_idx in cutoffs:
            cutoff_ts = bars[cutoff_idx].candle_close_time
            prefix_bars = bars[: cutoff_idx + 1]
            pref_pats, pref_events = scan_candlestick_patterns(
                bars=prefix_bars,
                instrument=instrument_sym,
                timeframe=timeframe,
                config=config,
                context_provider=context_provider,
            )
            full_upto = [_detection_fingerprint(p) for p in full_patterns if p.available_at <= cutoff_ts]
            pref_keys = [_detection_fingerprint(p) for p in pref_pats]
            if full_upto != pref_keys:
                prefix_parity = False
                break

            if full_events is not None:
                full_ev_upto = [_event_fingerprint(e) for e in full_events if e.available_at <= cutoff_ts]
                pref_ev_keys = [_event_fingerprint(e) for e in pref_events]
                if full_ev_upto != pref_ev_keys:
                    prefix_parity = False
                    break

    passed = (
        dup_count == 0
        and det_violations == 0
        and conf_violations == 0
        and unexpected_missing == 0
        and prefix_parity
    )
    return {
        "total_processed_candles": len(bars),
        "rejected_candles": rejected_candles,
        "unexpected_missing_values": unexpected_missing,
        "duplicate_detections": dup_count,
        "detection_timestamp_violations": det_violations,
        "confirmation_timestamp_violations": conf_violations,
        "prefix_parity_passed": prefix_parity,
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
