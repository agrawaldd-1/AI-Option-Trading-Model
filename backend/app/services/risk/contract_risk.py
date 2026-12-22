import math
from typing import Any

from app.services.risk.configuration import RiskConfig
from app.services.risk.schemas import OptionContractQuoteInput


def validate_contract_risk(
    contract: OptionContractQuoteInput | None,
    strategy_direction: str,
    cfg: RiskConfig,
) -> tuple[bool, list[str], dict[str, Any]]:
    reasons: list[str] = []
    if contract is None:
        return False, ["UNAVAILABLE_OPTIONS_CHAIN_CONTRACT"], {}

    if contract.is_eod_only:
        reasons.append("EOD_OPTION_PRICE_NOT_EXECUTABLE_INTRADAY")
    if contract.data_quality_status != "VALID":
        reasons.append(f"INVALID_CONTRACT_DATA_QUALITY:{contract.data_quality_status}")

    expected_type = "CE" if strategy_direction == "BUY_CE" else ("PE" if strategy_direction == "BUY_PE" else None)
    if expected_type and contract.option_type != expected_type:
        reasons.append("CONTRACT_TYPE_DIRECTION_MISMATCH")

    cf = cfg.contract_filters
    if cf.require_verified_lot_size and (not contract.lot_size_verified or not contract.lot_size or contract.lot_size <= 0):
        reasons.append("UNVERIFIED_CONTRACT_LOT_SIZE")

    entry_px = contract.ask if (contract.ask is not None and contract.ask > 0) else contract.ltp
    if entry_px is None or not math.isfinite(entry_px) or entry_px <= 0:
        reasons.append("MISSING_OR_MALFORMED_OPTION_PREMIUM")
    else:
        if entry_px < cf.min_option_premium:
            reasons.append("OPTION_PREMIUM_BELOW_MIN")
        if entry_px > cf.max_option_premium:
            reasons.append("OPTION_PREMIUM_ABOVE_MAX")

    spread_pct: float | None = None
    if contract.bid is None or contract.ask is None or contract.bid <= 0 or contract.ask < contract.bid:
        reasons.append("UNAVAILABLE_OR_INVALID_BID_ASK")
    else:
        mid = 0.5 * (contract.bid + contract.ask)
        spread_pct = (contract.ask - contract.bid) / max(mid, 1e-9)
        if spread_pct > cf.max_bid_ask_spread_pct:
            reasons.append("EXCESSIVE_BID_ASK_SPREAD")

    if contract.volume is None or contract.volume < cf.min_contract_volume:
        reasons.append("INADEQUATE_CONTRACT_VOLUME")
    if contract.open_interest is None or contract.open_interest < cf.min_contract_oi:
        reasons.append("INADEQUATE_CONTRACT_OI")

    return (
        len(reasons) == 0,
        reasons,
        {
            "entry_price_estimate": round(float(entry_px), 4) if entry_px else None,
            "bid_ask_spread_pct": round(float(spread_pct), 6) if spread_pct is not None else None,
        },
    )
