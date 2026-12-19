from typing import Any, Sequence

from app.services.intraday_setups.base import SetupDetectionResult, SetupLifecycleEventRecord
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
    setup_events: list[SetupLifecycleEventRecord] | None = None,
    feature_lookup: Any = None,
    htf_context_lookup: Any = None,
    confirmed_patterns_lookup: Any = None,
) -> dict[str, Any]:
    """
    Audit duplicates, causal timestamps, and multi-cutoff prefix parity distributed
    across the complete dataset using identical feature, pattern, and HTF inputs.
    """
    seen_sw = {(s.swing_type, s.pivot_timestamp) for s in ms_result.swings}
    dup_sw = len(ms_result.swings) - len(seen_sw)

    seen_st = {(s.setup_name, s.detected_at) for s in setups}
    dup_st = len(setups) - len(seen_st)

    ts_violations = sum(1 for s in ms_result.swings if s.available_at <= s.pivot_timestamp)
    ts_violations += sum(1 for z in ms_result.zones if z.available_at < z.origin_end_timestamp)

    prefix_parity = True
    n = len(bars)
    if n >= 30:
        fracs = (0.20, 0.50, 0.80) if n > 5000 else (0.15, 0.35, 0.55, 0.75, 0.90)
        cutoffs = sorted({max(15, min(n - 2, int(n * f))) for f in fracs})
        for cutoff_idx in cutoffs:
            cutoff_ts = bars[cutoff_idx].candle_close_time
            pref_bars = bars[: cutoff_idx + 1]
            pref_ms = run_market_structure_engine(
                pref_bars, "NSE:NIFTY50-INDEX", timeframe, ms_config, feature_lookup
            )

            full_sw = [(s.uid, s.price, s.pivot_timestamp, s.available_at) for s in ms_result.swings if s.available_at <= cutoff_ts]
            pref_sw = [(s.uid, s.price, s.pivot_timestamp, s.available_at) for s in pref_ms.swings]
            if full_sw != pref_sw:
                prefix_parity = False
                break

            full_ev = [
                (e.uid, e.event_type, e.direction, e.detected_at, e.prior_structure, e.resulting_structure, tuple(e.evidence))
                for e in ms_result.events if e.available_at <= cutoff_ts
            ]
            pref_ev = [
                (e.uid, e.event_type, e.direction, e.detected_at, e.prior_structure, e.resulting_structure, tuple(e.evidence))
                for e in pref_ms.events
            ]
            if full_ev != pref_ev:
                prefix_parity = False
                break

            full_sn = [
                (sn.timestamp, sn.structure_state, sn.premium_discount_zone, sn.range_high, sn.range_low)
                for sn in ms_result.snapshots if sn.available_at <= cutoff_ts
            ]
            pref_sn = [
                (sn.timestamp, sn.structure_state, sn.premium_discount_zone, sn.range_high, sn.range_low)
                for sn in pref_ms.snapshots
            ]
            if full_sn != pref_sn:
                prefix_parity = False
                break

            full_zev = [
                (ze.zone_uid, ze.event_type, ze.available_at, ze.new_status, ze.fill_percentage)
                for ze in ms_result.zone_events if ze.available_at <= cutoff_ts
            ]
            pref_zev = [
                (ze.zone_uid, ze.event_type, ze.available_at, ze.new_status, ze.fill_percentage)
                for ze in pref_ms.zone_events
            ]
            if full_zev != pref_zev:
                prefix_parity = False
                break

            pref_setups, pref_st_events = scan_intraday_setups(
                pref_bars, "NSE:NIFTY50-INDEX", timeframe, setup_config,
                feature_lookup=feature_lookup,
                htf_context_lookup=htf_context_lookup,
                structure_snapshots=pref_ms.snapshots,
                structure_events=pref_ms.events,
                confirmed_patterns_lookup=confirmed_patterns_lookup,
            )
            full_st = [
                (s.setup_name, s.detected_at, s.direction, tuple(s.evidence))
                for s in setups if s.available_at <= cutoff_ts
            ]
            pref_st = [
                (s.setup_name, s.detected_at, s.direction, tuple(s.evidence))
                for s in pref_setups
            ]
            if full_st != pref_st:
                prefix_parity = False
                break

            if setup_events is not None:
                full_sev = [
                    (se.setup_key, se.event_type, se.available_at, se.new_status)
                    for se in setup_events if se.available_at <= cutoff_ts
                ]
                pref_sev = [
                    (se.setup_key, se.event_type, se.available_at, se.new_status)
                    for se in pref_st_events
                ]
                if full_sev != pref_sev:
                    prefix_parity = False
                    break

    passed = dup_sw == 0 and dup_st == 0 and ts_violations == 0 and prefix_parity
    return {
        "total_processed_candles": n,
        "duplicate_swings": dup_sw,
        "duplicate_setups": dup_st,
        "timestamp_violations": ts_violations,
        "prefix_parity_passed": prefix_parity,
        "quality_audit_status": "PASSED" if passed else "FAILED",
    }
