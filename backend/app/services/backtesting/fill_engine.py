import math
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.services.backtesting.configuration import BacktestConfig


def simulate_side_aware_fill(
    *,
    side: str,
    requested_qty: int,
    lot_size: int,
    order_contract_symbol: str,
    quote_contract_symbol: str,
    expiry_date: date,
    bid: float,
    ask: float,
    available_volume: int,
    executable_depth: int | None,
    quote_timestamp: datetime,
    order_eligible_at: datetime,
    cfg: BacktestConfig,
    slippage_multiplier: float = 1.0,
) -> dict[str, Any]:
    """
    Simulate side-aware fill on an eligible quote after decision availability + latency:
      - Verifies contract identity, expiry, finite prices, bid <= ask, and whole-lot multiples.
      - Never infers executable bid/ask depth from candle volume alone.
    """
    if quote_contract_symbol != order_contract_symbol:
        return {"filled": False, "status": "REJECTED", "reason": "CONTRACT_IDENTITY_MISMATCH"}
    qt = quote_timestamp if quote_timestamp.tzinfo else quote_timestamp.replace(tzinfo=timezone.utc)
    elig = order_eligible_at if order_eligible_at.tzinfo else order_eligible_at.replace(tzinfo=timezone.utc)
    if expiry_date < qt.date():
        return {"filled": False, "status": "REJECTED", "reason": "CONTRACT_EXPIRED_AT_FILL"}
    if qt < elig:
        return {"filled": False, "status": "REJECTED", "reason": "QUOTE_BEFORE_ORDER_ELIGIBILITY"}
    if (qt - elig) > timedelta(minutes=cfg.execution.quote_freshness_max_minutes):
        return {"filled": False, "status": "EXPIRED", "reason": "QUOTE_STALE_FOR_FILL"}
    if (
        not math.isfinite(bid)
        or not math.isfinite(ask)
        or bid <= 0
        or ask < bid
        or lot_size <= 0
        or requested_qty <= 0
        or (requested_qty % lot_size) != 0
    ):
        return {"filled": False, "status": "REJECTED", "reason": "INVALID_QUOTE_OR_LOT_QUANTITY"}
    if available_volume <= 0:
        return {"filled": False, "status": "REJECTED", "reason": "INSUFFICIENT_LIQUIDITY"}

    fill_qty = requested_qty
    status = "FILLED"
    if executable_depth is not None:
        if executable_depth < lot_size:
            return {"filled": False, "status": "REJECTED", "reason": "INSUFFICIENT_WHOLE_LOT_DEPTH"}
        if executable_depth < requested_qty:
            if not cfg.execution.allow_partial_fills_only_with_liquidity_evidence:
                return {"filled": False, "status": "REJECTED", "reason": "INSUFFICIENT_DEPTH_FOR_FULL_FILL"}
            fill_qty = (executable_depth // lot_size) * lot_size
            status = "PARTIALLY_FILLED"

    if side == "BUY":
        base_px = ask
        slip_per_unit = base_px * cfg.costs_and_slippage.entry_slippage_pct * slippage_multiplier
        fill_px = base_px + slip_per_unit
    else:
        base_px = bid
        slip_per_unit = base_px * cfg.costs_and_slippage.exit_slippage_pct * slippage_multiplier
        fill_px = max(0.05, base_px - slip_per_unit)

    return {
        "filled": True,
        "status": status,
        "fill_qty": int(fill_qty),
        "fill_price": round(float(fill_px), 4),
        "slippage_inr": round(float(slip_per_unit * fill_qty), 2),
        "fill_timestamp": qt,
    }
