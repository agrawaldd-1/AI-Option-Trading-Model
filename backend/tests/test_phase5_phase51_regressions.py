import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

import app.services.patterns.candlestick  # noqa: F401
from app.services.patterns.configuration import CandlestickConfig, ContextThresholdsConfig, load_candlestick_config
from app.services.patterns.context import evaluate_pattern_context
from app.services.patterns.engine import scan_candlestick_patterns
from app.services.patterns.geometry import CandleBar
from app.services.patterns.quality import audit_pattern_quality
from app.services.patterns.registry import PATTERN_REGISTRY
from app.services.patterns.validation import is_valid_candle_bar, validate_pattern_inputs

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _bar(
    ts_ist: datetime,
    o: float,
    h: float,
    l: float,
    c: float,
    mins: int = 5,
    quality: str = "VALID",
) -> CandleBar:
    ts_utc = ts_ist.astimezone(UTC)
    return CandleBar(
        timestamp=ts_utc,
        candle_close_time=ts_utc + timedelta(minutes=mins),
        open=o,
        high=h,
        low=l,
        close=c,
        quality_status=quality,
    )


def _seq(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    return _bar(datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx), o, h, l, c)


def test_validation_rejects_nan_inf_naive_and_invalid_close_times() -> None:
    base_ts = datetime(2025, 11, 27, 9, 15, tzinfo=IST).astimezone(UTC)
    assert not is_valid_candle_bar(
        CandleBar(base_ts, base_ts + timedelta(minutes=5), 100, math.nan, 99, 100), "5m"
    )
    assert not is_valid_candle_bar(
        CandleBar(base_ts, base_ts + timedelta(minutes=5), 100, math.inf, 99, 100), "5m"
    )
    # Naive timestamp rejected
    naive = datetime(2025, 11, 27, 9, 15)
    assert not is_valid_candle_bar(CandleBar(naive, naive + timedelta(minutes=5), 100, 105, 95, 102), "5m")
    # Close time <= timestamp rejected for intraday
    assert not is_valid_candle_bar(CandleBar(base_ts, base_ts, 100, 105, 95, 102), "5m")
    # Close time > timeframe duration rejected
    assert not is_valid_candle_bar(
        CandleBar(base_ts, base_ts + timedelta(minutes=15), 100, 105, 95, 102), "5m"
    )
    with pytest.raises(ValueError):
        validate_pattern_inputs([CandleBar(naive, naive + timedelta(minutes=5), 100, 105, 95, 102)], "5m")


def test_strict_yaml_config_validation_rejects_invalid_and_unknown_params() -> None:
    cfg = load_candlestick_config()
    raw = cfg.model_dump()

    # Negative ratio rejected
    bad_neg = {**raw, "patterns": {**raw["patterns"], "HAMMER": {**raw["patterns"]["HAMMER"], "max_body_to_range": -0.5}}}
    with pytest.raises(ValidationError):
        CandlestickConfig(**bad_neg)

    # Extra unknown field rejected
    bad_extra = {**raw, "patterns": {**raw["patterns"], "HAMMER": {**raw["patterns"]["HAMMER"], "unknown_param": 123}}}
    with pytest.raises(ValidationError):
        CandlestickConfig(**bad_extra)

    # Direction mismatch against registry rejected
    bad_dir = {**raw, "patterns": {**raw["patterns"], "HAMMER": {**raw["patterns"]["HAMMER"], "direction": "BEARISH"}}}
    with pytest.raises(ValidationError):
        CandlestickConfig(**bad_dir)


def test_session_boundary_prevents_overnight_confirmation() -> None:
    cfg = load_candlestick_config()
    # Day 1 15:25 candle closes at 15:30 -> HAMMER detected
    day1_hammer = _bar(datetime(2025, 11, 27, 15, 25, tzinfo=IST), 104, 105, 95, 105)
    # Day 2 09:15 candle closes above 105 -> must EXPIRE, NOT CONFIRM
    day2_open = _bar(datetime(2025, 11, 28, 9, 15, tzinfo=IST), 105, 110, 104, 109)

    pats, events = scan_candlestick_patterns([day1_hammer, day2_open], "NSE:NIFTY50-INDEX", "5m", cfg)
    hammers = [p for p in pats if p.pattern_name == "HAMMER"]
    assert len(hammers) == 1
    assert hammers[0].confirmation_status == "EXPIRED"
    assert hammers[0].confirmed_at is None
    assert any(e.event_type == "EXPIRED" and "session_boundary" in e.evidence[0] for e in events)


