from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.services.patterns.configuration import load_candlestick_config
from app.services.patterns.engine import scan_candlestick_patterns
from app.services.patterns.geometry import CandleBar
from app.services.patterns.quality import audit_pattern_quality

IST = ZoneInfo("Asia/Kolkata")


def _b(idx: int, o: float, h: float, l: float, c: float) -> CandleBar:
    ts = (datetime(2025, 11, 27, 9, 15, tzinfo=IST) + timedelta(minutes=5 * idx)).astimezone(ZoneInfo("UTC"))
    return CandleBar(timestamp=ts, candle_close_time=ts + timedelta(minutes=5), open=o, high=h, low=l, close=c)


def test_confirmation_lifecycle_and_prefix_parity_leakage() -> None:
    cfg = load_candlestick_config()
    # Downtrend + Hammer at idx 5 + Confirmation breakout at idx 6
    bars = [_b(i, 120 - i * 3, 121 - i * 3, 116 - i * 3, 117 - i * 3) for i in range(5)]
    bars.append(_b(5, 104, 105, 95, 105))  # HAMMER (pattern_high=105, pattern_low=95)
    bars.append(_b(6, 105, 108, 104, 107.5))  # Confirms > 105

    pats, events = scan_candlestick_patterns(bars, "NSE:NIFTY50-INDEX", "5m", cfg)
    hammers = [p for p in pats if p.pattern_name == "HAMMER"]
    assert len(hammers) == 1
    h = hammers[0]
    assert h.confirmation_status == "CONFIRMED"
    assert h.confirmed_at is not None and h.confirmed_at > h.detected_at
    assert h.confidence_probability is None

    # Prefix parity up to idx 5 (before confirmation at idx 6) -> must be PENDING_CONFIRMATION
    pref_pats, _ = scan_candlestick_patterns(bars[:6], "NSE:NIFTY50-INDEX", "5m", cfg)
    pref_h = [p for p in pref_pats if p.pattern_name == "HAMMER"][0]
    assert pref_h.confirmation_status == "PENDING_CONFIRMATION"
    assert pref_h.confirmed_at is None

    qual = audit_pattern_quality(bars, "5m", cfg, pats)
    assert qual["prefix_parity_passed"] is True
    assert qual["quality_audit_status"] == "PASSED"


def test_patterns_api_definitions(client: TestClient) -> None:
    res = client.get("/api/v1/patterns/definitions")
    assert res.status_code == 200
    data = res.json()
    assert data["count"] == 23
    assert data["feature_version"] == "1.0.1"
