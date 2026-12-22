from app.services.backtesting.point_in_time import validate_point_in_time_timestamps


def audit_synthetic_bar_quality(open_px: float, high_px: float, low_px: float, close_px: float, bid: float, ask: float) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if min(open_px, high_px, low_px, close_px, bid, ask) <= 0:
        reasons.append("NON_POSITIVE_PRICE")
    if high_px < max(open_px, close_px) or low_px > min(open_px, close_px) or high_px < low_px:
        reasons.append("INVALID_OHLC_GEOMETRY")
    if ask < bid:
        reasons.append("INVERTED_BID_ASK")
    return len(reasons) == 0, reasons


__all__ = ["audit_synthetic_bar_quality", "validate_point_in_time_timestamps"]
