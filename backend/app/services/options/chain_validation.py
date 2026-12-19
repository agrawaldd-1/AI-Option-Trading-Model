import math
from datetime import date

from app.services.options.base import ChainCoverageStatus
from app.services.options.configuration import ChainCoverageConfig
from app.services.options.schemas import CanonicalOptionContract


def validate_option_contract_record(c: CanonicalOptionContract, trading_date: date) -> list[str]:
    """Validate a single canonical option contract record for structural and numerical integrity."""
    issues: list[str] = []
    if c.strike <= 0 or not math.isfinite(c.strike):
        issues.append(f"invalid_strike:{c.provider_instrument_id}")
    if c.expiry < trading_date:
        issues.append(f"expired_contract:{c.provider_instrument_id}")
    if c.option_type not in ("CE", "PE"):
        issues.append(f"invalid_option_type:{c.provider_instrument_id}")

    if c.available_at < c.exchange_timestamp:
        issues.append(f"invalid_availability_before_exchange:{c.provider_instrument_id}")

    ohlc = [c.open, c.high, c.low, c.close]
    if all(v is not None for v in ohlc):
        o, h, l, cl = float(c.open), float(c.high), float(c.low), float(c.close)  # type: ignore[arg-type]
        is_zero_vol_settlement = (c.volume == 0) and (
            c.tradability_status == "NO_TRADES" or (o == 0.0 and h == 0.0 and l == 0.0)
        )
        if not all(math.isfinite(v) for v in (o, h, l, cl)) or o < 0 or h < 0 or l < 0 or cl < 0:
            issues.append(f"invalid_ohlc_negative_or_nan:{c.provider_instrument_id}")
        elif is_zero_vol_settlement:
            # Phase 3 daily_options_eod semantics: open=high=low=0 with valid non-negative close/settlement
            if not (o == 0.0 and h == 0.0 and l == 0.0) and (h < max(o, cl) or l > min(o, cl) or h < l):
                issues.append(f"invalid_ohlc_bounds:{c.provider_instrument_id}")
        elif h < max(o, cl) or l > min(o, cl) or h < l:
            issues.append(f"invalid_ohlc_bounds:{c.provider_instrument_id}")

    if c.volume is not None and c.volume < 0:
        issues.append(f"negative_volume:{c.provider_instrument_id}")
    if c.open_interest is not None and c.open_interest < 0:
        issues.append(f"negative_oi:{c.provider_instrument_id}")
    if c.bid_price is not None and c.ask_price is not None and c.bid_price > c.ask_price:
        issues.append(f"crossed_bid_ask:{c.provider_instrument_id}")
    return issues


def validate_and_deduplicate_chain(
    contracts: list[CanonicalOptionContract],
    trading_date: date,
    coverage_cfg: ChainCoverageConfig,
) -> tuple[list[CanonicalOptionContract], ChainCoverageStatus, list[str]]:
    """
    Validate uniqueness of (expiry, strike, option_type), reject invalid contracts,
    and classify chain coverage as COMPLETE, PARTIAL, UNKNOWN, or UNAVAILABLE.
    """
    if not contracts:
        return [], "UNAVAILABLE", ["empty_chain"]

    issues: list[str] = []
    by_key: dict[tuple[date, float, str], CanonicalOptionContract] = {}
    conflicting_keys: set[tuple[date, float, str]] = set()

    for c in contracts:
        c_issues = validate_option_contract_record(c, trading_date)
        if c_issues:
            issues.extend(c_issues)
            continue
        key = (c.expiry, round(c.strike, 4), c.option_type)
        if key in conflicting_keys:
            continue
        if key in by_key:
            prev = by_key[key]
            same = (
                prev.close == c.close
                and prev.settlement_price == c.settlement_price
                and prev.volume == c.volume
                and prev.open_interest == c.open_interest
            )
            if same:
                issues.append(f"duplicate_contract:{c.expiry.isoformat()}:{c.strike}:{c.option_type}")
            else:
                issues.append(f"conflicting_duplicate_contract:{c.expiry.isoformat()}:{c.strike}:{c.option_type}")
                conflicting_keys.add(key)
                by_key.pop(key, None)
            continue
        by_key[key] = c

    valid = list(by_key.values())

    if not valid:
        return [], "UNAVAILABLE", issues

    ce_strikes = {round(c.strike, 4) for c in valid if c.option_type == "CE"}
    pe_strikes = {round(c.strike, 4) for c in valid if c.option_type == "PE"}
    all_strikes = ce_strikes | pe_strikes
    paired_strikes = ce_strikes & pe_strikes

    n_strikes = len(all_strikes)
    pair_ratio = len(paired_strikes) / max(1, n_strikes)

    has_both = len(ce_strikes) > 0 and len(pe_strikes) > 0
    if (
        n_strikes >= coverage_cfg.min_strikes_for_complete
        and pair_ratio >= coverage_cfg.min_ce_pe_pair_ratio
        and (not coverage_cfg.require_both_sides_for_complete or has_both)
    ):
        status: ChainCoverageStatus = "COMPLETE"
    else:
        status = "PARTIAL"
        if not has_both:
            issues.append("missing_option_side")
        if n_strikes < coverage_cfg.min_strikes_for_complete:
            issues.append(f"low_strike_count:{n_strikes}")
        if pair_ratio < coverage_cfg.min_ce_pe_pair_ratio:
            issues.append(f"low_ce_pe_pair_ratio:{pair_ratio:.3f}")

    return valid, status, issues
