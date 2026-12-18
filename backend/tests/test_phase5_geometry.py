from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.services.patterns.configuration import load_candlestick_config
from app.services.patterns.geometry import (
    CandleBar,
    are_consecutive_bars,
    compute_candle_geometry,
)
from app.services.patterns.validation import is_valid_candle_bar, validate_pattern_inputs

IST = ZoneInfo("Asia/Kolkata")


def _bar(ts_ist: datetime, o: float, h: float, l: float, c: float, quality: str = "VALID") -> CandleBar:
    ts_utc = ts_ist.astimezone(ZoneInfo("UTC"))
    return CandleBar(
        timestamp=ts_utc,
        candle_close_time=ts_utc + timedelta(minutes=5),
        open=o,
        high=h,
        low=l,
        close=c,
        quality_status=quality,
    )


def test_geometry_and_zero_range_safety() -> None:
    b = _bar(datetime(2025, 11, 27, 9, 15, tzinfo=IST), 100.0, 100.0, 100.0, 100.0)
    g = compute_candle_geometry(b)
    assert g.candle_range == 0.0
    assert g.body_ratio == 0.0
    assert g.close_location == 0.5
    assert g.direction == "NEUTRAL"


def test_invalid_ohlc_and_session_boundary_checks() -> None:
    bad = _bar(datetime(2025, 11, 27, 9, 15, tzinfo=IST), 100.0, 99.0, 98.0, 99.5)
    assert is_valid_candle_bar(bad) is False

    b1 = _bar(datetime(2025, 11, 26, 15, 25, tzinfo=IST), 100, 102, 99, 101)
    b2 = _bar(datetime(2025, 11, 27, 9, 15, tzinfo=IST), 101, 103, 100, 102)
    assert are_consecutive_bars([b1, b2], "5m", "strict_same_session") is False

    with pytest.raises(ValueError):
        validate_pattern_inputs([b1, b2], "1m")


def test_candlestick_yaml_loads_all_23_patterns() -> None:
    cfg = load_candlestick_config()
    assert cfg.version == "1.0.0"
    assert cfg.feature_version == "1.0.1"
    assert len(cfg.patterns) == 23
