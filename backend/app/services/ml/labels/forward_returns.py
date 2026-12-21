from datetime import timedelta

from app.services.patterns.geometry import IST, CandleBar


def compute_forward_return(
    bars: list[CandleBar],
    idx: int,
    horizon_bars: int,
) -> tuple[float | None, str | None]:
    """
    Compute r_{t,H} = (P_{t+H} - P_t) / P_t over consecutive 5m bars
    within the same IST trading session. Returns (forward_return, rejection_reason).
    """
    target_idx = idx + horizon_bars
    if target_idx >= len(bars):
        return None, "HORIZON_EXCEEDS_DATASET"

    cur = bars[idx]
    fut = bars[target_idx]
    if cur.close <= 0 or fut.close <= 0:
        return None, "INVALID_CLOSE_PRICE"

    if cur.timestamp.astimezone(IST).date() != fut.timestamp.astimezone(IST).date():
        return None, "HORIZON_CROSSES_SESSION_CLOSE"

    expected_delta = timedelta(minutes=5 * horizon_bars)
    if (fut.timestamp - cur.timestamp) != expected_delta:
        return None, "MISSING_FUTURE_INTERVAL"

    return (fut.close - cur.close) / cur.close, None
