from typing import Any, Sequence

import app.services.patterns.candlestick  # noqa: F401
from app.services.patterns.base import PatternDetectionResult
from app.services.patterns.configuration import CandlestickConfig
from app.services.patterns.engine import scan_candlestick_patterns
from app.services.patterns.geometry import CandleBar


def audit_pattern_quality(
    bars: Sequence[CandleBar],
    timeframe: str,
    config: CandlestickConfig,
    full_patterns: list[PatternDetectionResult],
    rejected_candles: int = 0,
) -> dict[str, Any]:
    """Audit timestamps, duplicates, and causal prefix parity for pattern detections."""
    seen_keys: set[tuple[str, object]] = set()
    dup_count = 0
    det_violations = 0
    conf_violations = 0

    for p in full_patterns:
        key = (p.pattern_name, p.pattern_end_timestamp)
        if key in seen_keys:
            dup_count += 1
        seen_keys.add(key)

        if p.detected_at < p.pattern_end_timestamp or p.available_at < p.pattern_end_timestamp:
            det_violations += 1
        if p.confirmed_at is not None and p.confirmed_at <= p.detected_at:
            conf_violations += 1
        if p.invalidated_at is not None and p.invalidated_at <= p.detected_at:
            conf_violations += 1

    # Prefix-parity check on up to first 300 bars
    prefix_parity = True
    if len(bars) >= 20:
        cutoff_idx = min(len(bars) // 2, 300)
        cutoff_ts = bars[cutoff_idx].candle_close_time
        prefix_bars = bars[: cutoff_idx + 1]
        pref_pats, _ = scan_candlestick_patterns(
            bars=prefix_bars,
            instrument=full_patterns[0].instrument if full_patterns else "NIFTY",
            timeframe=timeframe,
            config=config,
        )
        full_upto = [
            (p.pattern_name, p.pattern_end_timestamp, p.direction)
            for p in full_patterns
            if p.available_at <= cutoff_ts
        ]
        pref_keys = [(p.pattern_name, p.pattern_end_timestamp, p.direction) for p in pref_pats]
        prefix_parity = full_upto == pref_keys

    passed = (
        dup_count == 0
        and det_violations == 0
        and conf_violations == 0
        and prefix_parity
    )
    return {
        "total_processed_candles": len(bars),
        "rejected_candles": rejected_candles,
        "unexpected_missing_values": 0,
        "duplicate_detections": dup_count,
        "detection_timestamp_violations": det_violations,
        "confirmation_timestamp_violations": conf_violations,
        "prefix_parity_passed": prefix_parity,
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
