from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.chart_patterns.configuration import load_chart_patterns_config
from app.services.chart_patterns.engine import scan_chart_patterns
from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=15 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=15), open=o, high=h, low=l, close=c)


def test_wick_rejection_close_confirmation_and_retest() -> None:
    cfg = load_chart_patterns_config()
    bars = [_b(i, 100, 105, 95, 102) for i in range(25)]
    bars[0] = _b(0, 90, 92, 88, 91)
    bars[16] = _b(16, 113, 115, 111, 112)
    bars[17] = _b(17, 112, 114, 111, 112)
    # Bar 18: wick-only breach below neckline 110 (low=108, close=111) -> must NOT confirm
    bars[18] = _b(18, 112, 113, 108, 111)
    # Bar 19: closing break below neckline 110 - 0.1*4 = 109.6 -> CONFIRMED
    bars[19] = _b(19, 111, 112, 107, 108)
    # Bar 20: retest back to 110 and close below -> RETEST_CONFIRMED
    bars[20] = _b(20, 108, 110.2, 107, 108.5)

    swings = [
        SwingPointRecord("H1", "SWING_HIGH", 120.0, bars[5].timestamp, 5, bars[7].candle_close_time, bars[7].candle_close_time, 1.0),
        SwingPointRecord("L1", "SWING_LOW", 110.0, bars[10].timestamp, 10, bars[12].candle_close_time, bars[12].candle_close_time, 1.0),
        SwingPointRecord("H2", "SWING_HIGH", 119.8, bars[15].timestamp, 15, bars[17].candle_close_time, bars[17].candle_close_time, 1.0),
    ]
    pats, evs = scan_chart_patterns(
        bars, swings, "NSE:NIFTY50-INDEX", "15m", cfg,
        feature_lookup=lambda _: {"atr_14": 4.0, "ema_ribbon_alignment": "BEARISH"},
    )
    dts = [p for p in pats if p.pattern_type == "DOUBLE_TOP"]
    assert len(dts) == 1
    assert dts[0].status == "CONFIRMED"
    assert dts[0].confirmed_at == bars[19].candle_close_time
    assert dts[0].retest_status == "RETEST_CONFIRMED"
    assert dts[0].volume_confirmation_status == "UNAVAILABLE"
    assert dts[0].confidence_probability is None
