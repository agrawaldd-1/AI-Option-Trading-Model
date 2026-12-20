from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

import app.services.strategies.evaluators  # noqa: F401
from app.services.patterns.geometry import IST, CandleBar
from app.services.strategies.configuration import KNOWN_STRATEGIES, StrategiesConfig, load_strategies_config
from app.services.strategies.conflict_resolution import resolve_strategy_conflicts
from app.services.strategies.data_quality_filters import check_mandatory_quality_gates
from app.services.strategies.engine import scan_strategy_signals
from app.services.strategies.entry_confirmation import check_5m_entry_confirmation
from app.services.strategies.lifecycle import update_signal_lifecycle
from app.services.strategies.multi_timeframe_trend import evaluate_timeframe_bias
from app.services.strategies.registry import STRATEGY_REGISTRY
from app.services.strategies.schemas import ResearchSignalRecord, StrategyCandidate


def _make_bar(
    ist_hour: int,
    ist_minute: int,
    o: float,
    h: float,
    l: float,
    c: float,
    day: int = 10,
    vol: float = 1000.0,
) -> CandleBar:
    ts_ist = datetime(2025, 1, day, ist_hour, ist_minute, tzinfo=IST)
    ts_utc = ts_ist.astimezone(timezone.utc)
    return CandleBar(
        timestamp=ts_utc,
        candle_close_time=ts_utc + timedelta(minutes=5),
        open=o,
        high=h,
        low=l,
        close=c,
        volume=vol,
    )


def test_strategy_config_and_registry_have_all_nine_strategies() -> None:
    cfg = load_strategies_config()
    assert cfg.version == "1.0.2"
    assert set(cfg.strategies.keys()) == KNOWN_STRATEGIES
    defs = {d["strategy_name"] for d in STRATEGY_REGISTRY.list_definitions()}
    assert defs == KNOWN_STRATEGIES

    raw = cfg.model_dump()
    raw["strategies"]["UNKNOWN_FAKE_STRATEGY"] = {
        "enabled": True,
        "category": "FAKE",
        "setup_types": [],
        "require_htf_alignment": True,
        "require_5m_confirmation": True,
        "min_setup_quality": 0.5,
    }
    with pytest.raises(ValidationError):
        StrategiesConfig(**raw)


