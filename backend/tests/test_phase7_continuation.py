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


def _sw(uid: str, stype: str, price: float, idx: int, bars: list[CandleBar]) -> SwingPointRecord:
    return SwingPointRecord(uid, stype, price, bars[idx].timestamp, idx, bars[idx + 2].candle_close_time, bars[idx + 2].candle_close_time, 1.0)


def test_flags_triangles_rectangle_and_cup_handle() -> None:
    cfg = load_chart_patterns_config()
    # BULL_FLAG
    fbars = [_b(i, 100 + i * 3, 103 + i * 3, 99 + i * 3, 102 + i * 3) for i in range(6)]
    fbars.extend([_b(6 + j, 117 - j * 0.5, 118 - j * 0.5, 115 - j * 0.5, 116 - j * 0.5) for j in range(6)])
    assert CHART_PATTERN_REGISTRY.get_detector("BULL_FLAG")(
        {"bars": fbars, "bar_idx": 11, "swings": [], "timeframe": "15m", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["BULL_FLAG"].model_dump(),
    ) is not None

    # ASCENDING_TRIANGLE, DESCENDING_TRIANGLE, SYMMETRICAL_TRIANGLE, RECTANGLE
    bars = [_b(i, 100, 105, 95, 102) for i in range(30)]
    sw_asc = [_sw("L1", "SWING_LOW", 100.0, 2, bars), _sw("H1", "SWING_HIGH", 110.0, 5, bars), _sw("L2", "SWING_LOW", 104.0, 10, bars), _sw("H2", "SWING_HIGH", 110.1, 14, bars)]
    assert CHART_PATTERN_REGISTRY.get_detector("ASCENDING_TRIANGLE")(
        {"bars": bars, "bar_idx": 16, "swings": sw_asc, "timeframe": "15m", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["ASCENDING_TRIANGLE"].model_dump(),
    ) is not None

    sw_desc = [_sw("H1", "SWING_HIGH", 115.0, 2, bars), _sw("L1", "SWING_LOW", 100.0, 5, bars), _sw("H2", "SWING_HIGH", 108.0, 10, bars), _sw("L2", "SWING_LOW", 100.1, 14, bars)]
    assert CHART_PATTERN_REGISTRY.get_detector("DESCENDING_TRIANGLE")(
        {"bars": bars, "bar_idx": 16, "swings": sw_desc, "timeframe": "15m", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["DESCENDING_TRIANGLE"].model_dump(),
    ) is not None

    sw_sym = [_sw("H1", "SWING_HIGH", 115.0, 2, bars), _sw("L1", "SWING_LOW", 100.0, 5, bars), _sw("H2", "SWING_HIGH", 111.0, 10, bars), _sw("L2", "SWING_LOW", 104.0, 14, bars)]
    res_sym = CHART_PATTERN_REGISTRY.get_detector("SYMMETRICAL_TRIANGLE")(
        {"bars": bars, "bar_idx": 16, "swings": sw_sym, "timeframe": "15m", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["SYMMETRICAL_TRIANGLE"].model_dump(),
    )
    assert res_sym is not None and res_sym["direction_hypothesis"] == "NEUTRAL"

    sw_rect = [_sw("H1", "SWING_HIGH", 110.0, 2, bars), _sw("L1", "SWING_LOW", 100.0, 5, bars), _sw("H2", "SWING_HIGH", 110.1, 10, bars), _sw("L2", "SWING_LOW", 99.9, 14, bars)]
    assert CHART_PATTERN_REGISTRY.get_detector("RECTANGLE")(
        {"bars": bars, "bar_idx": 16, "swings": sw_rect, "timeframe": "15m", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["RECTANGLE"].model_dump(),
    ) is not None
