from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.chart_patterns.configuration import load_chart_patterns_config
from app.services.chart_patterns.engine import scan_chart_patterns
from app.services.chart_patterns.quality import audit_chart_pattern_quality
from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=15 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=15), open=o, high=h, low=l, close=c)


def test_chart_pattern_prefix_parity_and_future_mutation_invariance() -> None:
    cfg = load_chart_patterns_config()
    bars = [_b(i, 100, 105, 95, 102) for i in range(40)]
    bars[0] = _b(0, 90, 92, 88, 91)
    swings = [
        SwingPointRecord("H1", "SWING_HIGH", 120.0, bars[5].timestamp, 5, bars[7].candle_close_time, bars[7].candle_close_time, 1.0),
        SwingPointRecord("L1", "SWING_LOW", 110.0, bars[10].timestamp, 10, bars[12].candle_close_time, bars[12].candle_close_time, 1.0),
        SwingPointRecord("H2", "SWING_HIGH", 119.8, bars[15].timestamp, 15, bars[17].candle_close_time, bars[17].candle_close_time, 1.0),
    ]
    feat_fn = lambda _: {"atr_14": 4.0}
    pats, evs = scan_chart_patterns(bars, swings, "NSE:NIFTY50-INDEX", "15m", cfg, feature_lookup=feat_fn)
    qual = audit_chart_pattern_quality(bars, swings, "NSE:NIFTY50-INDEX", "15m", cfg, pats, evs, feature_lookup=feat_fn)
    assert qual["quality_audit_status"] == "PASSED"
    assert qual["prefix_parity_passed"] is True

    # Mutate future bars after index 20 -> detections available <= bars[20].candle_close_time must be identical
    mutated = [*bars[:21], *[_b(i, 200, 210, 195, 205) for i in range(21, 40)]]
    pats_mut, _ = scan_chart_patterns(mutated, swings, "NSE:NIFTY50-INDEX", "15m", cfg, feature_lookup=feat_fn)
    cutoff = bars[20].candle_close_time
    assert [p.pattern_uid for p in pats if p.available_at <= cutoff] == [
        p.pattern_uid for p in pats_mut if p.available_at <= cutoff
    ]
