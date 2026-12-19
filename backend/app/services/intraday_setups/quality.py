from typing import Any, Sequence

from app.services.intraday_setups.base import SetupDetectionResult
from app.services.intraday_setups.configuration import IntradaySetupsConfig
from app.services.intraday_setups.engine import scan_intraday_setups
from app.services.market_structure.configuration import MarketStructureConfig
from app.services.market_structure.engine import MarketStructureResult, run_market_structure_engine
from app.services.patterns.geometry import CandleBar


def audit_structure_and_setups_quality(
    bars: Sequence[CandleBar],
    timeframe: str,
    ms_config: MarketStructureConfig,
    setup_config: IntradaySetupsConfig,
    ms_result: MarketStructureResult,
    setups: list[SetupDetectionResult],
    feature_lookup: Any = None,
) -> dict[str, Any]:
    """Audit duplicates, causal timestamps, and multi-cutoff prefix parity for Phase 6."""
    seen_sw = {(s.swing_type, s.pivot_timestamp) for s in ms_result.swings}
    dup_sw = len(ms_result.swings) - len(seen_sw)

    seen_st = {(s.setup_name, s.detected_at) for s in setups}
    dup_st = len(setups) - len(seen_st)

    ts_violations = sum(1 for s in ms_result.swings if s.available_at <= s.pivot_timestamp)
    ts_violations += sum(1 for z in ms_result.zones if z.available_at < z.origin_end_timestamp)

    prefix_parity = True
    if len(bars) >= 30:
        max_len = min(len(bars), 200)
        for frac in (0.35, 0.70):
            cutoff_idx = max(15, int(max_len * frac))
            cutoff_ts = bars[cutoff_idx].candle_close_time
            pref_bars = bars[: cutoff_idx + 1]
            pref_ms = run_market_structure_engine(pref_bars, "NSE:NIFTY50-INDEX", timeframe, ms_config, feature_lookup)
            full_sw = [(s.uid, s.price) for s in ms_result.swings if s.available_at <= cutoff_ts]
            pref_sw = [(s.uid, s.price) for s in pref_ms.swings]
            if full_sw != pref_sw:
                prefix_parity = False
                break

            pref_setups, _ = scan_intraday_setups(
                pref_bars, "NSE:NIFTY50-INDEX", timeframe, setup_config,
                feature_lookup=feature_lookup,
                structure_snapshots=pref_ms.snapshots,
                structure_events=pref_ms.events,
            )
            full_st = [(s.setup_name, s.detected_at, s.direction) for s in setups if s.available_at <= cutoff_ts]
            pref_st = [(s.setup_name, s.detected_at, s.direction) for s in pref_setups]
            if full_st != pref_st:
                prefix_parity = False
                break

    passed = dup_sw == 0 and dup_st == 0 and ts_violations == 0 and prefix_parity
    return {
        "total_processed_candles": len(bars),
        "duplicate_swings": dup_sw,
        "duplicate_setups": dup_st,
        "timestamp_violations": ts_violations,
        "prefix_parity_passed": prefix_parity,
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
