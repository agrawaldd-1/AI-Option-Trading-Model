from datetime import date, datetime, timedelta, timezone

from app.services.patterns.geometry import IST, CandleBar
from app.services.strategies.configuration import load_strategies_config
from app.services.strategies.data_quality_filters import check_mandatory_quality_gates
from app.services.strategies.engine import scan_strategy_signals
from app.services.strategies.lifecycle import session_cutoff_utc_for
from app.services.strategies.quality import audit_strategy_quality
from app.services.strategies.schemas import DecisionLedgerRecord, ResearchSignalRecord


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


def test_gates_reject_future_invalid_stale_and_incomplete_inputs() -> None:
    cfg = load_strategies_config()
    bar = _bar(10, 10, 0, 24000.0, 24030.0, 23995.0, 24025.0)
    as_of = bar.candle_close_time

    # Future market context + INVALID data_quality
    ok1, r1 = check_mandatory_quality_gates(
        bar=bar,
        timeframe="5m",
        daily_features={"ema_ribbon_alignment": "BULLISH"},
        htf_features={"ema_ribbon_alignment": "BULLISH"},
        features_5m={"ema_ribbon_alignment": "BULLISH"},
        market_context={"as_of": as_of + timedelta(minutes=5), "data_quality": "INVALID", "volatility_regime": "NORMAL_VOLATILITY"},
        gates=cfg.quality_gates,
        research_profile="SPOT_RESEARCH_BASELINE",
        research_profiles=cfg.research_profiles,
        as_of=as_of,
    )
    assert ok1 is False
    assert "FUTURE_MARKET_CONTEXT" in r1
    assert "MARKET_CONTEXT_INVALID" in r1

    # 7-day-old derivatives context with null PCR/IV
    ok2, r2 = check_mandatory_quality_gates(
        bar=bar,
        timeframe="5m",
        daily_features={"ema_ribbon_alignment": "BULLISH"},
        htf_features={"ema_ribbon_alignment": "BULLISH"},
        features_5m={"ema_ribbon_alignment": "BULLISH"},
        market_context={"as_of": as_of, "data_quality": "COMPLETE", "volatility_regime": "NORMAL_VOLATILITY"},
        gates=cfg.quality_gates,
        research_profile="DERIVATIVES_ENRICHED_RESEARCH",
        research_profiles=cfg.research_profiles,
        as_of=as_of,
        derivatives_context={
            "available_at": as_of - timedelta(days=7),
            "trading_date": date(2025, 3, 1),
            "expiry": date(2025, 3, 27),
            "pcr_oi": None,
            "atm_iv": None,
            "data_quality": "LAGGED_EOD",
        },
    )
    assert ok2 is False
    assert "STALE_DERIVATIVES_CONTEXT" in r2
    assert "INCOMPLETE_DERIVATIVES_METRICS" in r2

    # Unrecognized research profile
    ok3, r3 = check_mandatory_quality_gates(
        bar=bar,
        timeframe="5m",
        daily_features={"ema_ribbon_alignment": "BULLISH"},
        htf_features={"ema_ribbon_alignment": "BULLISH"},
        features_5m={"ema_ribbon_alignment": "BULLISH"},
        market_context={"as_of": as_of, "data_quality": "COMPLETE", "volatility_regime": "NORMAL_VOLATILITY"},
        gates=cfg.quality_gates,
        research_profile="NON_EXISTENT_PROFILE",
        research_profiles=cfg.research_profiles,
        as_of=as_of,
    )
    assert ok3 is False
    assert "UNRECOGNIZED_RESEARCH_PROFILE" in r3


