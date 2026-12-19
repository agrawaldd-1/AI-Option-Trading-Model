import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.services.intraday_setups.configuration import IntradaySetupsConfig, load_intraday_setups_config
from app.services.intraday_setups.engine import scan_intraday_setups
from app.services.market_structure.base import StructureEventRecord
from app.services.market_structure.configuration import load_market_structure_config
from app.services.market_structure.swings import detect_causal_swing_at_bar
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b(ts_ist: datetime, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = ts_ist.astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c)


def _seq(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    return _b(datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx), o, h, l, c)


def test_orb_episode_deduplication_and_reentry_reset() -> None:
    cfg = load_intraday_setups_config()
    # idx 3..6 are after 09:30 IST (09:35, 09:40, 09:45, 09:50)
    bars = [
        _seq(0, 100, 102, 99, 101),
        _seq(1, 101, 103, 100, 102),
        _seq(2, 102, 103, 100, 101),
        _seq(3, 103, 106, 102, 105),  # breakout #1
        _seq(4, 105, 108, 104, 107),  # continuation (must NOT duplicate)
        _seq(5, 104, 105, 101, 102),  # re-entry inside [100, 103]
        _seq(6, 102, 107, 101, 106),  # breakout #2 after reset
    ]
    feats = {"atr_14": 2.0, "orh_15": 103.0, "orl_15": 100.0}
    setups, _ = scan_intraday_setups(bars, "NSE:NIFTY50-INDEX", "5m", cfg, feature_lookup=lambda _: feats)
    orbs = [s for s in setups if s.setup_name == "OPENING_RANGE_BREAKOUT"]
    assert len(orbs) == 2
    assert orbs[0].detected_at == bars[3].candle_close_time
    assert orbs[1].detected_at == bars[6].candle_close_time


def test_breakout_retest_enforces_lookback_session_and_invalidation() -> None:
    cfg = load_intraday_setups_config()
    day1_bos_bar = _b(datetime(2025, 11, 26, 10, 0, tzinfo=IST), 100, 105, 99, 104)
    day2_bars = [_b(datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * i), 105, 106, 103, 105) for i in range(16)]

    # 1. Two-day-old BOS must be rejected on Day 2
    old_bos = StructureEventRecord(
        "OLD_BOS", "BOS", "BULLISH", day1_bos_bar.timestamp, day1_bos_bar.candle_close_time,
        day1_bos_bar.candle_close_time, day1_bos_bar.candle_close_time, 104.0, 105.0, None, "BULLISH", "BULLISH"
    )
    setups_old, _ = scan_intraday_setups(
        day2_bars, "NSE:NIFTY50-INDEX", "5m", cfg,
        feature_lookup=lambda _: {"atr_14": 2.0},
        structure_events=[old_bos],
    )
    assert not any(s.setup_name == "BREAKOUT_RETEST" for s in setups_old)

    # 2. Same-session BOS beyond lookback_break_bars=12 must be rejected
    bos_bar = day2_bars[0]
    same_day_bos = StructureEventRecord(
        "SAME_BOS", "BOS", "BULLISH", bos_bar.timestamp, bos_bar.candle_close_time,
        bos_bar.candle_close_time, bos_bar.candle_close_time, 104.0, 105.0, None, "BULLISH", "BULLISH"
    )
    setups_late, _ = scan_intraday_setups(
        day2_bars, "NSE:NIFTY50-INDEX", "5m", cfg,
        feature_lookup=lambda _: {"atr_14": 2.0},
        structure_events=[same_day_bos],
    )
    retests = [s for s in setups_late if s.setup_name == "BREAKOUT_RETEST"]
    # Episode deduplication: at most 1 retest, and within lookback
    assert len(retests) <= 1
    if retests:
        assert retests[0].detected_at <= day2_bars[12].candle_close_time


def test_swing_rejected_when_missing_intervals_inside_window() -> None:
    cfg = load_market_structure_config().swings
    # Missing 09:20 and 09:30 -> non-consecutive 5m bars
    bars = [
        _seq(0, 100, 105, 98, 104),
        _seq(2, 104, 110, 103, 109),
        _seq(4, 109, 120, 108, 112),
        _seq(5, 112, 114, 106, 108),
        _seq(6, 108, 110, 102, 104),
    ]
    assert detect_causal_swing_at_bar(bars, 4, "5m", cfg, 5.0, None, None) == []


def test_required_data_missing_or_nan_blocks_confirmed_setup() -> None:
    cfg = load_intraday_setups_config()
    bars = [_seq(4, 103, 106, 102, 105)]  # 09:35-09:40 IST
    # Missing atr_14 -> ORB must NOT confirm
    s_missing, _ = scan_intraday_setups(
        bars, "NSE:NIFTY50-INDEX", "5m", cfg,
        feature_lookup=lambda _: {"orh_15": 103.0, "orl_15": 100.0},
    )
    assert not any(s.setup_name == "OPENING_RANGE_BREAKOUT" for s in s_missing)

    # NaN atr_14 -> ORB must NOT confirm
    s_nan, _ = scan_intraday_setups(
        bars, "NSE:NIFTY50-INDEX", "5m", cfg,
        feature_lookup=lambda _: {"orh_15": 103.0, "orl_15": 100.0, "atr_14": math.nan},
    )
    assert not any(s.setup_name == "OPENING_RANGE_BREAKOUT" for s in s_nan)


def test_session_close_1530_expires_pending_intraday_setup() -> None:
    cfg = load_intraday_setups_config()
    # Final candle 15:25-15:30 IST triggers GAP_UP_REVERSAL (PENDING_CONFIRMATION)
    final_bar = _b(datetime(2025, 11, 27, 15, 25, tzinfo=IST), 105, 106, 101, 102)
    feats = {"atr_14": 3.0, "pdc": 100.0, "day_open": 104.0, "opening_gap_pct": 4.0}
    setups, events = scan_intraday_setups(
        [final_bar], "NSE:NIFTY50-INDEX", "5m", cfg, feature_lookup=lambda _: feats
    )
    gap_ups = [s for s in setups if s.setup_name == "GAP_UP_REVERSAL"]
    assert len(gap_ups) == 1
    assert gap_ups[0].status == "EXPIRED"
    assert gap_ups[0].expired_at == final_bar.candle_close_time
    assert any(e.event_type == "EXPIRED" and e.available_at == final_bar.candle_close_time for e in events)


def test_startup_setup_config_rejects_missing_required_param() -> None:
    cfg = load_intraday_setups_config()
    raw = cfg.model_dump()
    orb_raw = {k: v for k, v in raw["setups"]["OPENING_RANGE_BREAKOUT"].items() if k != "min_break_atr"}
    bad = {**raw, "setups": {**raw["setups"], "OPENING_RANGE_BREAKOUT": orb_raw}}
    with pytest.raises(ValidationError):
        IntradaySetupsConfig(**bad)
