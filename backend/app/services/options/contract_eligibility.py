import math
from datetime import date, datetime
from typing import Literal

from app.market_data.services.normalization import to_ist
from app.services.options.base import EligibilityStatus, OperatingMode
from app.services.options.configuration import EligibilityConfig
from app.services.options.expiry_calendar import compute_expiry_timestamp_utc
from app.services.options.liquidity import assess_contract_liquidity
from app.services.options.schemas import CandidateEligibilityResult, CanonicalOptionContract


def evaluate_contract_eligibility(
    contract: CanonicalOptionContract,
    *,
    requested_option_type: Literal["CE", "PE"],
    operating_mode: OperatingMode,
    decision_timestamp: datetime,
    trading_date: date,
    cfg: EligibilityConfig,
    account_capital: float | None = None,
) -> CandidateEligibilityResult:
    """
    Hard-gate contract eligibility engine.
    Validates expiry and DTE strictly against decision_timestamp (never snapshot trading_date).
    Ranking scores never override hard gates.
    """
    reasons: list[str] = []
    decision_date_ist = to_ist(decision_timestamp).date()
    expiry_close_utc = compute_expiry_timestamp_utc(contract.expiry)

    if contract.underlying not in cfg.allowed_underlyings:
        reasons.append(f"UNSUPPORTED_UNDERLYING:{contract.underlying}")
    if contract.option_type != requested_option_type:
        reasons.append(f"OPTION_TYPE_MISMATCH:{contract.option_type}!={requested_option_type}")
    if cfg.require_unexpired and (contract.expiry < decision_date_ist or decision_timestamp >= expiry_close_utc):
        reasons.append("CONTRACT_EXPIRED")

    dte = (contract.expiry - decision_date_ist).days
    if dte < cfg.min_days_to_expiry or dte > cfg.max_days_to_expiry:
        reasons.append(f"DTE_OUT_OF_RANGE:{dte}")

    if contract.available_at > decision_timestamp:
        reasons.append("CONTRACT_NOT_YET_AVAILABLE")

    premium = contract.last_traded_price
    if cfg.require_positive_premium and (premium is None or not math.isfinite(premium) or premium <= 0.0):
        reasons.append("NO_VALID_TRADED_PREMIUM")

    if contract.volume is None or contract.volume < cfg.min_volume_eod:
        reasons.append(f"INSUFFICIENT_VOLUME:{contract.volume}")
    if contract.open_interest is None or contract.open_interest < cfg.min_open_interest:
        reasons.append(f"INSUFFICIENT_OPEN_INTEREST:{contract.open_interest}")

    if contract.delta is None or not math.isfinite(contract.delta):
        reasons.append("DELTA_UNAVAILABLE")
    else:
        abs_d = abs(contract.delta)
        if abs_d < cfg.min_delta_abs or abs_d > cfg.max_delta_abs:
            reasons.append(f"DELTA_OUT_OF_RANGE:{abs_d:.3f}")

    if contract.implied_volatility is None or not math.isfinite(contract.implied_volatility):
        reasons.append("IV_UNAVAILABLE")
    elif contract.implied_volatility < cfg.min_iv or contract.implied_volatility > cfg.max_iv:
        reasons.append(f"IV_OUT_OF_RANGE:{contract.implied_volatility:.3f}")

    liq = assess_contract_liquidity(
        contract,
        operating_mode=operating_mode,
        decision_timestamp=decision_timestamp,
        max_quote_age_seconds=cfg.max_quote_staleness_seconds,
    )

    if operating_mode == "LIVE_QUOTE_ANALYSIS":
        if cfg.require_contemporaneous_quotes_for_execution and not liq.has_live_executable_quote:
            reasons.extend(liq.issues)
        if liq.relative_spread_pct is not None and liq.relative_spread_pct > cfg.max_spread_pct:
            reasons.append(f"SPREAD_TOO_WIDE:{liq.relative_spread_pct:.4f}")

    affordability: Literal["AFFORDABLE", "UNAFFORDABLE", "UNKNOWN"] = "UNKNOWN"
    if account_capital is not None and account_capital > 0 and contract.lot_size is not None and premium is not None and premium > 0:
        lot_cost = premium * contract.lot_size
        max_allowed = account_capital * cfg.max_capital_allocation_pct
        if lot_cost <= max_allowed:
            affordability = "AFFORDABLE"
        else:
            affordability = "UNAFFORDABLE"
            reasons.append(f"AFFORDABILITY_EXCEEDED:{lot_cost:.2f}>{max_allowed:.2f}")

    # Determine status
    if reasons:
        status: EligibilityStatus = "REJECTED"
    elif operating_mode == "HISTORICAL_EOD_RESEARCH":
        status = "RESEARCH_ELIGIBLE"
    else:
        # LIVE_QUOTE_ANALYSIS execution eligibility requires verified lot_size and known affordability
        exec_blockers: list[str] = []
        if cfg.require_lot_size_for_execution and contract.lot_size is None:
            exec_blockers.append("LOT_SIZE_UNVERIFIED")
        if affordability == "UNKNOWN":
            exec_blockers.append("AFFORDABILITY_UNKNOWN")
        if exec_blockers:
            reasons.extend(exec_blockers)
            status = "RESEARCH_ELIGIBLE"
        else:
            status = "EXECUTION_ELIGIBLE"

    return CandidateEligibilityResult(
        instrument_id=contract.instrument_id,
        provider_instrument_id=contract.provider_instrument_id,
        expiry=contract.expiry,
        strike=contract.strike,
        option_type=contract.option_type,
        eligibility_status=status,
        affordability_status=affordability,
        research_score=None,
        rejection_reasons=reasons,
        supporting_evidence={
            "dte": dte,
            "premium": premium,
            "volume": contract.volume,
            "open_interest": contract.open_interest,
            "delta": contract.delta,
            "iv": contract.implied_volatility,
            "theta_per_day": contract.theta,
            "lot_size": contract.lot_size,
            "is_lagged_context": contract.is_lagged_context,
        },
    )
