from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.market_structure.configuration import load_market_structure_config
from app.services.market_structure.swings import detect_causal_swing_at_bar
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c)


def test_causal_swing_high_and_low_right_confirmation() -> None:
    cfg = load_market_structure_config().swings
    # Peak at idx=2 (high=120), surrounded by lower highs at 0,1,3,4
    bars = [
        _b(0, 100, 105, 98, 104),
        _b(1, 104, 110, 103, 109),
        _b(2, 109, 120, 108, 112),
        _b(3, 112, 114, 106, 108),
        _b(4, 108, 110, 102, 104),
    ]
    # Before bar 4 closes (e.g., at idx=3), swing cannot be confirmed
    assert detect_causal_swing_at_bar(bars, 3, "5m", cfg, 5.0, None, None) == []

    swings = detect_causal_swing_at_bar(bars, 4, "5m", cfg, 5.0, None, None)
    assert len(swings) == 1
    sh = swings[0]
    assert sh.swing_type == "SWING_HIGH"
    assert sh.price == 120.0
    assert sh.pivot_timestamp == bars[2].timestamp
    assert sh.confirmation_timestamp == bars[4].candle_close_time
    assert sh.available_at == bars[4].candle_close_time
    assert sh.available_at > sh.pivot_timestamp
