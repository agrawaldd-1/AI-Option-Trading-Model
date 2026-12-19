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
    # Step through valid NSE 1h session bars (7 bars/day: 09:15..15:15 IST, skipping weekends)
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


def test_double_top_double_bottom_head_shoulders_wedges_and_rounding() -> None:
    cfg = load_chart_patterns_config()
    bars = [_b(i, 100, 105, 95, 102) for i in range(40)]
    bars[0] = _b(0, 90, 92, 88, 91)

    # 1. DOUBLE_TOP: High(5)=120, Low(10)=110, High(15)=119.8
    sw_dt = [_sw("H1", "SWING_HIGH", 120.0, 5, bars), _sw("L1", "SWING_LOW", 110.0, 10, bars), _sw("H2", "SWING_HIGH", 119.8, 15, bars)]
    res_dt = CHART_PATTERN_REGISTRY.get_detector("DOUBLE_TOP")(
        {"bars": bars, "bar_idx": 17, "swings": sw_dt, "timeframe": "15m", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["DOUBLE_TOP"].model_dump(),
    )
    assert res_dt is not None and res_dt["direction_hypothesis"] == "BEARISH" and res_dt["reference_boundary"] == 110.0

    # 2. DOUBLE_BOTTOM: Low(5)=80, High(10)=92, Low(15)=80.2
    bars[0] = _b(0, 100, 105, 98, 102)
    sw_db = [_sw("L1", "SWING_LOW", 80.0, 5, bars), _sw("H1", "SWING_HIGH", 92.0, 10, bars), _sw("L2", "SWING_LOW", 80.2, 15, bars)]
    res_db = CHART_PATTERN_REGISTRY.get_detector("DOUBLE_BOTTOM")(
        {"bars": bars, "bar_idx": 17, "swings": sw_db, "timeframe": "15m", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["DOUBLE_BOTTOM"].model_dump(),
    )
    assert res_db is not None and res_db["direction_hypothesis"] == "BULLISH" and res_db["reference_boundary"] == 92.0

    # 3. HEAD_AND_SHOULDERS
    sw_hs = [
        _sw("H1", "SWING_HIGH", 115.0, 2, bars),
        _sw("L1", "SWING_LOW", 105.0, 6, bars),
        _sw("H2", "SWING_HIGH", 125.0, 10, bars),
        _sw("L2", "SWING_LOW", 105.0, 14, bars),
        _sw("H3", "SWING_HIGH", 115.2, 18, bars),
    ]
    res_hs = CHART_PATTERN_REGISTRY.get_detector("HEAD_AND_SHOULDERS")(
        {"bars": bars, "bar_idx": 20, "swings": sw_hs, "timeframe": "15m", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["HEAD_AND_SHOULDERS"].model_dump(),
    )
    assert res_hs is not None and res_hs["direction_hypothesis"] == "BEARISH"

    # 4. INVERSE_HEAD_AND_SHOULDERS
    sw_ihs = [
        _sw("L1", "SWING_LOW", 95.0, 2, bars),
        _sw("H1", "SWING_HIGH", 105.0, 6, bars),
        _sw("L2", "SWING_LOW", 85.0, 10, bars),
        _sw("H2", "SWING_HIGH", 105.0, 14, bars),
        _sw("L3", "SWING_LOW", 95.1, 18, bars),
    ]
    res_ihs = CHART_PATTERN_REGISTRY.get_detector("INVERSE_HEAD_AND_SHOULDERS")(
        {"bars": bars, "bar_idx": 20, "swings": sw_ihs, "timeframe": "15m", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["INVERSE_HEAD_AND_SHOULDERS"].model_dump(),
    )
    assert res_ihs is not None and res_ihs["direction_hypothesis"] == "BULLISH"

    # 5. RISING_WEDGE & FALLING_WEDGE
    sw_rw = [_sw("L1", "SWING_LOW", 100.0, 2, bars), _sw("H1", "SWING_HIGH", 110.0, 5, bars), _sw("L2", "SWING_LOW", 106.0, 10, bars), _sw("H2", "SWING_HIGH", 113.0, 14, bars)]
    assert CHART_PATTERN_REGISTRY.get_detector("RISING_WEDGE")(
        {"bars": bars, "bar_idx": 16, "swings": sw_rw, "timeframe": "15m", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["RISING_WEDGE"].model_dump(),
    ) is not None

    sw_fw = [_sw("H1", "SWING_HIGH", 120.0, 2, bars), _sw("L1", "SWING_LOW", 110.0, 5, bars), _sw("H2", "SWING_HIGH", 114.0, 10, bars), _sw("L2", "SWING_LOW", 107.0, 14, bars)]
    assert CHART_PATTERN_REGISTRY.get_detector("FALLING_WEDGE")(
        {"bars": bars, "bar_idx": 16, "swings": sw_fw, "timeframe": "15m", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["FALLING_WEDGE"].model_dump(),
    ) is not None

    # 6. ROUNDING_TOP (1h)
    r_bars = [_b1h(i, 100.0 + (-(i - 15) ** 2) * 0.1 + 30, 102.0 + (-(i - 15) ** 2) * 0.1 + 30, 98.0 + (-(i - 15) ** 2) * 0.1 + 30, 100.0 + (-(i - 15) ** 2) * 0.1 + 30) for i in range(30)]
    r_sw = [_sw(f"S{k}", "SWING_HIGH", r_bars[k].high, k, r_bars) for k in (2, 7, 15, 22, 26)]
    assert CHART_PATTERN_REGISTRY.get_detector("ROUNDING_TOP")(
        {"bars": r_bars, "bar_idx": 28, "swings": r_sw, "timeframe": "1h", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["ROUNDING_TOP"].model_dump(),
    ) is not None
