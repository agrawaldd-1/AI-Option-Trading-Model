from datetime import date, datetime, timedelta
from typing import Any

from app.services.backtesting.configuration import BacktestConfig
from app.services.backtesting.fill_engine import simulate_side_aware_fill


def create_and_fill_virtual_order(
    *,
    order_uid: str,
    decision_timestamp: datetime,
    available_at: datetime,
    contract_symbol: str,
    quote_contract_symbol: str,
    expiry_date: date,
    side: str,
    requested_qty: int,
    lot_size: int,
    next_quote_timestamp: datetime,
    next_bid: float,
    next_ask: float,
    next_volume: int,
    next_executable_depth: int | None,
    cfg: BacktestConfig,
    slippage_multiplier: float = 1.0,
) -> dict[str, Any]:
    eligible_at = available_at + timedelta(seconds=cfg.execution.latency_seconds)
    fill = simulate_side_aware_fill(
        side=side,
        requested_qty=requested_qty,
        lot_size=lot_size,
        order_contract_symbol=contract_symbol,
        quote_contract_symbol=quote_contract_symbol,
        expiry_date=expiry_date,
        bid=next_bid,
        ask=next_ask,
        available_volume=next_volume,
        executable_depth=next_executable_depth,
        quote_timestamp=next_quote_timestamp,
        order_eligible_at=eligible_at,
        cfg=cfg,
        slippage_multiplier=slippage_multiplier,
    )
    return {
        "order_uid": order_uid,
        "decision_timestamp": decision_timestamp,
        "eligible_at": eligible_at,
        "contract_symbol": contract_symbol,
        "side": side,
        "order_type": "MARKET_SIMULATED",
        "requested_qty": requested_qty,
        **fill,
    }
