from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

import app.services.strategies.evaluators  # noqa: F401
from app.db.session import SessionLocal
from app.main import app
from app.models.strategies import StrategySignal
from app.services.patterns.geometry import IST, CandleBar
from app.services.strategies.configuration import load_strategies_config
from app.services.strategies.engine import scan_strategy_signals


def _make_bar(ist_hour: int, ist_minute: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts_ist = datetime(2025, 2, 10, ist_hour, ist_minute, tzinfo=IST)
    ts_utc = ts_ist.astimezone(timezone.utc)
    return CandleBar(
        timestamp=ts_utc,
        candle_close_time=ts_utc + timedelta(minutes=5),
        open=o,
        high=h,
        low=l,
        close=c,
        volume=1500.0,
    )


def test_prefix_parity_and_future_mutation_invariance() -> None:
    cfg = load_strategies_config()
    bars = [
        _make_bar(9, 45, 24000.0, 24030.0, 23995.0, 24025.0),
        _make_bar(9, 50, 24025.0, 24045.0, 24020.0, 24040.0),
        _make_bar(10, 30, 24040.0, 24042.0, 23980.0, 23985.0),
    ]
    cutoff = bars[1].candle_close_time

    def _setups(as_of: datetime) -> list[dict]:
        if as_of <= cutoff:
            return [
                {
                    "setup_type": "OPENING_RANGE_BREAKOUT",
                    "direction": "BULLISH",
                    "status": "CONFIRMED",
                    "quality_score": 0.85,
                }
            ]
        return [
            {
                "setup_type": "PDH_PDL_BREAKOUT",
                "direction": "BEARISH",
                "status": "CONFIRMED",
                "quality_score": 0.9,
            }
        ]

    sigs_prefix, _ = scan_strategy_signals(
        bars_5m=bars[:2],
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=_setups,
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )
    sigs_full, _ = scan_strategy_signals(
        bars_5m=bars,
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=_setups,
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )

    full_before_cutoff = [s for s in sigs_full if s.available_at <= cutoff]
    assert [(s.signal_uid, s.decision, s.strategy_name) for s in sigs_prefix] == [
        (s.signal_uid, s.decision, s.strategy_name) for s in full_before_cutoff
    ]

    # Mutating future bar must not alter signals at or before cutoff
    mutated_bars = [
        bars[0],
        bars[1],
        _make_bar(10, 30, 24040.0, 24999.0, 23000.0, 23100.0),
    ]
    sigs_mutated, _ = scan_strategy_signals(
        bars_5m=mutated_bars,
        config=cfg,
        daily_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        htf_features_fn=lambda _: {"ema_ribbon_alignment": "BULLISH", "supertrend_direction": 1},
        features_5m_fn=lambda _: {"ema_ribbon_alignment": "BULLISH"},
        setups_fn=_setups,
        market_context_fn=lambda ts: {"as_of": ts, "volatility_regime": "NORMAL_VOLATILITY", "event_risk": "LOW"},
    )
    mutated_before_cutoff = [s for s in sigs_mutated if s.available_at <= cutoff]
    assert [(s.signal_uid, s.decision, s.strategy_name) for s in sigs_prefix] == [
        (s.signal_uid, s.decision, s.strategy_name) for s in mutated_before_cutoff
    ]


def test_strategy_api_point_in_time_and_safety_flags() -> None:
    db = SessionLocal()
    test_uid = "test-pit-phase10-signal-uid"
    sig_ts = datetime(2025, 2, 10, 4, 15, tzinfo=timezone.utc)
    avail_ts = datetime(2025, 2, 10, 4, 20, tzinfo=timezone.utc)
    exp_ts = datetime(2025, 2, 10, 4, 50, tzinfo=timezone.utc)

    try:
        db.query(StrategySignal).filter(StrategySignal.signal_uid == test_uid).delete()
        db.commit()

        row = StrategySignal(
            signal_uid=test_uid,
            strategy_name="OPENING_RANGE_BREAKOUT",
            underlying="NIFTY",
            timeframe="5m",
            decision="BUY_CE",
            lifecycle_status="EXPIRED",
            signal_timestamp=sig_ts,
            available_at=avail_ts,
            expired_at=exp_ts,
            daily_trend="BULLISH",
            htf_bias="BULLISH",
            volatility_regime="NORMAL_VOLATILITY",
            supporting_evidence_json=["test_evidence"],
            conflicting_evidence_json=[],
            rejection_reasons_json=[],
            metadata_json={"test": True},
            strategy_version="1.0.1",
            configuration_hash="test_hash",
            dataset_version="v1",
            confidence_probability=None,
            execution_authorized=False,
        )
        db.add(row)
        db.commit()

        client = TestClient(app)

        defs_resp = client.get("/api/v1/strategies/definitions")
        assert defs_resp.status_code == 200
        assert defs_resp.json()["count"] == 9

        # Before available_at -> must NOT appear
        before_resp = client.get(
            "/api/v1/strategies/active",
            params={"underlying": "NIFTY", "as_of_timestamp": (avail_ts - timedelta(minutes=1)).isoformat()},
        )
        assert before_resp.status_code == 200
        assert all(item["signal_uid"] != test_uid for item in before_resp.json()["items"])

        # Between available_at and expired_at -> must appear as ACTIVE with expired_at=None
        mid_resp = client.get(
            "/api/v1/strategies/active",
            params={"underlying": "NIFTY", "as_of_timestamp": (avail_ts + timedelta(minutes=10)).isoformat()},
        )
        assert mid_resp.status_code == 200
        matched = [item for item in mid_resp.json()["items"] if item["signal_uid"] == test_uid]
        assert len(matched) == 1
        assert matched[0]["lifecycle_status"] == "ACTIVE"
        assert matched[0]["expired_at"] is None
        assert matched[0]["execution_authorized"] is False
        assert matched[0]["confidence_probability"] is None

        # After expired_at -> must appear in history as EXPIRED
        hist_resp = client.get(
            "/api/v1/strategies/history",
            params={"underlying": "NIFTY", "as_of_timestamp": (exp_ts + timedelta(minutes=5)).isoformat(), "limit": 500},
        )
        assert hist_resp.status_code == 200
        hist_matched = [item for item in hist_resp.json()["items"] if item["signal_uid"] == test_uid]
        assert len(hist_matched) == 1
        assert hist_matched[0]["lifecycle_status"] == "EXPIRED"
        assert hist_matched[0]["expired_at"] is not None
    finally:
        db.query(StrategySignal).filter(StrategySignal.signal_uid == test_uid).delete()
        db.commit()
        db.close()
