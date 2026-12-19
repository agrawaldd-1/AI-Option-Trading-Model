import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.services.chart_patterns.base import ChartAnchorRecord, ChartBoundaryRecord, ChartPatternResult
from app.services.chart_patterns.configuration import ChartPatternsConfig, load_chart_patterns_config
from app.services.chart_patterns.confirmation import evaluate_confirmation_and_retest
from app.services.chart_patterns.engine import scan_chart_patterns
from app.services.chart_patterns.lifecycle import update_chart_pattern_lifecycle
from app.services.chart_patterns.quality import audit_chart_pattern_quality
from app.services.chart_patterns.registry import CHART_PATTERN_REGISTRY
from app.services.chart_patterns.swing_sequences import validate_swing_span
from app.services.market_structure.base import SwingPointRecord
from app.services.patterns.geometry import CandleBar

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b15(day_ts: datetime, slot: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (day_ts + timedelta(minutes=15 * slot)).astimezone(UTC)
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=15), open=o, high=h, low=l, close=c)


def _b1h(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    day_offset, slot = divmod(idx, 7)
    d = datetime(2025, 11, 24, 9, 15, tzinfo=IST)
    days_added = 0
    while days_added < day_offset:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days_added += 1
    ts = (d + timedelta(hours=slot)).astimezone(UTC)
    close_m = 15 if slot == 6 else 60
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=close_m), open=o, high=h, low=l, close=c)


def _sw(uid: str, stype: str, price: float, idx: int, bars: list[CandleBar]) -> SwingPointRecord:
    return SwingPointRecord(uid, stype, price, bars[idx].timestamp, idx, bars[idx + 2].candle_close_time, bars[idx + 2].candle_close_time, 1.0)


def test_neutral_bearish_breakout_records_lower_boundary_and_retest() -> None:
    d0 = datetime(2025, 11, 24, 9, 15, tzinfo=IST)
    bars = [_b15(d0, i, 105, 106, 104, 105) for i in range(10)]
    pat = ChartPatternResult(
        pattern_uid="NEUTRAL_RECT_1",
        pattern_type="RECTANGLE",
        category="CONTINUATION",
        instrument="NSE:NIFTY50-INDEX",
        timeframe="15m",
        direction_hypothesis="NEUTRAL",
        status="PENDING_CONFIRMATION",
        formation_start=bars[0].timestamp,
        formation_end=bars[3].timestamp,
        detected_at=bars[3].candle_close_time,
        available_at=bars[3].candle_close_time,
        reference_boundary=110.0,
        invalidation_level=100.0,
        boundaries=[
            ChartBoundaryRecord("RESISTANCE", 0.0, 110.0, 0, 3, 110.0, 110.0, touches=2),
            ChartBoundaryRecord("SUPPORT", 0.0, 100.0, 0, 3, 100.0, 100.0, touches=2),
        ],
        detected_bar_index=3,
        confirmation_window=10,
        retest_window=5,
    )
    # Bearish breakout below 100 - 0.4 = 99.6
    bars[4] = _b15(d0, 4, 101, 101.5, 98.5, 99.0)
    ev1 = update_chart_pattern_lifecycle(pat, bars[4], 4, atr=4.0, buffer_atr=0.1, session_policy="allow_multi_session_with_age_cap")
    assert ev1 is not None and ev1.event_type == "CONFIRMED"
    assert pat.breakout_direction == "BEARISH"
    assert pat.reference_boundary == 100.0
    assert pat.invalidation_level == 110.0

    # Recovery inside range toward 105 (above 100) must NOT confirm retest
    bars[5] = _b15(d0, 5, 99.0, 106.0, 99.0, 105.0)
    ev_inside = update_chart_pattern_lifecycle(pat, bars[5], 5, atr=4.0, buffer_atr=0.1, session_policy="allow_multi_session_with_age_cap")
    assert ev_inside is None
    assert pat.retest_status == "RETEST_PENDING"

    # Valid retest near broken 100 and close below 100 -> RETEST_CONFIRMED
    bars[6] = _b15(d0, 6, 99.0, 100.2, 98.0, 98.8)
    ev_ret = update_chart_pattern_lifecycle(pat, bars[6], 6, atr=4.0, buffer_atr=0.1, session_policy="allow_multi_session_with_age_cap")
    assert ev_ret is not None and ev_ret.event_type == "RETEST_CONFIRMED"
    assert pat.retest_status == "RETEST_CONFIRMED"


