import math
from dataclasses import dataclass
from typing import Literal

from app.services.options.pricing_models import norm_cdf, norm_pdf


@dataclass(frozen=True)
class OptionGreeksResult:
    delta: float | None
    gamma: float | None
    theta_annual: float | None
    theta_per_day: float | None
    vega_per_unit_vol: float | None
    vega_per_pct_vol: float | None
    rho_per_unit_rate: float | None
    iv_source: str  # CALCULATED_FROM_EOD, PROVIDER_REPORTED, UNAVAILABLE
    pricing_model: str | None
    status: str  # AVAILABLE, UNAVAILABLE


def compute_bsm_greeks(
    *,
    spot: float | None,
    strike: float | None,
    t: float | None,
    r: float,
    q: float,
    sigma: float | None,
    option_type: Literal["CE", "PE"],
    day_count_basis: float = 365.0,
    iv_source: str = "CALCULATED_FROM_EOD",
) -> OptionGreeksResult:
    """
    Compute per-unit European BSM Greeks.
    Documents annualized vs per-day Theta and per-unit vs per-1%-point Vega.
    Returns UNAVAILABLE when required inputs are missing or invalid.
    """
    if (
        spot is None
        or strike is None
        or t is None
        or sigma is None
        or not all(math.isfinite(v) for v in (spot, strike, t, r, q, sigma))
        or spot <= 0.0
        or strike <= 0.0
        or t <= 0.0
        or sigma <= 0.0
    ):
        return OptionGreeksResult(None, None, None, None, None, None, None, "UNAVAILABLE", None, "UNAVAILABLE")

    sqrt_t = math.sqrt(t)
    d1 = (math.log(spot / strike) + (r - q + 0.5 * sigma * sigma) * t) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    exp_qt = math.exp(-q * t)
    exp_rt = math.exp(-r * t)
    pdf_d1 = norm_pdf(d1)

    gamma = (exp_qt * pdf_d1) / (spot * sigma * sqrt_t)
    vega_unit = spot * exp_qt * pdf_d1 * sqrt_t
    vega_pct = vega_unit * 0.01

    if option_type == "CE":
        delta = exp_qt * norm_cdf(d1)
        theta_ann = (
            -(spot * exp_qt * pdf_d1 * sigma) / (2.0 * sqrt_t)
            - r * strike * exp_rt * norm_cdf(d2)
            + q * spot * exp_qt * norm_cdf(d1)
        )
        rho_unit = strike * t * exp_rt * norm_cdf(d2)
    else:
        delta = exp_qt * (norm_cdf(d1) - 1.0)
        theta_ann = (
            -(spot * exp_qt * pdf_d1 * sigma) / (2.0 * sqrt_t)
            + r * strike * exp_rt * norm_cdf(-d2)
            - q * spot * exp_qt * norm_cdf(-d1)
        )
        rho_unit = -strike * t * exp_rt * norm_cdf(-d2)

    return OptionGreeksResult(
        delta=round(delta, 6),
        gamma=round(gamma, 6),
        theta_annual=round(theta_ann, 6),
        theta_per_day=round(theta_ann / day_count_basis, 6),
        vega_per_unit_vol=round(vega_unit, 6),
        vega_per_pct_vol=round(vega_pct, 6),
        rho_per_unit_rate=round(rho_unit, 6),
        iv_source=iv_source,
        pricing_model="BLACK_SCHOLES_MERTON",
        status="AVAILABLE",
    )
