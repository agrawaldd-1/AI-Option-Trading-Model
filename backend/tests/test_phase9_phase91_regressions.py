from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.services.events.calendar import load_events_config
from app.services.events.event_risk import evaluate_event_risk
from app.services.events.schemas import CanonicalEconomicEvent
from app.services.news.normalization import normalize_news_record
from app.services.patterns.geometry import CandleBar
from app.services.volatility.configuration import load_volatility_config
from app.services.volatility.engine import compute_volatility_series
from app.services.volatility.expected_move import build_implied_volatility_context
from app.services.volatility.regime_classifier import classify_volatility_regime
from app.services.volatility.schemas import (
    ImpliedVolatilityContext,
    RealizedVolatilityResult,
    VixAnalysisResult,
)
from app.services.volatility.vix_analysis import analyze_vix_series

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def _b1h_trading(idx: int, o: float, c: float) -> CandleBar:
    day_offset, slot = divmod(idx, 7)
    d = datetime(2025, 11, 24, 9, 15, tzinfo=IST)
    added = 0
    while added < day_offset:
        d += timedelta(days=1)
        if d.weekday() < 5:
            added += 1
    ts = (d + timedelta(hours=slot)).astimezone(UTC)
    close_m = 15 if slot == 6 else 60
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=close_m), open=o, high=max(o, c) + 5, low=min(o, c) - 5, close=c)


def test_1h_multi_session_realized_volatility_becomes_available() -> None:
    cfg = load_volatility_config()
    # 49 1h bars = 7 NSE sessions (including 15:15 partial 1h bars)
    nifty = [_b1h_trading(i, 24000.0, 24000.0 + ((i % 4) - 1.5) * 35.0) for i in range(49)]
    vix = [_b1h_trading(i, 14.0, 14.0 + (i % 3) * 0.2) for i in range(49)]

    snaps, _ = compute_volatility_series(nifty_bars=nifty, vix_bars=vix, timeframe="1h", config=cfg)
    assert len(snaps) == 49
    valid_rv = [s for s in snaps if s["realized_volatility"] is not None]
    # After 4 sessions (20 intra-session uniform 1h returns), primary RV is available!
    assert len(valid_rv) > 0


def test_stale_vix_excluded_from_regime_classification() -> None:
    cfg = load_volatility_config()
    ts = datetime(2025, 11, 20, 10, 0, tzinfo=UTC)
    vix_stale = VixAnalysisResult(
        vix_value=28.0,
        rolling_percentile=100.0,
        trend_state="RISING",
        is_expanding=True,
        vix_available_at=ts - timedelta(days=5),
        is_stale=True,
    )
    rv_unavail = RealizedVolatilityResult(primary_rv=None, rv_percentile=None)
    iv_unavail = ImpliedVolatilityContext()

    reg = classify_volatility_regime(
        as_of_ts=ts, vix=vix_stale, rv=rv_unavail, iv=iv_unavail, event_risk="UNKNOWN", config=cfg
    )
    assert reg.regime == "UNAVAILABLE"
    assert "stale_india_vix_excluded" in reg.conflicting_evidence


def test_expired_iv_filtered_and_original_valuation_spot_preserved() -> None:
    cfg = load_volatility_config()
    as_of = datetime(2025, 11, 28, 10, 0, tzinfo=IST).astimezone(UTC)
    ts_rows = [
        {"expiry": date(2025, 11, 27), "atm_iv": 0.18, "expected_move_points": 250.0, "spot_price": 24000.0, "iv_surface": {"atm_iv_coverage": "TWO_SIDED"}},
        {"expiry": date(2025, 12, 4), "atm_iv": 0.16, "expected_move_points": 320.0, "spot_price": 24100.0, "iv_surface": {"atm_iv_coverage": "ONE_SIDED_CE"}},
    ]
    ctx = build_implied_volatility_context(
        term_structure_rows=ts_rows,
        comparable_iv_history=[0.14] * 25,
        realized_vol=0.12,
        as_of_ts=as_of,
        iv_available_at=as_of - timedelta(hours=16),
        is_lagged_eod=True,
        config=cfg,
        spot_price=24500.0,  # Current spot must NOT overwrite original valuation spot 24100.0
    )
    assert ctx.expiry == "2025-12-04"
    assert ctx.reference_spot == 24100.0
    assert ctx.atm_iv_coverage == "ONE_SIDED_CE"
    assert ctx.expected_move_pct == round(320.0 / 24100.0, 6)


def test_vix_session_open_intraday_change_and_unverified_event_risk() -> None:
    cfg = load_volatility_config()
    ts = datetime(2025, 11, 20, 11, 0, tzinfo=UTC)
    vix = analyze_vix_series(
        vix_closes=[14.5, 15.0],
        vix_opens=[14.0, 14.9],
        vix_available_at=ts,
        previous_session_close=13.8,
        nifty_returns=[],
        vix_returns=[],
        as_of_ts=ts,
        timeframe="15m",
        config=cfg,
        session_open_vix=14.0,
    )
    assert abs(vix.intraday_change - ((15.0 - 14.0) / 14.0)) < 1e-5

    # News normalization without explicit available_at / first_observed_at must reject
    assert normalize_news_record({"article_id": "x", "headline": "Test", "source_name": "s", "published_at": ts.isoformat()}) is None

    # Unverified event calendar with a future event must still return UNKNOWN, never LOW
    ev_cfg = load_events_config()
    ev = CanonicalEconomicEvent(
        event_id="e1", event_name="Future Event", category="OTHER",
        scheduled_at=ts + timedelta(days=5), schedule_known_at=ts - timedelta(days=1),
        available_at=ts - timedelta(days=1), impact_level="HIGH", status="SCHEDULED",
    )
    risk = evaluate_event_risk([ev], ts, ev_cfg, calendar_verified=False)
    assert risk.risk_level == "UNKNOWN"
    assert risk.coverage_status == "ECONOMIC_EVENT_COVERAGE_UNKNOWN"
