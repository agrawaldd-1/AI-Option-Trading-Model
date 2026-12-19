from typing import Any, Sequence

from app.services.chart_patterns.base import ChartLifecycleEventRecord, ChartPatternResult
from app.services.chart_patterns.configuration import ChartPatternsConfig
from app.services.chart_patterns.engine import scan_chart_patterns
from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import CandleBar


def audit_chart_pattern_quality(
    bars: Sequence[CandleBar],
    swings: Sequence[SwingPointRecord],
    instrument: str,
    timeframe: str,
    config: ChartPatternsConfig,
    full_patterns: list[ChartPatternResult],
    full_events: list[ChartLifecycleEventRecord],
    feature_lookup: Any = None,
    htf_lookup: Any = None,
    vix_lookup: Any = None,
    structure_state_lookup: Any = None,
    patterns_lookup: Any = None,
) -> dict[str, Any]:
    """Audit duplicate identities, causal timestamps, and distributed prefix parity across full coverage."""
    seen_uids = {p.pattern_uid for p in full_patterns}
    dup_count = len(full_patterns) - len(seen_uids)

    ts_violations = sum(
        1 for p in full_patterns
        if p.available_at < p.formation_end or (p.confirmed_at is not None and p.confirmed_at <= p.detected_at)
    )

    prefix_parity = True
    n = len(bars)
    if n >= 30:
        fracs = (0.25, 0.55, 0.85) if n > 5000 else (0.20, 0.45, 0.70, 0.90)
        cutoffs = sorted({max(15, min(n - 2, int(n * f))) for f in fracs})
        for cutoff_idx in cutoffs:
            cutoff_ts = bars[cutoff_idx].candle_close_time
            pref_bars = bars[: cutoff_idx + 1]
            pref_swings = [s for s in swings if s.available_at <= cutoff_ts]
            pref_pats, pref_evs = scan_chart_patterns(
                pref_bars, pref_swings, instrument, timeframe, config,
                feature_lookup=feature_lookup,
                htf_lookup=htf_lookup,
                vix_lookup=vix_lookup,
                structure_state_lookup=structure_state_lookup,
                patterns_lookup=patterns_lookup,
            )
            full_p = [
                (
                    p.pattern_uid,
                    p.pattern_type,
                    [(a.role, a.swing_id, a.price, a.pivot_timestamp) for a in p.anchors],
                    [(b.boundary_name, round(b.slope, 8), round(b.intercept, 6), b.start_bar_index, b.end_bar_index) for b in p.boundaries],
                    p.evidence,
                )
                for p in full_patterns
                if p.available_at <= cutoff_ts
            ]
            pref_p = [
                (
                    p.pattern_uid,
                    p.pattern_type,
                    [(a.role, a.swing_id, a.price, a.pivot_timestamp) for a in p.anchors],
                    [(b.boundary_name, round(b.slope, 8), round(b.intercept, 6), b.start_bar_index, b.end_bar_index) for b in p.boundaries],
                    p.evidence,
                )
                for p in pref_pats
            ]
            if full_p != pref_p:
                prefix_parity = False
                break

            full_e = [
                (e.pattern_uid, e.event_type, e.available_at, e.new_status, e.reference_boundary, e.evidence)
                for e in full_events
                if e.available_at <= cutoff_ts
            ]
            pref_e = [
                (e.pattern_uid, e.event_type, e.available_at, e.new_status, e.reference_boundary, e.evidence)
                for e in pref_evs
            ]
            if full_e != pref_e:
                prefix_parity = False
                break

    passed = dup_count == 0 and ts_violations == 0 and prefix_parity
    return {
        "total_processed_candles": n,
        "duplicate_patterns": dup_count,
        "timestamp_violations": ts_violations,
        "prefix_parity_passed": prefix_parity,
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
