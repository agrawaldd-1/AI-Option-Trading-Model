from typing import Any

from app.services.patterns.geometry import IST, CandleBar


def extract_session_features(bar: CandleBar, f_5m: dict[str, Any] | None) -> dict[str, float]:
    ts_ist = bar.candle_close_time.astimezone(IST)
    mins_since_open = max(0.0, (ts_ist.hour * 60 + ts_ist.minute) - (9 * 60 + 15))
    mins_until_close = max(0.0, (15 * 60 + 30) - (ts_ist.hour * 60 + ts_ist.minute))
    is_exp = 1.0 if (f_5m and f_5m.get("is_expiry_day")) else 0.0
    return {
        "minutes_since_open": float(mins_since_open),
        "minutes_until_close": float(mins_until_close),
        "day_of_week": float(ts_ist.weekday()),
        "session_progress": min(1.0, mins_since_open / 375.0),
        "is_expiry_day": is_exp,
    }
