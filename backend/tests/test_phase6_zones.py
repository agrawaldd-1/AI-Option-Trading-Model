from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.market_structure.configuration import load_market_structure_config
from app.services.market_structure.fair_value_gaps import detect_fvg_at_bar
from app.services.market_structure.order_blocks import detect_order_blocks_at_bar
from app.services.market_structure.premium_discount import classify_premium_discount
from app.services.market_structure.supply_demand import detect_supply_demand_at_bar
from app.services.market_structure.zone_lifecycle import update_zone_on_bar
from app.services.market_structure.base import StructureEventRecord, SwingPointRecord
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c)


def test_fvg_fill_supply_demand_order_block_and_premium_discount() -> None:
    cfg = load_market_structure_config()
    # 3-bar Bullish FVG: c1.high=102, c3.low=106 -> [102, 106]
    bars = [
        _b(0, 100, 102, 99, 101),   # compact bearish base
        _b(1, 101, 112, 100, 111),  # strong bullish displacement
        _b(2, 111, 115, 106, 114),
    ]
    fvgs, _ = detect_fvg_at_bar(bars, 2, "5m", 5.0, cfg.fair_value_gap)
    assert len(fvgs) == 1
    fvg = fvgs[0]
    assert fvg.zone_low == 102.0 and fvg.zone_high == 106.0
    assert fvg.available_at == bars[2].candle_close_time

    # Partial fill to 104 (50%)
    b3 = _b(3, 114, 114, 104, 108)
    ev = update_zone_on_bar(fvg, b3, 3)
    assert ev is not None and fvg.status == "PARTIALLY_FILLED" and fvg.fill_percentage == 50.0

    # Invalidated below 102
    b4 = _b(4, 108, 108, 100, 101)
    ev2 = update_zone_on_bar(fvg, b4, 4)
    assert ev2 is not None and fvg.status == "INVALIDATED"

    # Demand zone & Order Block at bar 2 (after compact base at bar 1)
    sd_bars = [
        _b(0, 100, 102, 99, 101),
        _b(1, 101, 102.5, 99.5, 101.5),  # compact base (body_ratio=0.17 <= 0.50)
        _b(2, 101.5, 112, 100, 111),     # strong bullish displacement (body=9.5, atr=5 -> 1.9 >= 1.5)
    ]
    sd_zones, _ = detect_supply_demand_at_bar(sd_bars, 2, "5m", 5.0, cfg.supply_demand)
    assert len(sd_zones) == 1 and sd_zones[0].zone_type == "DEMAND"

    bars_ob = [_b(0, 103, 104, 101, 102), _b(1, 102, 103, 99, 100), _b(2, 100, 112, 99.5, 111)]
    bos_ev = StructureEventRecord(
        "BOS1", "BOS", "BULLISH", bars_ob[2].timestamp, bars_ob[2].candle_close_time,
        bars_ob[2].candle_close_time, bars_ob[2].candle_close_time, 103.0, 111.0, None, "BULLISH", "BULLISH"
    )
    obs, _ = detect_order_blocks_at_bar(bars_ob, 2, "5m", 5.0, [bos_ev], cfg.order_block)
    assert len(obs) == 1 and obs[0].zone_type == "BULLISH_OB"

    # Premium / Discount
    sh = SwingPointRecord("SH", "SWING_HIGH", 200.0, bars[0].timestamp, 0, bars[0].candle_close_time, bars[0].candle_close_time, 1.0)
    sl = SwingPointRecord("SL", "SWING_LOW", 100.0, bars[0].timestamp, 0, bars[0].candle_close_time, bars[0].candle_close_time, 1.0)
    assert classify_premium_discount(175.0, sh, sl, cfg.premium_discount)[0] == "PREMIUM"
    assert classify_premium_discount(125.0, sh, sl, cfg.premium_discount)[0] == "DISCOUNT"
    assert classify_premium_discount(150.0, sh, sl, cfg.premium_discount)[0] == "EQUILIBRIUM"
