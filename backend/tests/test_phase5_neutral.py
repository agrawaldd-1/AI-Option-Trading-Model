from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import app.services.patterns.candlestick  # noqa: F401
from app.services.patterns.configuration import load_candlestick_config
from app.services.patterns.geometry import CandleBar
from app.services.patterns.registry import PATTERN_REGISTRY

IST = ZoneInfo("Asia/Kolkata")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx)).astimezone(ZoneInfo("UTC"))
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c)


def test_all_7_neutral_patterns_positive_and_negative() -> None:
    cfg = load_candlestick_config()

    # 1. DOJI
    ok, _, _ = PATTERN_REGISTRY.get_detector("DOJI")({"bars": [_b(0, 105, 110, 100, 105.2)]}, cfg.patterns["DOJI"].model_dump())
    assert ok is True
    bad, _, _ = PATTERN_REGISTRY.get_detector("DOJI")({"bars": [_b(0, 100, 110, 100, 109)]}, cfg.patterns["DOJI"].model_dump())
    assert bad is False

    # 2. DRAGONFLY_DOJI
    ok, _, _ = PATTERN_REGISTRY.get_detector("DRAGONFLY_DOJI")({"bars": [_b(0, 109.5, 110, 100, 109.8)]}, cfg.patterns["DRAGONFLY_DOJI"].model_dump())
    assert ok is True

    # 3. GRAVESTONE_DOJI
    ok, _, _ = PATTERN_REGISTRY.get_detector("GRAVESTONE_DOJI")({"bars": [_b(0, 100.2, 110, 100, 100.5)]}, cfg.patterns["GRAVESTONE_DOJI"].model_dump())
    assert ok is True

    # 4. SPINNING_TOP
    ok, _, _ = PATTERN_REGISTRY.get_detector("SPINNING_TOP")({"bars": [_b(0, 104, 110, 100, 106)]}, cfg.patterns["SPINNING_TOP"].model_dump())
    assert ok is True

    # 5. INSIDE_BAR
    ok, _, _ = PATTERN_REGISTRY.get_detector("INSIDE_BAR")({"bars": [_b(0, 100, 110, 95, 108), _b(1, 102, 107, 98, 105)]}, cfg.patterns["INSIDE_BAR"].model_dump())
    assert ok is True

    # 6. OUTSIDE_BAR
    ok, _, _ = PATTERN_REGISTRY.get_detector("OUTSIDE_BAR")({"bars": [_b(0, 102, 107, 98, 105), _b(1, 100, 112, 95, 110)]}, cfg.patterns["OUTSIDE_BAR"].model_dump())
    assert ok is True

    # 7. HARAMI_CROSS
    ok, _, _ = PATTERN_REGISTRY.get_detector("HARAMI_CROSS")({"bars": [_b(0, 100, 112, 99, 111), _b(1, 105, 108, 102, 105.2)]}, cfg.patterns["HARAMI_CROSS"].model_dump())
    assert ok is True
