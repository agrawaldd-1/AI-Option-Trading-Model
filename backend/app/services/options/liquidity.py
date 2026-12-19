from dataclasses import dataclass
from datetime import datetime

from app.services.options.base import OperatingMode
from app.services.options.schemas import CanonicalOptionContract


@dataclass(frozen=True)
class LiquidityAssessment:
    mode: OperatingMode
    eod_volume: int | None
    eod_open_interest: int | None
    eod_tradable: bool
    bid_price: float | None
    ask_price: float | None
    midpoint: float | None
    absolute_spread: float | None
    relative_spread_pct: float | None  # (ask - bid) / midpoint
    has_live_executable_quote: bool
    is_quote_fresh: bool
    issues: list[str]


def assess_contract_liquidity(
    contract: CanonicalOptionContract,
    operating_mode: OperatingMode,
    decision_timestamp: datetime | None = None,
    max_quote_age_seconds: int = 15,
) -> LiquidityAssessment:
    """
    Separate historical EOD liquidity proxies from live executable-quote validation.
    Never synthesizes bid-ask spreads from OHLC candles.
    """
    issues: list[str] = []
    eod_tradable = (
        contract.volume is not None
        and contract.volume > 0
        and contract.tradability_status != "NO_TRADES"
    )
    if not eod_tradable:
        issues.append("EOD_NO_TRADES_OR_ZERO_VOLUME")

    if operating_mode == "HISTORICAL_EOD_RESEARCH":
        issues.append("CONTEMPORANEOUS_INTRADAY_QUOTE_UNAVAILABLE")
        return LiquidityAssessment(
            mode=operating_mode,
            eod_volume=contract.volume,
            eod_open_interest=contract.open_interest,
            eod_tradable=eod_tradable,
            bid_price=None,
            ask_price=None,
            midpoint=None,
            absolute_spread=None,
            relative_spread_pct=None,
            has_live_executable_quote=False,
            is_quote_fresh=False,
            issues=issues,
        )

    # LIVE_QUOTE_ANALYSIS mode
    bid = contract.bid_price
    ask = contract.ask_price
    if bid is None or ask is None or bid < 0 or ask <= 0 or bid > ask:
        issues.append("INVALID_OR_MISSING_BID_ASK")
        return LiquidityAssessment(
            mode=operating_mode,
            eod_volume=contract.volume,
            eod_open_interest=contract.open_interest,
            eod_tradable=eod_tradable,
            bid_price=bid,
            ask_price=ask,
            midpoint=None,
            absolute_spread=None,
            relative_spread_pct=None,
            has_live_executable_quote=False,
            is_quote_fresh=False,
            issues=issues,
        )

    if (
        contract.bid_quantity is None
        or contract.bid_quantity <= 0
        or contract.ask_quantity is None
        or contract.ask_quantity <= 0
    ):
        issues.append("MISSING_OR_NON_POSITIVE_EXECUTABLE_QUANTITY")

    mid = 0.5 * (bid + ask)
    abs_spread = ask - bid
    rel_spread = (abs_spread / mid) if mid > 0 else None

    is_fresh = True
    if decision_timestamp is not None:
        age = (decision_timestamp - contract.exchange_timestamp).total_seconds()
        if age < 0 or age > max_quote_age_seconds:
            is_fresh = False
            issues.append(f"STALE_QUOTE_AGE_{int(age)}S")

    has_valid_qty = (
        contract.bid_quantity is not None
        and contract.bid_quantity > 0
        and contract.ask_quantity is not None
        and contract.ask_quantity > 0
    )
    has_exec_quote = (
        rel_spread is not None
        and is_fresh
        and has_valid_qty
        and "MISSING_OR_NON_POSITIVE_EXECUTABLE_QUANTITY" not in issues
    )
    return LiquidityAssessment(
        mode=operating_mode,
        eod_volume=contract.volume,
        eod_open_interest=contract.open_interest,
        eod_tradable=eod_tradable,
        bid_price=bid,
        ask_price=ask,
        midpoint=round(mid, 4),
        absolute_spread=round(abs_spread, 4),
        relative_spread_pct=round(rel_spread, 6) if rel_spread is not None else None,
        has_live_executable_quote=has_exec_quote,
        is_quote_fresh=is_fresh,
        issues=issues,
    )
