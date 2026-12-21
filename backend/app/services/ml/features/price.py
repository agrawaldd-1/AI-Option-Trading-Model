import math

from app.services.patterns.geometry import IST, CandleBar


def extract_price_features(
    bars: list[CandleBar],
    idx: int,
    session_open: float,
    session_high: float,
    session_low: float,
    opening_gap_pct: float | None,
) -> dict[str, float | None]:
    b = bars[idx]
    c = b.close
    rng = max(0.0, b.high - b.low)
    body = abs(b.close - b.open)
    upper_wick = max(0.0, b.high - max(b.open, b.close))
    lower_wick = max(0.0, min(b.open, b.close) - b.low)

    def _ret(k: int) -> float | None:
        if idx < k:
            return None
        prev = bars[idx - k]
        if prev.timestamp.astimezone(IST).date() != b.timestamp.astimezone(IST).date() or prev.close <= 0:
            return None
        if (b.timestamp - prev.timestamp).total_seconds() != 300 * k:
            return None
        return (c - prev.close) / prev.close

    r1 = _ret(1)
    log_r1 = math.log(c / bars[idx - 1].close) if (r1 is not None and c > 0 and bars[idx - 1].close > 0) else None
    return {
        "ret_1_5m": r1,
        "ret_3_5m": _ret(3),
        "ret_6_5m": _ret(6),
        "ret_12_5m": _ret(12),
        "log_ret_1_5m": log_r1,
        "candle_range_pct": (rng / c) if c > 0 else None,
        "candle_body_pct": ((b.close - b.open) / rng) if rng > 0 else 0.0,
        "upper_wick_pct": (upper_wick / rng) if rng > 0 else 0.0,
        "lower_wick_pct": (lower_wick / rng) if rng > 0 else 0.0,
        "dist_session_open_pct": ((c - session_open) / session_open) if session_open > 0 else None,
        "dist_session_high_pct": ((c - session_high) / session_high) if session_high > 0 else None,
        "dist_session_low_pct": ((c - session_low) / session_low) if session_low > 0 else None,
        "opening_gap_pct": opening_gap_pct,
    }
