import math
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.risk.configuration import RiskConfig
from app.services.risk.schemas import OptionContractQuoteInput


def validate_contract_risk(
    contract: OptionContractQuoteInput | None,
    strategy_direction: str,
    cfg: RiskConfig,
    *,
    as_of_timestamp: datetime | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    reasons: list[str] = []
    if contract is None:
        return False, ["UNAVAILABLE_OPTIONS_CHAIN_CONTRACT"], {}

    if contract.is_eod_only:
        reasons.append("EOD_OPTION_PRICE_NOT_EXECUTABLE_INTRADAY")
    if contract.data_quality_status != "VALID":
        reasons.append(f"INVALID_CONTRACT_DATA_QUALITY:{contract.data_quality_status}")
    if not math.isfinite(contract.strike_price) or contract.strike_price <= 0:
        reasons.append("INVALID_CONTRACT_STRIKE_PRICE")

    if contract.quote_timestamp is None:
        reasons.append("MISSING_QUOTE_TIMESTAMP")
    elif as_of_timestamp is not None:
        qt = contract.quote_timestamp if contract.quote_timestamp.tzinfo else contract.quote_timestamp.replace(tzinfo=timezone.utc)
        as_of = as_of_timestamp if as_of_timestamp.tzinfo else as_of_timestamp.replace(tzinfo=timezone.utc)
        if qt > as_of:
            reasons.append("FUTURE_QUOTE_TIMESTAMP_VIOLATION")
        elif (as_of - qt) > timedelta(minutes=cfg.session_and_expiry.max_data_staleness_minutes):
            reasons.append("STALE_OPTION_QUOTE")

    expected_type = "CE" if strategy_direction == "BUY_CE" else ("PE" if strategy_direction == "BUY_PE" else None)
    if expected_type and contract.option_type != expected_type:
        reasons.append("CONTRACT_TYPE_DIRECTION_MISMATCH")

    cf = cfg.contract_filters
    if cf.require_verified_lot_size and (not contract.lot_size_verified or not contract.lot_size or contract.lot_size <= 0):
        reasons.append("UNVERIFIED_CONTRACT_LOT_SIZE")

    entry_px = contract.ask if (contract.ask is not None and math.isfinite(contract.ask) and contract.ask > 0) else contract.ltp
    if entry_px is None or not math.isfinite(entry_px) or entry_px <= 0:
        reasons.append("MISSING_OR_MALFORMED_OPTION_PREMIUM")
    else:
        if entry_px < cf.min_option_premium:
            reasons.append("OPTION_PREMIUM_BELOW_MIN")
        if entry_px > cf.max_option_premium:
            reasons.append("OPTION_PREMIUM_ABOVE_MAX")

    spread_pct: float | None = None
    if (
        contract.bid is None
        or contract.ask is None
        or not math.isfinite(contract.bid)
        or not math.isfinite(contract.ask)
        or contract.bid <= 0
        or contract.ask < contract.bid
    ):
        reasons.append("UNAVAILABLE_OR_INVALID_BID_ASK")
    else:
        mid = 0.5 * (contract.bid + contract.ask)
        spread_pct = (contract.ask - contract.bid) / max(mid, 1e-9)
        if spread_pct > cf.max_bid_ask_spread_pct:
            reasons.append("EXCESSIVE_BID_ASK_SPREAD")

    if contract.volume is None or contract.volume < 0:
        reasons.append("NEGATIVE_OR_MISSING_CONTRACT_VOLUME")
    elif contract.volume < cf.min_contract_volume:
        reasons.append("INADEQUATE_CONTRACT_VOLUME")

    if contract.open_interest is None or contract.open_interest < 0:
        reasons.append("NEGATIVE_OR_MISSING_CONTRACT_OI")
    elif contract.open_interest < cf.min_contract_oi:
        reasons.append("INADEQUATE_CONTRACT_OI")

    return (
        len(reasons) == 0,
        reasons,
        {
            "entry_price_estimate": round(float(entry_px), 4) if (entry_px is not None and math.isfinite(entry_px)) else None,
            "bid_ask_spread_pct": round(float(spread_pct), 6) if spread_pct is not None else None,
        },
    )