def test_cross_strategy_overlapping_orb_and_pdh_episodes_consumed_together() -> None:
    cfg = load_strategies_config()
    bars = [
        _bar(10, 10, 0, 24000.0, 24030.0, 23995.0, 24025.0),
        _bar(10, 10, 5, 24025.0, 24035.0, 24020.0, 24030.0),
        _bar(10, 10, 10, 24030.0, 24040.0, 24025.0, 24035.0),
        _bar(10, 10, 15, 24035.0, 24045.0, 24030.0, 24040.0),
        _bar(10, 10, 20, 24040.0, 24055.0, 24035.0, 24050.0),
    ]
    orb = {"id": 11, "setup_type": "OPENING_RANGE_BREAKOUT", "direction": "BULLISH", "status": "CONFIRMED", "quality_score": 0.8}
    pdh = {"id": 22, "setup_type": "PDH_BREAKOUT", "direction": "BULLISH", "status": "CONFIRMED", "quality_score": 0.8}

    def _setups(ts: datetime) -> list[dict]:
        if ts == bars[0].candle_close_time:
            return [orb, pdh]
        return [pdh]

    sigs, _ = scan_strategy_signals(
        bars_5m=bars,
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=_setups,
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )
    assert len(sigs) == 1
    assert sigs[0].strategy_name == "OPENING_RANGE_BREAKOUT"
    assert set(sigs[0].consumed_episode_keys) == {"setup:11", "setup:22"}


def test_quality_audit_catches_duplicate_ledger_and_missing_episode() -> None:
    b0 = _bar(10, 10, 0, 24000.0, 24030.0, 23995.0, 24025.0)
    sig = ResearchSignalRecord(
        signal_uid="sig-bad-1",
        strategy_name="OPENING_RANGE_BREAKOUT",
        underlying="NIFTY",
        timeframe="5m",
        decision="BUY_CE",
        lifecycle_status="ACTIVE",
        signal_timestamp=b0.timestamp,
        available_at=b0.candle_close_time,
        source_episode_key=None,
        supporting_evidence=["test"],
    )
    dup_ledger = [
        DecisionLedgerRecord(b0.timestamp, b0.candle_close_time, "SPOT_RESEARCH_BASELINE", "NO_TRADE", "QUALITY_GATE", None, ["ERR"]),
        DecisionLedgerRecord(b0.timestamp, b0.candle_close_time, "SPOT_RESEARCH_BASELINE", "NO_TRADE", "QUALITY_GATE", None, ["ERR"]),
    ]
    res = audit_strategy_quality([sig], dup_ledger)
    assert res["quality_audit_status"] == "FAILED"
    assert res["decision_reconciliation_passed"] is False
    assert res["duplicate_ledger_timestamps"] == 1
    assert res["missing_source_episodes"] == 1
    assert res["signal_ledger_mismatches"] > 0


def test_missing_final_candle_expires_at_exact_1530_ist_cutoff() -> None:
    cfg = load_strategies_config()
    bar_morning = _bar(10, 10, 0, 24000.0, 24030.0, 23995.0, 24025.0)
    bar_next_day = _bar(11, 9, 15, 24050.0, 24070.0, 24045.0, 24065.0)
    sigs, _ = scan_strategy_signals(
        bars_5m=[bar_morning, bar_next_day],
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=lambda ts: [{"id": 301, "setup_type": "OPENING_RANGE_BREAKOUT", "direction": "BULLISH", "status": "CONFIRMED", "quality_score": 0.9}] if ts == bar_morning.candle_close_time else [],
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )
    assert len(sigs) == 1
    expected_cutoff = session_cutoff_utc_for(bar_morning.candle_close_time, "15:30")
    assert sigs[0].lifecycle_status == "EXPIRED"
    assert sigs[0].expired_at == expected_cutoff


