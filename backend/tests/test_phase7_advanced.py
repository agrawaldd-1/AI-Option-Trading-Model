from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.chart_patterns.configuration import load_chart_patterns_config
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=15 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=15), open=o, high=h, low=l, close=c)


def _b1h(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    day_offset, slot = divmod(idx, 7)
    d = datetime(2025, 11, 24, 9, 15, tzinfo=IST)  # Monday
    days_added = 0
    while days_added < day_offset:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days_added += 1
    ts = (d + timedelta(hours=slot)).astimezone(UTC)
    close_m = 15 if slot == 6 else 60
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=close_m), open=o, high=h, low=l, close=c)


def _sw(uid: str, stype: str, price: float, idx: int, bars: list[CandleBar]) -> SwingPointRecord:
    return SwingPointRecord(uid, stype, price, bars[idx].timestamp, idx, bars[idx + 2].candle_close_time, bars[idx + 2].candle_close_time, 1.0)


def test_broadening_and_diamond_patterns() -> None:
    cfg = load_chart_patterns_config()
    bars = [_b(i, 100, 105, 95, 102) for i in range(25)]

    sw_broad = [_sw("H1", "SWING_HIGH", 110.0, 2, bars), _sw("L1", "SWING_LOW", 100.0, 5, bars), _sw("H2", "SWING_HIGH", 116.0, 10, bars), _sw("L2", "SWING_LOW", 94.0, 14, bars)]
    res_b = CHART_PATTERN_REGISTRY.get_detector("BROADENING_FORMATION")(
        {"bars": bars, "bar_idx": 16, "swings": sw_broad, "timeframe": "15m", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["BROADENING_FORMATION"].model_dump(),
    )
    assert res_b is not None and res_b["direction_hypothesis"] == "NEUTRAL"

    bars_1h = [_b1h(i, 100, 105, 95, 102) for i in range(30)]
    sw_diam = [
        _sw("H1", "SWING_HIGH", 110.0, 1, bars_1h), _sw("L1", "SWING_LOW", 100.0, 3, bars_1h),
        _sw("H2", "SWING_HIGH", 118.0, 7, bars_1h), _sw("L2", "SWING_LOW", 92.0, 10, bars_1h),
        _sw("H3", "SWING_HIGH", 112.0, 14, bars_1h), _sw("L3", "SWING_LOW", 98.0, 18, bars_1h),
    ]
    assert CHART_PATTERN_REGISTRY.get_detector("DIAMOND_TOP")(
        {"bars": bars_1h, "bar_idx": 20, "swings": sw_diam, "timeframe": "1h", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["DIAMOND_TOP"].model_dump(),
    ) is not None
    # Diamond bottom requires prior downtrend
    bars_1h_dn = [_b1h(i, 120, 125, 115, 118) for i in range(30)]
    assert CHART_PATTERN_REGISTRY.get_detector("DIAMOND_BOTTOM")(
        {"bars": bars_1h_dn, "bar_idx": 20, "swings": sw_diam, "timeframe": "1h", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["DIAMOND_BOTTOM"].model_dump(),
    ) is not None
