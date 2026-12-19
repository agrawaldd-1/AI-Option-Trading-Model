import math
from typing import Literal


def norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def intrinsic_value(spot: float, strike: float, option_type: Literal["CE", "PE"]) -> float:
    if option_type == "CE":
        return max(0.0, spot - strike)
    return max(0.0, strike - spot)


def bsm_price_bounds(
    spot: float,
    strike: float,
    t: float,
    r: float,
    q: float,
    option_type: Literal["CE", "PE"],
) -> tuple[float, float]:
    """Model-consistent European BSM no-arbitrage lower and upper price bounds."""
    disc_s = spot * math.exp(-q * t)
    disc_k = strike * math.exp(-r * t)
    if option_type == "CE":
        lower = max(0.0, disc_s - disc_k)
        upper = disc_s
    else:
        lower = max(0.0, disc_k - disc_s)
        upper = disc_k
    return lower, upper


def bsm_price(
    spot: float,
    strike: float,
    t: float,
    r: float,
    q: float,
    sigma: float,
    option_type: Literal["CE", "PE"],
) -> float | None:
    """European Black-Scholes-Merton option price with continuous dividend yield q."""
    if (
        not all(math.isfinite(v) for v in (spot, strike, t, r, q, sigma))
        or spot <= 0.0
        or strike <= 0.0
        or t <= 0.0
        or sigma <= 0.0
    ):
        return None
    sqrt_t = math.sqrt(t)
    d1 = (math.log(spot / strike) + (r - q + 0.5 * sigma * sigma) * t) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    disc_s = spot * math.exp(-q * t)
    disc_k = strike * math.exp(-r * t)
    if option_type == "CE":
        return disc_s * norm_cdf(d1) - disc_k * norm_cdf(d2)
    return disc_k * norm_cdf(-d2) - disc_s * norm_cdf(-d1)


def black76_price(
    forward: float,
    strike: float,
    t: float,
    r: float,
    sigma: float,
    option_type: Literal["CE", "PE"],
) -> float | None:
    """Black-76 futures option price (requires genuine forward/futures price)."""
    if (
        not all(math.isfinite(v) for v in (forward, strike, t, r, sigma))
        or forward <= 0.0
        or strike <= 0.0
        or t <= 0.0
        or sigma <= 0.0
    ):
        return None
    sqrt_t = math.sqrt(t)
    d1 = (math.log(forward / strike) + 0.5 * sigma * sigma * t) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    df = math.exp(-r * t)
    if option_type == "CE":
        return df * (forward * norm_cdf(d1) - strike * norm_cdf(d2))
    return df * (strike * norm_cdf(-d2) - forward * norm_cdf(-d1))