def test_converging_triangle_expires_when_apex_crossed() -> None:
    d0 = datetime(2025, 11, 24, 9, 15, tzinfo=IST)
    bars = [_b15(d0, i, 102, 103, 101, 102) for i in range(12)]
    pat = ChartPatternResult(
        pattern_uid="SYM_TRI_APEX",
        pattern_type="SYMMETRICAL_TRIANGLE",
        category="CONTINUATION",
        instrument="NSE:NIFTY50-INDEX",
        timeframe="15m",
        direction_hypothesis="NEUTRAL",
        status="PENDING_CONFIRMATION",
        formation_start=bars[0].timestamp,
        formation_end=bars[4].timestamp,
        detected_at=bars[4].candle_close_time,
        available_at=bars[4].candle_close_time,
        reference_boundary=104.0,
        invalidation_level=100.0,
        boundaries=[
            # At bar 4: upper=104, lower=100; at bar 6: upper=100, lower=104 (crossed!)
            ChartBoundaryRecord("UPPER_TRENDLINE", -2.0, 112.0, 0, 4, 112.0, 104.0, touches=2),
            ChartBoundaryRecord("LOWER_TRENDLINE", 2.0, 92.0, 0, 4, 92.0, 100.0, touches=2),
        ],
        detected_bar_index=4,
        confirmation_window=10,
        retest_window=5,
    )
    ev = update_chart_pattern_lifecycle(pat, bars[6], 6, atr=2.0, buffer_atr=0.1, session_policy="allow_multi_session_with_age_cap")
    assert ev is not None and ev.event_type == "EXPIRED"
    assert pat.status == "EXPIRED"


def test_missing_or_invalid_atr_blocks_confirmation() -> None:
    d0 = datetime(2025, 11, 24, 9, 15, tzinfo=IST)
    bars = [_b15(d0, i, 105, 106, 104, 105) for i in range(6)]
    pat = ChartPatternResult(
        pattern_uid="NO_ATR",
        pattern_type="DOUBLE_TOP",
        category="REVERSAL",
        instrument="NSE:NIFTY50-INDEX",
        timeframe="15m",
        direction_hypothesis="BEARISH",
        status="PENDING_CONFIRMATION",
        formation_start=bars[0].timestamp,
        formation_end=bars[2].timestamp,
        detected_at=bars[2].candle_close_time,
        available_at=bars[2].candle_close_time,
        reference_boundary=100.0,
        invalidation_level=110.0,
        detected_bar_index=2,
    )
    bars[3] = _b15(d0, 3, 100, 100.5, 95, 96)
    assert evaluate_confirmation_and_retest(pat, bars[3], 3, atr=None, buffer_atr=0.1) is None
    assert evaluate_confirmation_and_retest(pat, bars[3], 3, atr=0.0, buffer_atr=0.1) is None
    assert evaluate_confirmation_and_retest(pat, bars[3], 3, atr=float("nan"), buffer_atr=0.1) is None
    assert pat.status == "PENDING_CONFIRMATION"


def test_calendar_aware_continuity_rejects_missing_intraday_bar_and_allows_overnight() -> None:
    d1 = datetime(2025, 11, 24, 9, 15, tzinfo=IST)  # Monday
    d2 = datetime(2025, 11, 25, 9, 15, tzinfo=IST)  # Tuesday
    # Missing slot 1 on d1 -> must reject even under allow_multi_session_with_age_cap
    gapped = [_b15(d1, 0, 100, 102, 99, 101), _b15(d1, 2, 101, 103, 100, 102), _b15(d1, 3, 102, 104, 101, 103)]
    assert validate_swing_span(gapped, 0, 2, "15m", 2, 20, "allow_multi_session_with_age_cap") is False

    # Legitimate overnight transition: 15:15 (slot 24) on d1 -> 09:15 (slot 0) on d2
    overnight = [_b15(d1, 23, 100, 102, 99, 101), _b15(d1, 24, 101, 103, 100, 102), _b15(d2, 0, 102, 104, 101, 103)]
    assert validate_swing_span(overnight, 0, 2, "15m", 2, 20, "allow_multi_session_with_age_cap") is True
    assert validate_swing_span(overnight, 0, 2, "15m", 2, 20, "strict_same_session") is False

    # 1h partial 15:15 candle (slot 6) -> next day 09:15 (slot 7)
    bars_1h = [_b1h(5, 100, 102, 99, 101), _b1h(6, 101, 103, 100, 102), _b1h(7, 102, 104, 101, 103)]
    assert validate_swing_span(bars_1h, 0, 2, "1h", 2, 20, "allow_multi_session_with_age_cap") is True


