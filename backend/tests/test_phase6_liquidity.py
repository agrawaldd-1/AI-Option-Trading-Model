from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.market_structure.configuration import load_market_structure_config
from app.services.market_structure.liquidity import detect_liquidity_sweeps
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c)


def test_single_and_multi_candle_liquidity_sweeps() -> None:
    cfg = load_market_structure_config().liquidity_sweep
    pdh_avail = _b(0, 100, 105, 99, 102).timestamp
    bars = [
        _b(0, 100, 105, 99, 102),
        # Single-candle high-side sweep above PDH=110 (high=112, close=108)
        _b(1, 108, 112, 107, 108),
    ]
    sweeps = detect_liquidity_sweeps(bars, 1, "5m", "SIDEWAYS", [("PDH", 110.0, pdh_avail)], [], 5.0, cfg)
    assert len(sweeps) == 1
    assert sweeps[0].event_type == "LIQUIDITY_SWEEP"
    assert sweeps[0].direction == "BEARISH"
    assert sweeps[0].sweep_kind == "SINGLE_CANDLE"
    assert sweeps[0].breach_depth == 2.0
