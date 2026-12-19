import math

from app.services.volatility.base import IvRvClassification
from app.services.volatility.configuration import IvRvConfig


def compare_iv_and_rv(
    atm_iv: float | None,
    realized_vol: float | None,
    cfg: IvRvConfig,
) -> tuple[float | None, float | None, IvRvClassification]:
    """
    Compare annualized ATM IV against annualized NIFTY Realized Volatility.
    Relative volatility classification only — not a claim of fair/cheap/expensive option pricing.
    """
    if (
        atm_iv is None
        or realized_vol is None
        or not (math.isfinite(atm_iv) and math.isfinite(realized_vol))
        or atm_iv <= 0.0
        or realized_vol <= 1e-9
    ):
        return None, None, "UNAVAILABLE"

    diff = round(atm_iv - realized_vol, 6)
    ratio = round(atm_iv / realized_vol, 6)
    if ratio <= cfg.relatively_low_ratio:
        cls: IvRvClassification = "IV_RELATIVELY_LOW"
    elif ratio >= cfg.relatively_high_ratio:
        cls = "IV_RELATIVELY_HIGH"
    else:
        cls = "IV_RELATIVELY_NORMAL"
    return diff, ratio, cls