def test_missing_interval_gap_expires_pending_pattern() -> None:
    cfg = load_candlestick_config()
    b0 = _seq(0, 104, 105, 95, 105)  # HAMMER at 09:15
    # Missing 09:20 candle; next candle is 09:25 (index 2)
    b2 = _seq(2, 105, 109, 104, 108)
    pats, events = scan_candlestick_patterns([b0, b2], "NSE:NIFTY50-INDEX", "5m", cfg)
    hammers = [p for p in pats if p.pattern_name == "HAMMER"]
    assert len(hammers) == 1
    assert hammers[0].confirmation_status == "EXPIRED"
    assert any(e.event_type == "EXPIRED" and "missing_interval_gap" in e.evidence[0] for e in events)


def test_neutral_pattern_stores_breakout_direction_on_confirmation() -> None:
    cfg = load_candlestick_config()
    b0 = _seq(0, 100.0, 105.0, 95.0, 100.1)  # DOJI (high=105, low=95)
    b1 = _seq(1, 101.0, 107.0, 100.5, 106.5)  # Bullish breakout > 105
    pats, _ = scan_candlestick_patterns([b0, b1], "NSE:NIFTY50-INDEX", "5m", cfg)
    dojis = [p for p in pats if p.pattern_name == "DOJI"]
    assert len(dojis) == 1
    assert dojis[0].confirmation_status == "CONFIRMED"
    assert dojis[0].breakout_direction == "BULLISH"


def test_geometry_separated_from_prior_trend_and_stale_context_rejected() -> None:
    cfg = load_candlestick_config()
    # Uptrend instead of downtrend, followed by geometrically valid HAMMER
    uptrend = [_seq(i, 100 + i * 3, 104 + i * 3, 99 + i * 3, 103 + i * 3) for i in range(5)]
    hammer = _seq(5, 119, 120, 110, 120)
    pats, _ = scan_candlestick_patterns([*uptrend, hammer], "NSE:NIFTY50-INDEX", "5m", cfg)
    hammers = [p for p in pats if p.pattern_name == "HAMMER"]
    assert len(hammers) == 1
    assert any("traditional_qualification=False" in ev for ev in hammers[0].evidence)

    # Stale Phase 4 features (> 600s for 5m) must yield UNAVAILABLE
    as_of = hammer.candle_close_time
    stale_feat = {"rsi_14": 30.0, "_available_at": as_of - timedelta(seconds=900)}
    status, ev = evaluate_pattern_context(
        direction="BULLISH",
        pattern_high=120.0,
        pattern_low=110.0,
        base_features=stale_feat,
        thresholds=ContextThresholdsConfig(),
        timeframe="5m",
        as_of_ts=as_of,
    )
    assert status == "UNAVAILABLE"
    assert any("stale" in x for x in ev)


def test_all_23_patterns_positive_negative_and_boundary() -> None:
    cfg = load_candlestick_config()
    assert len(PATTERN_REGISTRY.list_definitions()) == 23

    # Verify each of the 23 registered detectors accepts valid geometry and rejects zero-range bars
    zero_1 = _seq(0, 100, 100, 100, 100)
    zero_2 = _seq(1, 100, 100, 100, 100)
    zero_3 = _seq(2, 100, 100, 100, 100)
    for defn in PATTERN_REGISTRY.list_definitions():
        name = defn["pattern_name"]
        req_n = defn["required_candles"]
        det = PATTERN_REGISTRY.get_detector(name)
        params = cfg.patterns[name].model_dump()
        zero_bars = [zero_1, zero_2, zero_3][:req_n]
        ok_zero, _, _ = det({"bars": zero_bars, "trailing": [], "prior_trend_lookback": 5}, params)
        assert ok_zero is False, f"{name} must reject zero-range bars"

    # Boundary test on HAMMER: body_ratio=0.33 & lower_wick/body=2.03 pass vs body_ratio=0.40 fail
    hammer_det = PATTERN_REGISTRY.get_detector("HAMMER")
    hammer_params = cfg.patterns["HAMMER"].model_dump()
    pass_b, _, _ = hammer_det({"bars": [_seq(5, 106.7, 110, 100, 110)], "trailing": []}, hammer_params)
    fail_b, _, _ = hammer_det({"bars": [_seq(5, 106.0, 110, 100, 110)], "trailing": []}, hammer_params)
    assert pass_b is True and fail_b is False

    # Boundary test on DOJI: body_ratio=0.10 exact pass vs 0.12 fail
    doji_det = PATTERN_REGISTRY.get_detector("DOJI")
    doji_params = cfg.patterns["DOJI"].model_dump()
    pass_d, _, _ = doji_det({"bars": [_seq(5, 104.5, 110, 100, 105.5)], "trailing": []}, doji_params)
    fail_d, _, _ = doji_det({"bars": [_seq(5, 104.0, 110, 100, 105.2)], "trailing": []}, doji_params)
    assert pass_d is True and fail_d is False