def test_multi_timeframe_trend_and_quality_gates() -> None:
    bias, ev = evaluate_timeframe_bias(
        {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        "BULLISH",
    )
    assert bias == "BULLISH"
    assert "indicator_family=BULLISH(ema_ribbon+supertrend)" in ev

    bias_bear, _ = evaluate_timeframe_bias(
        {"ema_ribbon_alignment": "BEARISH", "supertrend_direction": -1},
        "BEARISH",
    )
    assert bias_bear == "BEARISH"

    bias_unc, _ = evaluate_timeframe_bias(None, "UNCERTAIN")
    assert bias_unc == "UNCERTAIN"

    cfg = load_strategies_config()
    valid_bar = _make_bar(10, 0, 24000.0, 24020.0, 23990.0, 24015.0)
    passed, reasons = check_mandatory_quality_gates(
        bar=valid_bar,
        timeframe="5m",
        daily_features={"ema_ribbon_alignment": "BULLISH"},
        htf_features={"ema_ribbon_alignment": "BULLISH"},
        features_5m={"ema_ribbon_alignment": "BULLISH"},
        market_context={"as_of": valid_bar.candle_close_time, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
        gates=cfg.quality_gates,
        as_of=valid_bar.candle_close_time,
    )
    assert passed is True
    assert reasons == []

    passed_ext, reasons_ext = check_mandatory_quality_gates(
        bar=valid_bar,
        timeframe="5m",
        daily_features={"ema_ribbon_alignment": "BULLISH"},
        htf_features={"ema_ribbon_alignment": "BULLISH"},
        features_5m={"ema_ribbon_alignment": "BULLISH"},
        market_context={"as_of": valid_bar.candle_close_time, "volatility_regime": "EXTREME_VOLATILITY", "event_risk": "CRITICAL"},
        gates=cfg.quality_gates,
        as_of=valid_bar.candle_close_time,
    )
    assert passed_ext is False
    assert "BLOCKED_EXTREME_VOLATILITY" in reasons_ext
    assert "BLOCKED_CRITICAL_EVENT_RISK" in reasons_ext

    bad_bar = CandleBar(
        timestamp=valid_bar.timestamp,
        candle_close_time=valid_bar.candle_close_time,
        open=24000.0,
        high=23990.0,  # invalid high < open
        low=23980.0,
        close=23995.0,
        volume=100.0,
    )
    passed_bad, reasons_bad = check_mandatory_quality_gates(
        bar=bad_bar,
        timeframe="5m",
        daily_features={"ema_ribbon_alignment": "BULLISH"},
        htf_features={"ema_ribbon_alignment": "BULLISH"},
        features_5m={"ema_ribbon_alignment": "BULLISH"},
        market_context=None,
        gates=cfg.quality_gates,
    )
    assert passed_bad is False
    assert "INVALID_PRICE_BAR" in reasons_bad


def test_5m_entry_confirmation_and_conflict_resolution() -> None:
    bull_bar = _make_bar(10, 5, 24000.0, 24030.0, 23995.0, 24025.0)
    ok, ev = check_5m_entry_confirmation(
        bull_bar,
        "BULLISH",
        features_5m={"ema_ribbon_alignment": "BULLISH"},
    )
    assert ok is True
    assert "5m_bullish_close" in ev

    opp_ok, opp_reasons = check_5m_entry_confirmation(
        bull_bar,
        "BULLISH",
        features_5m={"ema_ribbon_alignment": "BEARISH"},
    )
    assert opp_ok is False
    assert "5M_EMA_RIBBON_OPPOSES_BULLISH" in opp_reasons

    c_bull = StrategyCandidate(
        strategy_name="OPENING_RANGE_BREAKOUT",
        direction="BULLISH",
        decision="BUY_CE",
        quality_score=0.8,
    )
    c_bear = StrategyCandidate(
        strategy_name="PDH_PDL_BREAKOUT",
        direction="BEARISH",
        decision="BUY_PE",
        quality_score=0.7,
    )
    dec, winner, reasons = resolve_strategy_conflicts([c_bull, c_bear])
    assert dec == "NO_TRADE"
    assert winner is None
    assert any("CONFLICTING_BULLISH_AND_BEARISH_CANDIDATES" in r for r in reasons)

    c_bull_2 = StrategyCandidate(
        strategy_name="TREND_PULLBACK",
        direction="BULLISH",
        decision="BUY_CE",
        quality_score=0.9,
    )
    dec2, winner2, reasons2 = resolve_strategy_conflicts([c_bull, c_bull_2])
    assert dec2 == "BUY_CE"
    assert winner2 is not None
    assert winner2.strategy_name == "TREND_PULLBACK"
    assert reasons2 == []


def test_signal_lifecycle_expiry_at_session_close_and_ttl() -> None:
    bar0 = _make_bar(15, 15, 24000.0, 24020.0, 23990.0, 24015.0)
    sig = ResearchSignalRecord(
        signal_uid="sig-test-1",
        strategy_name="OPENING_RANGE_BREAKOUT",
        underlying="NIFTY",
        timeframe="5m",
        decision="BUY_CE",
        lifecycle_status="ACTIVE",
        signal_timestamp=bar0.timestamp,
        available_at=bar0.candle_close_time,
        generated_bar_index=0,
        ttl_bars=6,
    )
    bar_close = _make_bar(15, 25, 24015.0, 24025.0, 24010.0, 24020.0)  # closes 15:30 IST
    ev = update_signal_lifecycle(sig, bar_close, 2)
    assert ev is not None
    assert sig.lifecycle_status == "EXPIRED"
    assert ev["reason"] == "session_close_1530_ist"

    bar_morning = _make_bar(10, 0, 24000.0, 24010.0, 23995.0, 24005.0)
    sig2 = ResearchSignalRecord(
        signal_uid="sig-test-2",
        strategy_name="TREND_PULLBACK",
        underlying="NIFTY",
        timeframe="5m",
        decision="BUY_CE",
        lifecycle_status="ACTIVE",
        signal_timestamp=bar_morning.timestamp,
        available_at=bar_morning.candle_close_time,
        generated_bar_index=0,
        ttl_bars=2,
    )
    bar_later = _make_bar(10, 10, 24005.0, 24015.0, 24000.0, 24010.0)
    ev2 = update_signal_lifecycle(sig2, bar_later, 2)
    assert ev2 is not None
    assert sig2.lifecycle_status == "EXPIRED"
    assert ev2["reason"] == "ttl_expired_after_2_bars"


def test_engine_generates_buy_ce_and_respects_cooldown() -> None:
    cfg = load_strategies_config()
    bars = [
        _make_bar(9, 45, 24000.0, 24030.0, 23995.0, 24025.0),
        _make_bar(9, 50, 24025.0, 24045.0, 24020.0, 24040.0),
    ]
    signals, _ = scan_strategy_signals(
        bars_5m=bars,
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        daily_structure_fn=lambda _: "BULLISH",
        htf_structure_fn=lambda _: "BULLISH",
        setups_fn=lambda _: [
            {
                "id": 101,
                "setup_type": "OPENING_RANGE_BREAKOUT",
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "quality_score": 0.85,
            }
        ],
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )
    assert len(signals) == 1
    assert signals[0].decision == "BUY_CE"
    assert signals[0].strategy_name == "OPENING_RANGE_BREAKOUT"
    assert signals[0].execution_authorized is False
    assert signals[0].confidence_probability is None
