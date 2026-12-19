import math
from dataclasses import dataclass
from typing import Literal

from app.services.options.base import MoneynessRegion


@dataclass(frozen=True)
class MoneynessMetrics:
    region: MoneynessRegion
    strike_distance_points: float | None
    strike_distance_pct: float | None
    log_moneyness: float | None
    atr_distance: float | None
    intrinsic_value: float | None


def compute_moneyness(
    *,
    spot: float | None,
    strike: float,
    option_type: Literal["CE", "PE"],
    atm_region_pct: float = 0.005,
    atr: float | None = None,
) -> MoneynessMetrics:
    """
    Classify ITM / ATM / OTM relative to contemporaneous underlying price without hardcoding strike spacing.
    Returns UNAVAILABLE when underlying spot is unavailable.
    """
    if spot is None or not math.isfinite(spot) or spot <= 0.0 or strike <= 0.0:
        return MoneynessMetrics("UNAVAILABLE", None, None, None, None, None)

    dist_pts = strike - spot
    dist_pct = dist_pts / spot
    log_m = math.log(strike / spot)
    intrinsic = max(0.0, spot - strike) if option_type == "CE" else max(0.0, strike - spot)

    if abs(dist_pct) <= atm_region_pct:
        region: MoneynessRegion = "ATM"
    elif option_type == "CE":
        region = "ITM" if spot > strike else "OTM"
    else:
        region = "ITM" if spot < strike else "OTM"

    atr_dist = round(abs(dist_pts) / atr, 4) if (atr is not None and math.isfinite(atr) and atr > 0.0) else None
    return MoneynessMetrics(
        region=region,
        strike_distance_points=round(dist_pts, 4),
        strike_distance_pct=round(dist_pct, 6),
        log_moneyness=round(log_m, 6),
        atr_distance=atr_dist,
        intrinsic_value=round(intrinsic, 4),
    )