def test_retest_window_expiration_and_session_close_expiration() -> None:
    d0 = datetime(2025, 11, 24, 9, 15, tzinfo=IST)
    bars = [_b15(d0, i, 105, 106, 104, 105) for i in range(25)]
    pat = ChartPatternResult(
        pattern_uid="RETEST_EXP",
        pattern_type="DOUBLE_TOP",
        category="REVERSAL",
        instrument="NSE:NIFTY50-INDEX",
        timeframe="15m",
        direction_hypothesis="BEARISH",
        status="CONFIRMED",
        formation_start=bars[0].timestamp,
        formation_end=bars[2].timestamp,
        detected_at=bars[2].candle_close_time,
        available_at=bars[2].candle_close_time,
        confirmed_at=bars[3].candle_close_time,
        breakout_timestamp=bars[3].candle_close_time,
        breakout_direction="BEARISH",
        retest_status="RETEST_PENDING",
        reference_boundary=100.0,
        invalidation_level=110.0,
        detected_bar_index=2,
        confirmed_bar_index=3,
        retest_window=2,
    )
    ev = update_chart_pattern_lifecycle(pat, bars[6], 6, atr=4.0, buffer_atr=0.1, session_policy="allow_multi_session_with_age_cap")
    assert ev is not None and ev.event_type == "RETEST_EXPIRED"
    assert pat.retest_status == "RETEST_EXPIRED"

    # Session close at 15:30 IST (slot 24 close = 15:30 IST) expires pending intraday pattern under strict_same_session
    pending_pat = ChartPatternResult(
        pattern_uid="SESS_CLOSE",
        pattern_type="DOUBLE_TOP",
        category="REVERSAL",
        instrument="NSE:NIFTY50-INDEX",
        timeframe="15m",
        direction_hypothesis="BEARISH",
        status="PENDING_CONFIRMATION",
        formation_start=bars[20].timestamp,
        formation_end=bars[22].timestamp,
        detected_at=bars[22].candle_close_time,
        available_at=bars[22].candle_close_time,
        reference_boundary=100.0,
        invalidation_level=110.0,
        detected_bar_index=22,
        confirmation_window=10,
    )
    ev_sc = update_chart_pattern_lifecycle(pending_pat, bars[24], 24, atr=4.0, buffer_atr=0.1, session_policy="strict_same_session")
    assert ev_sc is not None and ev_sc.event_type == "EXPIRED"
    assert pending_pat.status == "EXPIRED"


def test_stale_candidate_before_available_at_is_rejected() -> None:
    cfg = load_chart_patterns_config()
    d0 = datetime(2025, 11, 24, 9, 15, tzinfo=IST)
    bars = [_b15(d0, i, 112, 114, 111, 112) for i in range(20)]
    bars[0] = _b15(d0, 0, 90, 92, 88, 91)
    # Bar 16 already broke below neckline 110 before H2 available_at at bar 17
    bars[16] = _b15(d0, 16, 110, 111, 105, 106)
    swings = [
        SwingPointRecord("H1", "SWING_HIGH", 120.0, bars[5].timestamp, 5, bars[7].candle_close_time, bars[7].candle_close_time, 1.0),
        SwingPointRecord("L1", "SWING_LOW", 110.0, bars[10].timestamp, 10, bars[12].candle_close_time, bars[12].candle_close_time, 1.0),
        SwingPointRecord("H2", "SWING_HIGH", 119.8, bars[15].timestamp, 15, bars[17].candle_close_time, bars[17].candle_close_time, 1.0),
    ]
    pats, _ = scan_chart_patterns(bars, swings, "NSE:NIFTY50-INDEX", "15m", cfg, feature_lookup=lambda _: {"atr_14": 4.0})
    assert [p for p in pats if p.pattern_type == "DOUBLE_TOP"] == []


def test_required_chart_pattern_params_validation() -> None:
    cfg = load_chart_patterns_config()
    raw = cfg.model_dump()
    raw["patterns"]["DOUBLE_TOP"]["peak_equality_tolerance_pct"] = None
    with pytest.raises(ValidationError):
        ChartPatternsConfig(**raw)

    raw2 = cfg.model_dump()
    raw2["patterns"]["UNKNOWN_PATTERN"] = raw2["patterns"]["DOUBLE_TOP"]
    with pytest.raises(ValidationError):
        ChartPatternsConfig(**raw2)


