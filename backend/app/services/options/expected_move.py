import math
from typing import Any

from app.services.options.schemas import CanonicalOptionContract


def compute_iv_surface_and_expected_move(
    contracts: list[CanonicalOptionContract],
    spot_price: float | None,
    time_to_expiry_years: float | None,
    atm_max_distance_pct: float = 0.03,
) -> dict[str, Any]:
    """
    Compute ATM IV (with proximity check & one-sided vs two-sided label), call/put IV diff,
    OTM put-call IV skew, and model-implied expected move.
    """
    with_iv = [c for c in contracts if c.implied_volatility is not None and c.implied_volatility > 0]
    if spot_price is None or spot_price <= 0 or not with_iv:
        return {
            "atm_strike": None,
            "atm_iv": None,
            "atm_iv_coverage": "UNAVAILABLE",
            "atm_call_iv": None,
            "atm_put_iv": None,
            "call_put_iv_diff": None,
            "iv_skew_otm_put_minus_call": None,
            "expected_move_points": None,
            "expected_move_pct": None,
            "assumptions": "MODEL_DEPENDENT_UNAVAILABLE",
        }

    strikes = sorted({c.strike for c in with_iv})
    atm_strike = min(strikes, key=lambda k: abs(k - spot_price))
    if abs(atm_strike - spot_price) / spot_price > atm_max_distance_pct:
        return {
            "atm_strike": None,
            "atm_iv": None,
            "atm_iv_coverage": "UNAVAILABLE_PROXIMITY",
            "atm_call_iv": None,
            "atm_put_iv": None,
            "call_put_iv_diff": None,
            "iv_skew_otm_put_minus_call": None,
            "expected_move_points": None,
            "expected_move_pct": None,
            "assumptions": "ATM_STRIKE_OUTSIDE_MAX_DISTANCE",
        }
    atm_ce = [c.implied_volatility for c in with_iv if c.strike == atm_strike and c.option_type == "CE"]
    atm_pe = [c.implied_volatility for c in with_iv if c.strike == atm_strike and c.option_type == "PE"]

    atm_ce_iv = atm_ce[0] if atm_ce else None
    atm_pe_iv = atm_pe[0] if atm_pe else None
    if atm_ce_iv is not None and atm_pe_iv is not None:
        atm_iv = 0.5 * (atm_ce_iv + atm_pe_iv)
        cp_diff = round(atm_ce_iv - atm_pe_iv, 6)
        atm_cov = "TWO_SIDED"
    elif atm_ce_iv is not None:
        atm_iv = atm_ce_iv
        cp_diff = None
        atm_cov = "ONE_SIDED_CE"
    else:
        atm_iv = atm_pe_iv
        cp_diff = None
        atm_cov = "ONE_SIDED_PE" if atm_pe_iv is not None else "UNAVAILABLE"

    otm_pe = [c.implied_volatility for c in with_iv if c.option_type == "PE" and c.strike < spot_price * 0.98]
    otm_ce = [c.implied_volatility for c in with_iv if c.option_type == "CE" and c.strike > spot_price * 1.02]
    iv_skew = round((sum(otm_pe) / len(otm_pe)) - (sum(otm_ce) / len(otm_ce)), 6) if (otm_pe and otm_ce) else None

    em_pts: float | None = None
    em_pct: float | None = None
    if atm_iv is not None and time_to_expiry_years is not None and time_to_expiry_years > 0:
        em_pts = round(spot_price * atm_iv * math.sqrt(time_to_expiry_years), 4)
        em_pct = round(em_pts / spot_price, 6)

    return {
        "atm_strike": atm_strike,
        "atm_iv": round(atm_iv, 6) if atm_iv is not None else None,
        "atm_iv_coverage": atm_cov,
        "atm_call_iv": round(atm_ce_iv, 6) if atm_ce_iv is not None else None,
        "atm_put_iv": round(atm_pe_iv, 6) if atm_pe_iv is not None else None,
        "call_put_iv_diff": cp_diff,
        "iv_skew_otm_put_minus_call": iv_skew,
        "expected_move_points": em_pts,
        "expected_move_pct": em_pct,
        "assumptions": "spot * annualized_atm_iv * sqrt(T) — model-dependent volatility estimate, not a forecast",
    }
