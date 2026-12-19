import math

from app.services.options.greeks import compute_bsm_greeks
from app.services.options.implied_volatility import solve_implied_volatility_bsm
from app.services.options.pricing_models import bsm_price


def test_bsm_put_call_parity_and_iv_round_trip() -> None:
    spot, strike, t, r, q, sigma = 24000.0, 24200.0, 30.0 / 365.0, 0.065, 0.012, 0.18
    c = bsm_price(spot, strike, t, r, q, sigma, "CE")
    p = bsm_price(spot, strike, t, r, q, sigma, "PE")
    assert c is not None and p is not None

    # Put-Call parity: C - P = S*exp(-qT) - K*exp(-rT)
    lhs = c - p
    rhs = spot * math.exp(-q * t) - strike * math.exp(-r * t)
    assert abs(lhs - rhs) < 1e-6

    # IV round-trip
    iv_c = solve_implied_volatility_bsm(market_price=c, spot=spot, strike=strike, t=t, r=r, q=q, option_type="CE")
    assert iv_c.status == "CONVERGED" and iv_c.implied_volatility is not None
    assert abs(iv_c.implied_volatility - sigma) < 1e-4

    # Edge cases: non-positive T, out-of-bounds premium, missing inputs
    assert solve_implied_volatility_bsm(market_price=c, spot=spot, strike=strike, t=0.0, r=r, q=q, option_type="CE").status == "NON_POSITIVE_TTE"
    assert solve_implied_volatility_bsm(market_price=0.0001, spot=spot, strike=20000.0, t=t, r=r, q=q, option_type="CE").status == "OUT_OF_BOUNDS"
    assert solve_implied_volatility_bsm(market_price=None, spot=spot, strike=strike, t=t, r=r, q=q, option_type="CE").status == "MISSING_INPUTS"


def test_greeks_finite_difference_and_missing_inputs() -> None:
    spot, strike, t, r, q, sigma = 24000.0, 24000.0, 14.0 / 365.0, 0.065, 0.012, 0.20
    g = compute_bsm_greeks(spot=spot, strike=strike, t=t, r=r, q=q, sigma=sigma, option_type="CE")
    assert g.status == "AVAILABLE" and g.delta is not None and g.gamma is not None and g.vega_per_pct_vol is not None

    eps = 1.0
    fd_delta = (bsm_price(spot + eps, strike, t, r, q, sigma, "CE") - bsm_price(spot - eps, strike, t, r, q, sigma, "CE")) / (2 * eps)
    assert abs(g.delta - fd_delta) < 1e-4

    dv = 0.001
    fd_vega_pct = ((bsm_price(spot, strike, t, r, q, sigma + dv, "CE") - bsm_price(spot, strike, t, r, q, sigma - dv, "CE")) / (2 * dv)) * 0.01
    assert abs(g.vega_per_pct_vol - fd_vega_pct) < 1e-2

    g_miss = compute_bsm_greeks(spot=None, strike=strike, t=t, r=r, q=q, sigma=sigma, option_type="CE")
    assert g_miss.status == "UNAVAILABLE" and g_miss.delta is None
