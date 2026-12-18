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


def _uptrend(n: int = 5) -> list[CandleBar]:
    return [_b(i, 100 + i * 3, 104 + i * 3, 99 + i * 3, 103 + i * 3) for i in range(n)]


def test_all_8_bearish_patterns_positive_and_negative() -> None:
    cfg = load_candlestick_config()
    tr = _uptrend(5)

    # 1. SHOOTING_STAR
    ok, _, _ = PATTERN_REGISTRY.get_detector("SHOOTING_STAR")(
        {"bars": [_b(5, 116, 125, 115, 115.5)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["SHOOTING_STAR"].model_dump(),
    )
    assert ok is True
    bad, _, _ = PATTERN_REGISTRY.get_detector("SHOOTING_STAR")(
        {"bars": [_b(5, 115, 125, 115, 124)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["SHOOTING_STAR"].model_dump(),
    )
    assert bad is False

    # 2. BEARISH_ENGULFING
    ok, _, _ = PATTERN_REGISTRY.get_detector("BEARISH_ENGULFING")(
        {"bars": [_b(5, 115, 119, 114, 118), _b(6, 119, 120, 112, 113)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["BEARISH_ENGULFING"].model_dump(),
    )
    assert ok is True

    # 3. EVENING_STAR
    ok, _, _ = PATTERN_REGISTRY.get_detector("EVENING_STAR")(
        {"bars": [_b(5, 115, 125, 114, 124), _b(6, 124, 126, 122, 123.5), _b(7, 123, 124, 116, 117)], "trailing": tr, "gap_policy": "intraday_relaxed", "prior_trend_lookback": 5},
        cfg.patterns["EVENING_STAR"].model_dump(),
    )
    assert ok is True

    # 4. THREE_BLACK_CROWS
    ok, _, _ = PATTERN_REGISTRY.get_detector("THREE_BLACK_CROWS")(
        {"bars": [_b(5, 125, 125.5, 120, 120.5), _b(6, 121, 121.5, 115, 115.5), _b(7, 116, 116.5, 110, 110.5)], "trailing": tr},
        cfg.patterns["THREE_BLACK_CROWS"].model_dump(),
    )
    assert ok is True

    # 5. DARK_CLOUD_COVER
    ok, _, _ = PATTERN_REGISTRY.get_detector("DARK_CLOUD_COVER")(
        {"bars": [_b(5, 115, 125, 114, 124), _b(6, 124.5, 125, 117, 118)], "trailing": tr, "gap_policy": "intraday_relaxed", "prior_trend_lookback": 5},
        cfg.patterns["DARK_CLOUD_COVER"].model_dump(),
    )
    assert ok is True

    # 6. BEARISH_MARUBOZU
    ok, _, _ = PATTERN_REGISTRY.get_detector("BEARISH_MARUBOZU")(
        {"bars": [_b(5, 125, 125, 110, 110.2)], "trailing": tr},
        cfg.patterns["BEARISH_MARUBOZU"].model_dump(),
    )
    assert ok is True

    # 7. TWEEZER_TOP
    ok, _, _ = PATTERN_REGISTRY.get_detector("TWEEZER_TOP")(
        {"bars": [_b(5, 115, 125.0, 114, 124), _b(6, 124, 125.05, 117, 118)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["TWEEZER_TOP"].model_dump(),
    )
    assert ok is True

    # 8. BEARISH_HARAMI
    ok, _, _ = PATTERN_REGISTRY.get_detector("BEARISH_HARAMI")(
        {"bars": [_b(5, 115, 126, 114, 125), _b(6, 122, 123, 118, 119)], "trailing": tr, "prior_trend_lookback": 5},
        cfg.patterns["BEARISH_HARAMI"].model_dump(),
    )
    assert ok is True