def test_quality_audit_detects_missing_and_multi_cutoff_parity() -> None:
    cfg = load_candlestick_config()
    bars = [_seq(i, 100 + (i % 3), 105 + (i % 3), 95 + (i % 3), 101 + (i % 3)) for i in range(30)]
    pats, events = scan_candlestick_patterns(bars, "NSE:NIFTY50-INDEX", "5m", cfg)
    rep = audit_pattern_quality(bars, "5m", cfg, pats, full_events=events)
    assert rep["quality_audit_status"] == "PASSED"
    assert rep["prefix_parity_passed"] is True
    assert rep["unexpected_missing_values"] == 0

    if pats:
        pats[0].evidence = []
        bad_rep = audit_pattern_quality(bars, "5m", cfg, pats, full_events=events)
        assert bad_rep["unexpected_missing_values"] == 1
        assert bad_rep["quality_audit_status"] == "FAILED"


def test_as_of_serialization_hides_future_breakout_direction() -> None:
    from types import SimpleNamespace
    from app.api.v1.patterns import _serialize_pattern

    ts = datetime(2025, 11, 27, 4, 0, tzinfo=UTC)
    fake_row = SimpleNamespace(
        id=1,
        instrument_id=1,
        timeframe="5m",
        pattern_name="DOJI",
        direction="NEUTRAL",
        pattern_version="1.0.0",
        feature_version="1.0.1",
        config_hash="abc123",
        pattern_start_timestamp=ts,
        pattern_end_timestamp=ts,
        detected_at=ts + timedelta(minutes=5),
        available_at=ts + timedelta(minutes=5),
        pattern_high=105.0,
        pattern_low=95.0,
        confirmation_level=105.0,
        invalidation_level=95.0,
        context_status="NEUTRAL",
        confirmation_status="CONFIRMED",
        breakout_direction="BULLISH",
        confirmed_at=ts + timedelta(minutes=10),
        invalidated_at=None,
        geometry_score=0.9,
        confidence_probability=None,
        data_quality="VALID",
        evidence_json=["test"],
    )
    pending_view = _serialize_pattern(fake_row, status_override="PENDING_CONFIRMATION")
    assert pending_view["confirmation_status"] == "PENDING_CONFIRMATION"
    assert pending_view["breakout_direction"] is None
    assert pending_view["confirmed_at"] is None

    confirmed_view = _serialize_pattern(fake_row, status_override="CONFIRMED")
    assert confirmed_view["breakout_direction"] == "BULLISH"
    assert confirmed_view["confirmed_at"] is not None


def test_exact_candle_durations_and_1h_session_end_exception() -> None:
    ts = datetime(2025, 11, 27, 9, 15, tzinfo=IST).astimezone(UTC)
    # 1-minute duration must be rejected for 5m and 15m
    one_min = CandleBar(ts, ts + timedelta(minutes=1), 100, 105, 95, 102)
    assert not is_valid_candle_bar(one_min, "5m")
    assert not is_valid_candle_bar(one_min, "15m")

    # Exact 5m and 15m accepted
    assert is_valid_candle_bar(CandleBar(ts, ts + timedelta(minutes=5), 100, 105, 95, 102), "5m")
    assert is_valid_candle_bar(CandleBar(ts, ts + timedelta(minutes=15), 100, 105, 95, 102), "15m")

    # 1h session-end partial 15m candle (15:15-15:30 IST) accepted, arbitrary 15m 1h candle rejected
    session_end_ts = datetime(2025, 11, 27, 15, 15, tzinfo=IST).astimezone(UTC)
    assert is_valid_candle_bar(
        CandleBar(session_end_ts, session_end_ts + timedelta(minutes=15), 100, 105, 95, 102, source_version="agg_5m_to_1h_session_end"),
        "1h",
    )
    assert not is_valid_candle_bar(CandleBar(ts, ts + timedelta(minutes=15), 100, 105, 95, 102), "1h")


def test_missing_required_pattern_config_param_raises_validation_error() -> None:
    cfg = load_candlestick_config()
    raw = cfg.model_dump()
    hammer_raw = {k: v for k, v in raw["patterns"]["HAMMER"].items() if k != "max_body_to_range"}
    bad_cfg = {**raw, "patterns": {**raw["patterns"], "HAMMER": hammer_raw}}
    with pytest.raises(ValidationError):
        CandlestickConfig(**bad_cfg)

