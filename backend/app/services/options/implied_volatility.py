import math
from dataclasses import dataclass
from typing import Literal

from app.services.options.pricing_models import bsm_price, bsm_price_bounds, norm_pdf


@dataclass(frozen=True)
class IvSolveResult:
    implied_volatility: float | None
    status: str  # CONVERGED, NON_POSITIVE_TTE, INVALID_PREMIUM, OUT_OF_BOUNDS, MISSING_INPUTS, NON_CONVERGENT
    iterations: int


def solve_implied_volatility_bsm(
    *,
    market_price: float | None,
    spot: float | None,
    strike: float | None,
    t: float | None,
    r: float,
    q: float,
    option_type: Literal["CE", "PE"],
    min_vol: float = 0.01,
    max_vol: float = 5.00,
    tol: float = 1e-6,
    max_iter: int = 100,
) -> IvSolveResult:
    """
    Bounded safeguarded Newton-Bisection IV solver under European BSM.
    Explicitly distinguishes missing inputs, expired/non-positive T, out-of-bounds prices, and non-convergence.
    """
    if market_price is None or spot is None or strike is None or t is None:
        return IvSolveResult(None, "MISSING_INPUTS", 0)
    if not all(math.isfinite(v) for v in (market_price, spot, strike, t, r, q)):
        return IvSolveResult(None, "MISSING_INPUTS", 0)
    if t <= 0.0:
        return IvSolveResult(None, "NON_POSITIVE_TTE", 0)
    if market_price <= 0.0 or spot <= 0.0 or strike <= 0.0:
        return IvSolveResult(None, "INVALID_PREMIUM", 0)

    lower, upper = bsm_price_bounds(spot, strike, t, r, q, option_type)
    if market_price <= lower + 1e-9 or market_price >= upper - 1e-9:
        return IvSolveResult(None, "OUT_OF_BOUNDS", 0)

    f_low = (bsm_price(spot, strike, t, r, q, min_vol, option_type) or 0.0) - market_price
    f_high = (bsm_price(spot, strike, t, r, q, max_vol, option_type) or 0.0) - market_price
    if f_low > 0.0 or f_high < 0.0:
        return IvSolveResult(None, "OUT_OF_BOUNDS", 0)

    lo, hi = min_vol, max_vol
    sigma = 0.5 * (lo + hi)
    sqrt_t = math.sqrt(t)
    disc_s = spot * math.exp(-q * t)

    for it in range(1, max_iter + 1):
        price = bsm_price(spot, strike, t, r, q, sigma, option_type)
        if price is None:
            return IvSolveResult(None, "NON_CONVERGENT", it)
        diff = price - market_price
        if abs(diff) <= tol:
            return IvSolveResult(round(sigma, 6), "CONVERGED", it)

        if diff < 0:
            lo = sigma
        else:
            hi = sigma

        d1 = (math.log(spot / strike) + (r - q + 0.5 * sigma * sigma) * t) / (sigma * sqrt_t)
        vega = disc_s * norm_pdf(d1) * sqrt_t
        if vega > 1e-8:
            cand = sigma - diff / vega
            sigma = cand if (lo < cand < hi) else 0.5 * (lo + hi)
        else:
            sigma = 0.5 * (lo + hi)

        if abs(hi - lo) <= tol:
            return IvSolveResult(round(sigma, 6), "CONVERGED", it)

    return IvSolveResult(None, "NON_CONVERGENT", max_iter)
