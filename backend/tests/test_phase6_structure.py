from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.market_structure.base import SwingPointRecord
from app.services.market_structure.configuration import load_market_structure_config
from app.services.market_structure.structure_breaks import evaluate_structure_breaks
from app.services.market_structure.structure_state import classify_swing_label, derive_structure_state
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c)


def test_hh_hl_lh_ll_eqh_eql_and_bos_choch_and_wick_rejection() -> None:
    cfg = load_market_structure_config()
    b0, b1, b2, b3 = _b(0, 100, 110, 99, 108), _b(1, 108, 120, 107, 118), _b(2, 118, 122, 115, 117), _b(3, 117, 125, 116, 119)

    sh1 = SwingPointRecord("SH1", "SWING_HIGH", 110.0, b0.timestamp, 0, b0.candle_close_time, b0.candle_close_time, 1.0)
    sh2 = SwingPointRecord("SH2", "SWING_HIGH", 120.0, b1.timestamp, 1, b1.candle_close_time, b1.candle_close_time, 1.0)
    sh_eq = SwingPointRecord("SH3", "SWING_HIGH", 120.05, b2.timestamp, 2, b2.candle_close_time, b2.candle_close_time, 1.0)
    sl1 = SwingPointRecord("SL1", "SWING_LOW", 95.0, b0.timestamp, 0, b0.candle_close_time, b0.candle_close_time, 1.0)
    sl2 = SwingPointRecord("SL2", "SWING_LOW", 102.0, b1.timestamp, 1, b1.candle_close_time, b1.candle_close_time, 1.0)

    lbl_hh, _ = classify_swing_label(sh2, sh1, 5.0, cfg.swings, "UNCERTAIN")
    lbl_eq, _ = classify_swing_label(sh_eq, sh2, 5.0, cfg.swings, "BULLISH")
    lbl_hl, _ = classify_swing_label(sl2, sl1, 5.0, cfg.swings, "UNCERTAIN")
    assert lbl_hh == "HH"
    assert lbl_eq == "EQH"
    assert lbl_hl == "HL"
    assert derive_structure_state(["HH"], ["HL"], "UNCERTAIN") == "BULLISH"
    assert derive_structure_state([], [], "UNCERTAIN") == "UNCERTAIN"

    # Wick-only breach above 120 (high=125, close=119) must NOT trigger BOS
    evs_wick, st_wick = evaluate_structure_breaks(b3, "5m", "BULLISH", sh2, sl2, None, sl2, 5.0, cfg.structure_break)
    assert evs_wick == []
    assert st_wick == "BULLISH"

    # Closing break above 120 + tol -> BOS, and repeated bar must NOT duplicate BOS
    b4 = _b(4, 119, 126, 118, 124)
    evs_bos, st_bos = evaluate_structure_breaks(b4, "5m", "BULLISH", sh2, sl2, None, sl2, 5.0, cfg.structure_break)
    assert len(evs_bos) == 1 and evs_bos[0].event_type == "BOS" and st_bos == "BULLISH"

    b5 = _b(5, 124, 128, 123, 127)
    evs_dup, _ = evaluate_structure_breaks(b5, "5m", "BULLISH", sh2, sl2, None, sl2, 5.0, cfg.structure_break)
    assert evs_dup == []

    # Bearish CHoCH: closing below protected HL (102)
    b6 = _b(6, 105, 106, 98, 99)
    evs_choch, st_choch = evaluate_structure_breaks(b6, "5m", "BULLISH", sh2, sl2, None, sl2, 5.0, cfg.structure_break)
    assert len(evs_choch) == 1 and evs_choch[0].event_type == "CHOCH" and st_choch == "TRANSITIONING"
