from typing import Any

from app.services.options.configuration import OiAnalysisConfig
from app.services.options.oi_analysis import ContractOiMetrics
from app.services.options.schemas import CanonicalOptionContract


def compute_oi_concentration(
    contracts: list[CanonicalOptionContract],
    oi_metrics: list[ContractOiMetrics],
    spot_price: float | None,
    cfg: OiAnalysisConfig,
) -> dict[str, Any]:
    """
    Compute top call/put OI strikes, largest OI increases/decreases, OI-weighted strike mean,
    and ATM-region concentration as potential reference levels (never guaranteed S/R).
    """
    ce_oi = [(c.strike, c.open_interest) for c in contracts if c.option_type == "CE" and c.open_interest is not None]
    pe_oi = [(c.strike, c.open_interest) for c in contracts if c.option_type == "PE" and c.open_interest is not None]

    top_n = cfg.top_n_concentration_strikes
    top_ce = [{"strike": s, "open_interest": oi} for s, oi in sorted(ce_oi, key=lambda x: x[1], reverse=True)[:top_n]]
    top_pe = [{"strike": s, "open_interest": oi} for s, oi in sorted(pe_oi, key=lambda x: x[1], reverse=True)[:top_n]]

    with_chg = [m for m in oi_metrics if m.abs_oi_change is not None]
    largest_inc = [
        {"strike": m.strike, "option_type": m.option_type, "abs_oi_change": m.abs_oi_change}
        for m in sorted(with_chg, key=lambda m: m.abs_oi_change or 0, reverse=True)[:top_n]
        if (m.abs_oi_change or 0) > 0
    ]
    largest_dec = [
        {"strike": m.strike, "option_type": m.option_type, "abs_oi_change": m.abs_oi_change}
        for m in sorted(with_chg, key=lambda m: m.abs_oi_change or 0)[:top_n]
        if (m.abs_oi_change or 0) < 0
    ]

    all_oi = ce_oi + pe_oi
    total_oi = sum(oi for _, oi in all_oi)
    oi_weighted_strike = round(sum(s * oi for s, oi in all_oi) / total_oi, 4) if total_oi > 0 else None

    atm_region_oi_share: float | None = None
    if spot_price is not None and spot_price > 0 and total_oi > 0:
        band = spot_price * cfg.atm_region_pct
        atm_oi = sum(oi for s, oi in all_oi if abs(s - spot_price) <= band)
        atm_region_oi_share = round(atm_oi / total_oi, 6)

    return {
        "highest_call_oi_strike": top_ce[0]["strike"] if top_ce else None,
        "highest_put_oi_strike": top_pe[0]["strike"] if top_pe else None,
        "top_call_oi_strikes": top_ce,
        "top_put_oi_strikes": top_pe,
        "largest_oi_increases": largest_inc,
        "largest_oi_decreases": largest_dec,
        "oi_weighted_strike": oi_weighted_strike,
        "atm_region_oi_share": atm_region_oi_share,
    }
