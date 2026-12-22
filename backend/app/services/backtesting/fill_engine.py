from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.backtesting.configuration import BacktestConfig


def simulate_side_aware_fill(
    *,
    side: str,
    requested_qty: int,
    bid: float,
    ask: float,
    available_volume: int,
    quote_timestamp: datetime,
    order_eligible_at: datetime,
    cfg: BacktestConfig,
    slippage_multiplier: float = 1.0,
) -> dict[str, Any]:
    """
    Simulate side-aware fill on an eligible quote after decision availability + latency.
    Supports partial fills ONLY when available liquidity evidence supports them.
    """
    qt = quote_timestamp if quote_timestamp.tzinfo else quote_timestamp.replace(tzinfo=timezone.utc)
    elig = order_eligible_at if order_eligible_at.tzinfo else order_eligible_at.replace(tzinfo=timezone.utc)
    if qt < elig:
        return {"filled": False, "status": "REJECTED", "reason": "QUOTE_BEFORE_ORDER_ELIGIBILITY"}
    if (qt - elig) > timedelta(minutes=cfg.execution.quote_freshness_max_minutes):
        return {"filled": False, "status": "EXPIRED", "reason": "QUOTE_STALE_FOR_FILL"}
    if available_volume <= 0:
        return {"filled": False, "status": "REJECTED", "reason": "INSUFFICIENT_LIQUIDITY"}

    fill_qty = requested_qty
    status = "FILLED"
    if available_volume < requested_qty:
        if not cfg.execution.allow_partial_fills_only_with_liquidity_evidence:
            return {"filled": False, "status": "REJECTED", "reason": "INSUFFICIENT_LIQUIDITY_FOR_FULL_FILL"}
        fill_qty = available_volume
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
