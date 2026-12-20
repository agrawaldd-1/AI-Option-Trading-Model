from datetime import datetime, timedelta, timezone

from app.services.patterns.geometry import IST, CandleBar
from app.services.strategies.configuration import load_strategies_config
from app.services.strategies.engine import scan_strategy_signals
from app.services.strategies.quality import audit_strategy_quality
from app.services.strategies.schemas import DecisionLedgerRecord


def _bar(day: int, hh: int, mm: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts_ist = datetime(2025, 3, day, hh, mm, tzinfo=IST)
    ts_utc = ts_ist.astimezone(timezone.utc)
    return CandleBar(
        timestamp=ts_utc,
        candle_close_time=ts_utc + timedelta(minutes=5),
        open=o,
        high=h,
        low=l,
        close=c,
        volume=1200.0,
    )


def test_one_unchanged_setup_across_20_candles_emits_at_most_one_signal() -> None:
    cfg = load_strategies_config()
    bars = [
        _bar(10, 9 + (30 + 5 * k) // 60, (30 + 5 * k) % 60, 24000.0, 24030.0, 23995.0, 24025.0)
        for k in range(20)
    ]
    ledger: list[DecisionLedgerRecord] = []
    sigs, _ = scan_strategy_signals(
        bars_5m=bars,
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        daily_structure_fn=lambda _: "BULLISH",
        htf_structure_fn=lambda _: "BULLISH",
        setups_fn=lambda _: [
            {
                "id": 777,
                "setup_type": "OPENING_RANGE_BREAKOUT",
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "quality_score": 0.8,
                "invalidation_level": 23950.0,
                "timeframe": "15m",
            }
        ],
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
        ledger_out=ledger,
    )
    assert len(sigs) == 1
    assert sigs[0].source_episode_key == "setup:777"
    assert len(ledger) == 20
    audit = audit_strategy_quality(sigs, ledger, processed_bars=20)
    assert audit["quality_audit_status"] == "PASSED"
    assert audit["duplicate_source_episodes"] == 0
    assert audit["duplicate_episode_suppressions"] > 0
    assert audit["buy_ce_count"] + audit["buy_pe_count"] + audit["no_trade_count"] == 20


def test_missing_or_uncertain_htf_context_blocks_directional_signal() -> None:
    cfg = load_strategies_config()
    bars = [_bar(10, 10, 0, 24000.0, 24030.0, 23995.0, 24025.0)]
    ledger: list[DecisionLedgerRecord] = []
    sigs, _ = scan_strategy_signals(
        bars_5m=bars,
        config=cfg,
        daily_features_fn=lambda _: None,
        htf_features_fn=lambda _: None,
        features_5m_fn=lambda _: None,
        setups_fn=lambda _: [
            {
                "id": 888,
                "setup_type": "OPENING_RANGE_BREAKOUT",
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "quality_score": 0.9,
            }
        ],
        market_context_fn=lambda _: None,
        ledger_out=ledger,
    )
    assert sigs == []
    assert len(ledger) == 1
    assert ledger[0].decision == "NO_TRADE"
    assert "MISSING_DAILY_CONTEXT" in ledger[0].rejection_reasons
    assert "MISSING_1H_CONTEXT" in ledger[0].rejection_reasons
    assert "MISSING_5M_FEATURES" in ledger[0].rejection_reasons


def test_same_strategy_opposing_setups_resolve_to_no_trade() -> None:
    cfg = load_strategies_config()
    bars = [_bar(10, 10, 15, 24000.0, 24030.0, 23995.0, 24025.0)]
    ledger: list[DecisionLedgerRecord] = []
    sigs, _ = scan_strategy_signals(
        bars_5m=bars,
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "NEUTRAL"},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "NEUTRAL"},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "NEUTRAL"},
        daily_structure_fn=lambda _: "SIDEWAYS",
        htf_structure_fn=lambda _: "SIDEWAYS",
        setups_fn=lambda _: [
            {
                "id": 901,
                "setup_type": "FALSE_BREAKOUT",
                "direction": "BULLISH",
                "status": "CONFIRMED",
                "quality_score": 0.6,
            },
            {
                "id": 902,
                "setup_type": "FALSE_BREAKOUT",
                "direction": "BEARISH",
                "status": "CONFIRMED",
                "quality_score": 0.95,
            },
        ],
        candlestick_5m_fn=lambda _: [
            {"pattern_name": "DOJI", "direction": "BEARISH", "confirmation_status": "CONFIRMED"}
        ],
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
        ledger_out=ledger,
    )
    assert sigs == []
    assert ledger[0].decision == "NO_TRADE"
    assert any("CONFLICTING_BULLISH_AND_BEARISH_CANDIDATES" in r for r in ledger[0].rejection_reasons)


def test_session_close_blocks_new_signals_and_missing_final_candle_expires_active() -> None:
    cfg = load_strategies_config()
    bar_morning = _bar(10, 10, 0, 24000.0, 24030.0, 23995.0, 24025.0)
    bar_close = _bar(10, 15, 25, 24025.0, 24050.0, 24020.0, 24045.0)  # closes 15:30 IST
    bar_next_day = _bar(11, 9, 15, 24050.0, 24070.0, 24045.0, 24065.0)  # next session

    # 1. New signal at 15:30 IST must be blocked
    ledger_close: list[DecisionLedgerRecord] = []
    sigs_close, _ = scan_strategy_signals(
        bars_5m=[bar_close],
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=lambda _: [{"id": 1001, "setup_type": "OPENING_RANGE_BREAKOUT", "direction": "BULLISH", "status": "CONFIRMED", "quality_score": 0.9}],
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
        ledger_out=ledger_close,
    )
    assert sigs_close == []
    assert ledger_close[0].decision == "NO_TRADE"
    assert any("SESSION_CLOSE_CUTOFF" in r for r in ledger_close[0].rejection_reasons)

    # 2. Missing 15:30 candle -> next session bar expires active signal
    sigs_gap, events_gap = scan_strategy_signals(
        bars_5m=[bar_morning, bar_next_day],
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=lambda ts: [{"id": 1002, "setup_type": "OPENING_RANGE_BREAKOUT", "direction": "BULLISH", "status": "CONFIRMED", "quality_score": 0.9}] if ts == bar_morning.candle_close_time else [],
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )
    assert len(sigs_gap) == 1
    assert sigs_gap[0].lifecycle_status == "EXPIRED"
    assert any(e["event_type"] == "EXPIRED" and "missing_final_candle" in e["reason"] for e in events_gap)


def test_live_execution_required_profile_unavailable() -> None:
    cfg = load_strategies_config()
    bars = [_bar(10, 10, 0, 24000.0, 24030.0, 23995.0, 24025.0)]
    ledger: list[DecisionLedgerRecord] = []
    sigs, _ = scan_strategy_signals(
        bars_5m=bars,
        config=cfg,
        research_profile="LIVE_EXECUTION_REQUIRED",
        ledger_out=ledger,
    )
    assert sigs == []
    assert "LIVE_PROFILE_UNAVAILABLE_FYERS_DEFERRED" in ledger[0].rejection_reasons
