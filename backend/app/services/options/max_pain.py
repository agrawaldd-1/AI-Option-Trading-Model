from typing import Any

from app.services.options.base import ChainCoverageStatus
from app.services.options.schemas import CanonicalOptionContract


def compute_max_pain(
    contracts: list[CanonicalOptionContract],
    coverage_status: ChainCoverageStatus,
    spot_price: float | None = None,
) -> dict[str, Any]:
    """
    Compute expiry-specific Max Pain payout curve across all candidate settlement strikes.
    Supports tied minima and explicitly labels partial-chain estimates.
    """
    if coverage_status in ("UNAVAILABLE", "UNKNOWN") or not contracts:
        return {
            "status": "UNAVAILABLE",
            "max_pain_strike": None,
            "tied_strikes": [],
            "min_total_payout": None,
            "distance_from_spot": None,
            "coverage_status": coverage_status,
            "payout_curve": [],
        }

    ce_list = [(c.strike, c.open_interest) for c in contracts if c.option_type == "CE" and c.open_interest is not None and c.open_interest >= 0]
    pe_list = [(c.strike, c.open_interest) for c in contracts if c.option_type == "PE" and c.open_interest is not None and c.open_interest >= 0]

    if not ce_list or not pe_list:
        return {
            "status": "UNAVAILABLE",
            "max_pain_strike": None,
            "tied_strikes": [],
            "min_total_payout": None,
            "distance_from_spot": None,
            "coverage_status": coverage_status,
            "payout_curve": [],
        }

    candidate_strikes = sorted({c.strike for c in contracts})
    curve: list[dict[str, float]] = []
    min_payout: float | None = None

    for k in candidate_strikes:
        call_payout = sum(max(0.0, k - s) * oi for s, oi in ce_list)
        put_payout = sum(max(0.0, s - k) * oi for s, oi in pe_list)
        total = call_payout + put_payout
        curve.append(
            {
                "strike": k,
                "call_payout": round(call_payout, 4),
                "put_payout": round(put_payout, 4),
                "total_payout": round(total, 4),
            }
        )
        if min_payout is None or total < min_payout:
            min_payout = total

    assert min_payout is not None
    tol = max(1e-6, min_payout * 1e-9)
    tied = [row["strike"] for row in curve if abs(row["total_payout"] - min_payout) <= tol]
    primary_strike = tied[0] if tied else None
    dist_spot = round(primary_strike - spot_price, 4) if (primary_strike is not None and spot_price is not None) else None

    return {
        "status": "PARTIAL_CHAIN_ESTIMATE" if coverage_status == "PARTIAL" else "AVAILABLE",
        "max_pain_strike": primary_strike,
        "tied_strikes": tied,
        "min_total_payout": round(min_payout, 4),
        "distance_from_spot": dist_spot,
        "coverage_status": coverage_status,
        "payout_curve": curve,
    }