def test_bear_flag_rounding_bottom_and_cup_handle_positive_and_negative() -> None:
    cfg = load_chart_patterns_config()
    d0 = datetime(2025, 11, 24, 9, 15, tzinfo=IST)

    # BEAR_FLAG positive & negative
    bf_bars = [_b15(d0, i, 120, 121, 119, 120) for i in range(18)]
    for i in range(6):
        p = 120.0 - i * 3.0
        bf_bars[i] = _b15(d0, i, p + 1, p + 2, p - 1, p)
    for j, i in enumerate(range(6, 12)):
        p = 105.0 + j * 0.4
        bf_bars[i] = _b15(d0, i, p - 0.5, p + 1.0, p - 1.0, p)
    res_bf = CHART_PATTERN_REGISTRY.get_detector("BEAR_FLAG")(
        {"bars": bf_bars, "bar_idx": 11, "swings": [], "timeframe": "15m", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["BEAR_FLAG"].model_dump(),
    )
    assert res_bf is not None and res_bf["direction_hypothesis"] == "BEARISH"
    # Negative: flat market -> no bear flag
    flat_bars = [_b15(d0, i, 100, 101, 99, 100) for i in range(18)]
    assert CHART_PATTERN_REGISTRY.get_detector("BEAR_FLAG")(
        {"bars": flat_bars, "bar_idx": 11, "swings": [], "timeframe": "15m", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["BEAR_FLAG"].model_dump(),
    ) is None

    # ROUNDING_BOTTOM positive & negative (1h)
    rb_bars = [_b1h(i, 100.0 + ((i - 15) ** 2) * 0.1, 102.0 + ((i - 15) ** 2) * 0.1, 98.0 + ((i - 15) ** 2) * 0.1, 100.0 + ((i - 15) ** 2) * 0.1) for i in range(30)]
    rb_sw = [_sw(f"RB{k}", "SWING_LOW", rb_bars[k].low, k, rb_bars) for k in (2, 7, 15, 22, 26)]
    res_rb = CHART_PATTERN_REGISTRY.get_detector("ROUNDING_BOTTOM")(
        {"bars": rb_bars, "bar_idx": 28, "swings": rb_sw, "timeframe": "1h", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["ROUNDING_BOTTOM"].model_dump(),
    )
    assert res_rb is not None and res_rb["direction_hypothesis"] == "BULLISH"
    # Negative: downward concave curve is not rounding bottom
    rt_bars = [_b1h(i, 130.0 - ((i - 15) ** 2) * 0.1, 132.0 - ((i - 15) ** 2) * 0.1, 128.0 - ((i - 15) ** 2) * 0.1, 130.0 - ((i - 15) ** 2) * 0.1) for i in range(30)]
    rt_sw = [_sw(f"RT{k}", "SWING_LOW", rt_bars[k].low, k, rt_bars) for k in (2, 7, 15, 22, 26)]
    assert CHART_PATTERN_REGISTRY.get_detector("ROUNDING_BOTTOM")(
        {"bars": rt_bars, "bar_idx": 28, "swings": rt_sw, "timeframe": "1h", "atr": 4.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["ROUNDING_BOTTOM"].model_dump(),
    ) is None

    # CUP_AND_HANDLE positive & negative (requires handle strictly after right-rim confirmation)
    cup_bars = []
    for i in range(34):
        if i <= 22:
            c = 120.0 - 15.0 * math.sin(math.pi * (i - 2) / 20.0) if 2 <= i <= 22 else 120.0
        else:
            c = 117.0
        cup_bars.append(_b1h(i, c, c + 1.0, c - 1.0, c))
    cup_sw = [
        _sw("S0", "SWING_LOW", 112.0, 0, cup_bars),
        _sw("RL", "SWING_HIGH", 120.0, 2, cup_bars),
        _sw("SL1", "SWING_LOW", 109.0, 7, cup_bars),
        _sw("CB", "SWING_LOW", 105.0, 12, cup_bars),
        _sw("RR", "SWING_HIGH", 119.8, 22, cup_bars),
    ]
    res_ch = CHART_PATTERN_REGISTRY.get_detector("CUP_AND_HANDLE")(
        {"bars": cup_bars, "bar_idx": 26, "swings": cup_sw, "timeframe": "1h", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["CUP_AND_HANDLE"].model_dump(),
    )
    assert res_ch is not None and res_ch["direction_hypothesis"] == "BULLISH"
    # Negative: bar_idx=23 is before right-rim confirmation (bars[24].candle_close_time)
    assert CHART_PATTERN_REGISTRY.get_detector("CUP_AND_HANDLE")(
        {"bars": cup_bars, "bar_idx": 23, "swings": cup_sw, "timeframe": "1h", "atr": 3.0, "session_policy": "allow_multi_session_with_age_cap"},
        cfg.patterns["CUP_AND_HANDLE"].model_dump(),
    ) is None
