from datetime import datetime

from app.services.market_structure.base import SwingPointRecord
from app.services.market_structure.configuration import PremiumDiscountConfig


def classify_premium_discount(
    price: float,
    high_swing: SwingPointRecord | None,
    low_swing: SwingPointRecord | None,
    cfg: PremiumDiscountConfig,
) -> tuple[str, float | None, float | None, float | None, datetime | None]:
    """
    Classify price location within a confirmed dealing range [L, H] with midpoint M = (H + L) / 2.
    Returns (zone_label, range_high, range_low, midpoint, range_available_at).
    """
    if high_swing is None or low_swing is None:
        return "UNAVAILABLE", None, None, None, None

    h = high_swing.price
    l = low_swing.price
    if h <= l:
        return "UNAVAILABLE", None, None, None, None

    mid = (h + l) / 2.0
    span = h - l
    eq_band = span * cfg.equilibrium_tolerance_pct
    avail_at = max(high_swing.available_at, low_swing.available_at)

    if price > h or price < l:
        label = "OUTSIDE_RANGE"
    elif abs(price - mid) <= eq_band:
        label = "EQUILIBRIUM"
    elif price > mid:
        label = "PREMIUM"
    else:
        label = "DISCOUNT"

    return label, round(h, 4), round(l, 4), round(mid, 4), avail_at