def test_multi_cutoff_prefix_parity_and_future_mutation_invariance() -> None:
    cfg = load_strategies_config()
    bars = [
        _bar(10, 9, 45, 24000.0, 24030.0, 23995.0, 24025.0),
        _bar(10, 9, 50, 24025.0, 24035.0, 24020.0, 24030.0),
        _bar(10, 10, 15, 24030.0, 24055.0, 24025.0, 24050.0),
        _bar(10, 10, 35, 24050.0, 24052.0, 24010.0, 24015.0),
    ]
    def _setups(ts: datetime) -> list[dict]:
        if ts <= bars[1].candle_close_time:
            return [{"id": 401, "setup_type": "OPENING_RANGE_BREAKOUT", "direction": "BULLISH", "status": "CONFIRMED", "quality_score": 0.85}]
        return [{"id": 402, "setup_type": "TREND_PULLBACK", "direction": "BULLISH", "status": "CONFIRMED", "quality_score": 0.85}]

    full_sigs, _ = scan_strategy_signals(
        bars_5m=bars,
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=_setups,
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )
    for k in (1, 2, 3):
        cutoff = bars[k - 1].candle_close_time
        pref_sigs, _ = scan_strategy_signals(
            bars_5m=bars[:k],
            config=cfg,
            daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
            htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
            features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
            setups_fn=_setups,
            market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
        )
        assert [s.signal_uid for s in pref_sigs] == [s.signal_uid for s in full_sigs if s.available_at <= cutoff]


def test_setup_confirmation_leakage_blocked_before_confirmed_at() -> None:
    cfg = load_strategies_config()
    bar_1005 = _bar(10, 10, 0, 24000.0, 24030.0, 23995.0, 24025.0)   # closes 10:05 IST
    bar_1015 = _bar(10, 10, 10, 24025.0, 24055.0, 24020.0, 24050.0)  # closes 10:15 IST
    ts_1000 = datetime(2025, 3, 10, 10, 0, tzinfo=IST).astimezone(timezone.utc)
    ts_1015 = datetime(2025, 3, 10, 10, 15, tzinfo=IST).astimezone(timezone.utc)
    setup = {
        "id": 505,
        "setup_type": "GAP_UP_REVERSAL",
        "direction": "BULLISH",
        "status": "CONFIRMED",
        "available_at": ts_1000,
        "confirmed_at": ts_1015,
        "quality_score": 0.85,
    }
    sigs, _ = scan_strategy_signals(
        bars_5m=[bar_1005, bar_1015],
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=lambda _: [setup],
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )
    assert len(sigs) == 1
    assert sigs[0].available_at == ts_1015


def test_previous_session_1h_freshness_cutoffs() -> None:
    cfg = load_strategies_config()
    prev_close = datetime(2025, 3, 7, 15, 30, tzinfo=IST).astimezone(timezone.utc)  # Friday 15:30 IST
    htf_prev = {"_available_at": prev_close, "_quality_status": "VALID", "ema_ribbon_alignment": "BULLISH"}

    for hh, mm, expected_ok in [(10, 15, True), (10, 20, False), (11, 0, False), (14, 5, False)]:
        close_ist = datetime(2025, 3, 10, hh, mm, tzinfo=IST)
        open_ist = close_ist - timedelta(minutes=5)
        bar = _bar(10, open_ist.hour, open_ist.minute, 24000.0, 24030.0, 23995.0, 24025.0)  # Monday closes at hh:mm IST
        as_of = bar.candle_close_time
        ok, reasons = check_mandatory_quality_gates(
            bar=bar,
            timeframe="5m",
            daily_features={"_available_at": prev_close, "_quality_status": "VALID", "ema_ribbon_alignment": "BULLISH"},
            htf_features=htf_prev,
            features_5m={"_available_at": as_of, "_quality_status": "VALID", "ema_ribbon_alignment": "BULLISH"},
            market_context={"as_of": as_of, "data_quality": "COMPLETE", "volatility_regime": "NORMAL_VOLATILITY"},
            gates=cfg.quality_gates,
            research_profile="SPOT_RESEARCH_BASELINE",
            research_profiles=cfg.research_profiles,
            as_of=as_of,
        )
        assert ok is expected_ok, f"Failed at {hh:02d}:{mm:02d}: ok={ok}, reasons={reasons}"
        if not expected_ok:
            assert "STALE_1H_CONTEXT" in reasons
