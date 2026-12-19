from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import app.services.intraday_setups  # noqa: F401
from app.services.intraday_setups.configuration import load_intraday_setups_config
from app.services.intraday_setups.engine import scan_intraday_setups
from app.services.intraday_setups.registry import SETUP_REGISTRY
from app.services.market_structure.base import StructureEventRecord, StructureSnapshotRecord
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(idx: int, o: float, h: float, l: float, c: float, vol: int = 0) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c, volume=vol)


def test_all_15_setups_registered_and_vwap_unavailable_on_zero_volume() -> None:
    cfg = load_intraday_setups_config()
    defs = SETUP_REGISTRY.list_definitions()
    assert len(defs) == 15

    # Zero-volume NIFTY spot bar after 09:30 IST -> VWAP setups MUST return UNAVAILABLE
    spot_bars = [_b(3, 100, 105, 99, 104, vol=0)]
    setups, _ = scan_intraday_setups(
        spot_bars, "NSE:NIFTY50-INDEX", "5m", cfg,
        feature_lookup=lambda _: {"atr_14": 5.0, "vwap": None, "orh_15": 103.0, "orl_15": 98.0},
    )
    vwap_setups = [s for s in setups if s.setup_name in ("VWAP_BOUNCE", "VWAP_REJECTION")]
    assert len(vwap_setups) == 2
    assert all(s.status == "UNAVAILABLE" and s.unavailable_reasons for s in vwap_setups)

    # ORB bullish breakout also detected on close=104 > orh_15=103 + 0.5
    orb = [s for s in setups if s.setup_name == "OPENING_RANGE_BREAKOUT"]
    assert len(orb) == 1 and orb[0].direction == "BULLISH" and orb[0].status == "CONFIRMED"

    # Genuine-volume synthetic fixture -> VWAP_BOUNCE confirms
    vol_bars = [_b(0, 101, 106, 99.5, 105, vol=10000)]
    setups_v, _ = scan_intraday_setups(
        vol_bars, "SYNTH:FUT", "5m", cfg,
        feature_lookup=lambda _: {"atr_14": 4.0, "vwap": 100.0},
    )
    vb = [s for s in setups_v if s.setup_name == "VWAP_BOUNCE"]
    assert len(vb) == 1 and vb[0].status == "CONFIRMED" and vb[0].direction == "BULLISH"


def test_gap_pdh_pdl_cpr_pivot_range_retest_false_break_and_trend_pullback() -> None:
    cfg = load_intraday_setups_config()
    bars = [_b(i, 100, 102, 99, 101) for i in range(13)]
    bars.append(_b(13, 101, 110, 100.5, 109))  # breaks consolidation, PDH, CPR, and pulls back near EMA21

    snap = StructureSnapshotRecord(
        bars[13].timestamp, bars[13].candle_close_time, "BULLISH", 105.0, 99.0, None, 99.0, "PREMIUM", 105.0, 99.0, 102.0, bars[13].candle_close_time
    )
    brk = StructureEventRecord(
        "BRK1", "BOS", "BULLISH", bars[11].timestamp, bars[11].candle_close_time,
        bars[11].candle_close_time, bars[11].candle_close_time, 102.0, 103.0, None, "BULLISH", "BULLISH"
    )
    swp = StructureEventRecord(
        "SWP1", "LIQUIDITY_SWEEP", "BEARISH", bars[13].timestamp, bars[13].candle_close_time,
        bars[13].candle_close_time, bars[13].candle_close_time, 109.5, 110.0, None, "BULLISH", "BULLISH", sweep_kind="SINGLE_CANDLE"
    )

    feats = {
        "atr_14": 4.0, "pdh": 106.0, "pdl": 95.0, "pdc": 100.0, "day_open": 102.0,
        "opening_gap_pct": 2.0, "cpr_top": 104.0, "cpr_bottom": 98.0, "pivot": 101.0,
        "r1": 107.0, "s1": 96.0, "ema_21": 103.0, "ema_ribbon_alignment": "BULLISH",
    }
    setups, _ = scan_intraday_setups(
        bars, "NSE:NIFTY50-INDEX", "5m", cfg,
        feature_lookup=lambda _: feats,
        structure_snapshots=[snap],
        structure_events=[brk, swp],
    )
    names = {s.setup_name for s in setups}
    assert "PDH_BREAKOUT" in names
    assert "CPR_BREAKOUT" in names
    assert "RANGE_BREAKOUT" in names
    assert "BREAKOUT_RETEST" in names
    assert "FALSE_BREAKOUT" in names
    assert "TREND_PULLBACK" in names
