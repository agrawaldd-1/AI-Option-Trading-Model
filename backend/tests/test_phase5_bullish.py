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


def _downtrend(n: int = 5) -> list[CandleBar]:
    return [_b(i, 120 - i * 3, 121 - i * 3, 116 - i * 3, 117 - i * 3) for i in range(n)]


def test_all_8_bullish_patterns_positive_and_negative() -> None:
    cfg = load_candlestick_config()
    tr = _downtrend(5)

    # 1. HAMMER
    ok, _, _ = PATTERN_REGISTRY.get_detector("HAMMER")(
        {"bars": [_b(5, 104, 105, 95, 105)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["HAMMER"].model_dump(),
    )
    assert ok is True
    bad, _, _ = PATTERN_REGISTRY.get_detector("HAMMER")(
        {"bars": [_b(5, 96, 105, 95, 104)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["HAMMER"].model_dump(),
    )
    assert bad is False

    # 2. BULLISH_ENGULFING
    ok, _, _ = PATTERN_REGISTRY.get_detector("BULLISH_ENGULFING")(
        {"bars": [_b(5, 105, 106, 100, 101), _b(6, 100, 108, 99, 107)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["BULLISH_ENGULFING"].model_dump(),
    )
    assert ok is True
    bad, _, _ = PATTERN_REGISTRY.get_detector("BULLISH_ENGULFING")(
        {"bars": [_b(5, 105, 106, 100, 101), _b(6, 102, 104, 101, 103)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["BULLISH_ENGULFING"].model_dump(),
    )
    assert bad is False

    # 3. MORNING_STAR
    ok, _, _ = PATTERN_REGISTRY.get_detector("MORNING_STAR")(
        {
            "bars": [_b(5, 110, 111, 100, 101), _b(6, 101, 103, 99, 101.2), _b(7, 102, 109, 101, 108)],
            "trailing": tr,
            "gap_policy": "intraday_relaxed",
            "prior_trend_lookback": 5,
        },
        cfg.patterns["MORNING_STAR"].model_dump(),
    )
    assert ok is True

    # 4. THREE_WHITE_SOLDIERS
    ok, _, _ = PATTERN_REGISTRY.get_detector("THREE_WHITE_SOLDIERS")(
        {"bars": [_b(5, 100, 105, 99.5, 104.5), _b(6, 104, 110, 103.5, 109.5), _b(7, 109, 115, 108.5, 114.5)], "trailing": tr},
        cfg.patterns["THREE_WHITE_SOLDIERS"].model_dump(),
    )
    assert ok is True

    # 5. PIERCING_LINE
    ok, _, _ = PATTERN_REGISTRY.get_detector("PIERCING_LINE")(
        {"bars": [_b(5, 110, 111, 100, 101), _b(6, 100.5, 108, 100, 107)], "trailing": tr, "gap_policy": "intraday_relaxed", "prior_trend_lookback": 5},
        cfg.patterns["PIERCING_LINE"].model_dump(),
    )
    assert ok is True

    # 6. BULLISH_MARUBOZU
    ok, _, _ = PATTERN_REGISTRY.get_detector("BULLISH_MARUBOZU")(
        {"bars": [_b(5, 100, 115, 100, 114.8)], "trailing": tr},
        cfg.patterns["BULLISH_MARUBOZU"].model_dump(),
    )
    assert ok is True

    # 7. TWEEZER_BOTTOM
    ok, _, _ = PATTERN_REGISTRY.get_detector("TWEEZER_BOTTOM")(
        {"bars": [_b(5, 105, 106, 100.0, 101), _b(6, 101, 106, 100.05, 105.5)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["TWEEZER_BOTTOM"].model_dump(),
    )
    assert ok is True

    # 8. BULLISH_HARAMI
    ok, _, _ = PATTERN_REGISTRY.get_detector("BULLISH_HARAMI")(
        {"bars": [_b(5, 110, 111, 100, 101), _b(6, 103, 106, 102.5, 105.5)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["BULLISH_HARAMI"].model_dump(),
    )
    assert ok is True
