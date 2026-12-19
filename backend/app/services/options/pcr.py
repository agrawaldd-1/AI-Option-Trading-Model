from typing import Any

from app.services.options.configuration import PcrConfig
from app.services.options.schemas import CanonicalOptionContract


def compute_pcr_metrics(
    contracts: list[CanonicalOptionContract],
    spot_price: float | None,
    cfg: PcrConfig,
    prev_pcr_oi: float | None = None,
    prev_coverage_comparable: bool = True,
) -> dict[str, Any]:
    """
    Compute expiry-specific PCR_OI, PCR_VOLUME, optional near-ATM PCR, and comparable snapshot change.
    Handles zero denominators explicitly by returning None.
    """
    ce_oi_vals = [c.open_interest for c in contracts if c.option_type == "CE" and c.open_interest is not None]
    pe_oi_vals = [c.open_interest for c in contracts if c.option_type == "PE" and c.open_interest is not None]
    total_ce_oi = sum(ce_oi_vals)
    total_pe_oi = sum(pe_oi_vals)

    ce_vol_vals = [c.volume for c in contracts if c.option_type == "CE" and c.volume is not None]
    pe_vol_vals = [c.volume for c in contracts if c.option_type == "PE" and c.volume is not None]
    total_ce_vol = sum(ce_vol_vals)
    total_pe_vol = sum(pe_vol_vals)

    pcr_oi = round(total_pe_oi / total_ce_oi, 6) if (ce_oi_vals and pe_oi_vals and total_ce_oi > 0) else None
    pcr_volume = round(total_pe_vol / total_ce_vol, 6) if (ce_vol_vals and pe_vol_vals and total_ce_vol > 0) else None

    near_atm_pcr_oi: float | None = None
    if spot_price is not None and spot_price > 0:
        band = spot_price * cfg.near_atm_strike_band_pct
        near_ce_vals = [
            c.open_interest
            for c in contracts
            if c.option_type == "CE" and c.open_interest is not None and abs(c.strike - spot_price) <= band
        ]
        near_pe_vals = [
            c.open_interest
            for c in contracts
            if c.option_type == "PE" and c.open_interest is not None and abs(c.strike - spot_price) <= band
        ]
        if near_ce_vals and near_pe_vals:
            near_ce = sum(near_ce_vals)
            near_pe = sum(near_pe_vals)
            if near_ce > 0:
                near_atm_pcr_oi = round(near_pe / near_ce, 6)

    pcr_oi_change: float | None = None
    if pcr_oi is not None and prev_pcr_oi is not None and prev_coverage_comparable:
        pcr_oi_change = round(pcr_oi - prev_pcr_oi, 6)

    return {
        "total_call_oi": total_ce_oi if ce_oi_vals else None,
        "total_put_oi": total_pe_oi if pe_oi_vals else None,
        "total_call_volume": total_ce_vol if ce_vol_vals else None,
        "total_put_volume": total_pe_vol if pe_vol_vals else None,
        "pcr_oi": pcr_oi,
        "pcr_volume": pcr_volume,
        "near_atm_pcr_oi": near_atm_pcr_oi,
        "pcr_oi_change": pcr_oi_change,
    }
