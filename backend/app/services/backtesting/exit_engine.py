from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.services.backtesting.configuration import BacktestConfig

IST = ZoneInfo("Asia/Kolkata")


def evaluate_virtual_exit(
    *,
    bar_open: float,
    bar_high: float,
    bar_low: float,
    bar_close: float,
    bar_bid: float | None,
    bar_timestamp: datetime,
    entry_timestamp: datetime,
    stop_loss_price: float,
    target_price: float,
    cfg: BacktestConfig,
    missing_exit_quote: bool = False,
    strategy_invalidated: bool = False,
    risk_exit_triggered: bool = False,
) -> dict[str, Any]:
    """
    Evaluate exit conditions conservatively:
    - If exit quote is missing, NEVER fabricate a fill; return UNRESOLVED_MISSING_EXIT_QUOTE.
    - If both stop-loss and target are crossed in the same OHLC bar, apply conservative
      CONSERVATIVE_STOP_FIRST policy (or mark AMBIGUOUS_UNRESOLVED if configured).
    - Respects gap-through stop-loss (fills at worse of bar_open/bid vs stop_loss_price).
    """
    if missing_exit_quote or bar_bid is None or bar_bid <= 0:
        return {"exit_triggered": False, "unresolved": True, "exit_reason": "UNRESOLVED_MISSING_EXIT_QUOTE"}

    ts = bar_timestamp if bar_timestamp.tzinfo else bar_timestamp.replace(tzinfo=timezone.utc)
    ent = entry_timestamp if entry_timestamp.tzinfo else entry_timestamp.replace(tzinfo=timezone.utc)
    holding_mins = (ts - ent).total_seconds() / 60.0
    hm_ist = ts.astimezone(IST).strftime("%H:%M")

    hit_sl = bar_low <= stop_loss_price
    hit_tg = bar_high >= target_price

    if hit_sl and hit_tg:
        if cfg.execution.ambiguity_policy == "CONSERVATIVE_STOP_FIRST":
            exit_px = min(bar_open, stop_loss_price) if bar_open <= stop_loss_price else stop_loss_price
            return {"exit_triggered": True, "unresolved": False, "exit_price": round(min(exit_px, bar_bid), 4), "exit_reason": "STOP_LOSS_AMBIGUOUS_BAR"}
        return {"exit_triggered": False, "unresolved": True, "exit_reason": "AMBIGUOUS_SL_AND_TARGET_SAME_BAR"}

    if hit_sl:
        # Gap-aware: if bar opens below SL, fill at bar_open/bid (never guarantee SL price on gap!)
        exit_px = min(bar_open, stop_loss_price) if bar_open <= stop_loss_price else stop_loss_price
        return {"exit_triggered": True, "unresolved": False, "exit_price": round(min(exit_px, bar_bid), 4), "exit_reason": "STOP_LOSS_EXIT"}

    if hit_tg:
        return {"exit_triggered": True, "unresolved": False, "exit_price": round(min(target_price, bar_bid), 4), "exit_reason": "TARGET_EXIT"}

    if risk_exit_triggered:
        return {"exit_triggered": True, "unresolved": False, "exit_price": round(bar_bid, 4), "exit_reason": "RISK_TRIGGERED_EXIT"}
    if strategy_invalidated:
        return {"exit_triggered": True, "unresolved": False, "exit_price": round(bar_bid, 4), "exit_reason": "STRATEGY_INVALIDATION_EXIT"}
    if hm_ist >= cfg.execution.mandatory_square_off_ist:
        return {"exit_triggered": True, "unresolved": False, "exit_price": round(bar_bid, 4), "exit_reason": "MANDATORY_SQUARE_OFF"}
    if holding_mins >= cfg.execution.max_holding_minutes:
        return {"exit_triggered": True, "unresolved": False, "exit_price": round(bar_bid, 4), "exit_reason": "TIME_BASED_EXIT"}

    return {"exit_triggered": False, "unresolved": False, "exit_reason": None}
